"""Write ingestion results to Postgres. Every write is idempotent."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import psycopg

from backend.ingestion.chunk import Chunk
from backend.ingestion.financials import FinancialRow
from backend.ingestion.parse import ParsedDocument

Conn = psycopg.Connection[dict[str, Any]]


class EmbedderMismatchError(RuntimeError):
    pass


def ensure_embedder(conn: Conn, model_id: str) -> None:
    """Record the embedder used for this database; refuse to mix models."""
    row = conn.execute("SELECT value FROM app_meta WHERE key = 'embedder'").fetchone()
    if row is None:
        conn.execute("INSERT INTO app_meta (key, value) VALUES ('embedder', %s)", (model_id,))
    elif row["value"] != model_id:
        raise EmbedderMismatchError(
            f"Database was embedded with {row['value']!r} but this run uses {model_id!r}. "
            "Use the same EMBEDDER/EMBEDDING_MODEL, or re-ingest into a fresh database."
        )


def upsert_company(
    conn: Conn, ticker: str, name: str, aliases: Sequence[str], sector: str | None, corpus: str
) -> None:
    conn.execute(
        """
        INSERT INTO companies (ticker, name, aliases, sector, corpus) VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (ticker) DO UPDATE SET name = EXCLUDED.name, aliases = EXCLUDED.aliases,
            sector = COALESCE(EXCLUDED.sector, companies.sector), corpus = EXCLUDED.corpus
        """,
        (ticker, name, list(aliases), sector, corpus),
    )


def find_document(conn: Conn, file_hash: str) -> dict[str, Any] | None:
    return conn.execute("SELECT id, status FROM documents WHERE file_hash = %s", (file_hash,)).fetchone()


def create_document(conn: Conn, meta: dict[str, Any], file_hash: str) -> int:
    """Insert (or reset a previously failed) document row and return its id."""
    row = conn.execute(
        """
        INSERT INTO documents (ticker, fiscal_year, doc_type, title, source_url, file_name, file_hash, corpus, status)
        VALUES (%(ticker)s, %(fiscal_year)s, %(doc_type)s, %(title)s, %(source_url)s, %(file_name)s, %(file_hash)s,
                %(corpus)s, 'pending')
        ON CONFLICT (file_hash) DO UPDATE SET status = 'pending', ticker = EXCLUDED.ticker,
            fiscal_year = EXCLUDED.fiscal_year, doc_type = EXCLUDED.doc_type, title = EXCLUDED.title,
            source_url = EXCLUDED.source_url, file_name = EXCLUDED.file_name, corpus = EXCLUDED.corpus
        RETURNING id
        """,
        {**meta, "file_hash": file_hash},
    ).fetchone()
    assert row is not None
    return int(row["id"])


def write_pages(conn: Conn, document_id: int, doc: ParsedDocument, unit_hint: str | None) -> None:
    conn.execute("DELETE FROM pages WHERE document_id = %s", (document_id,))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO pages (document_id, page_no, text) VALUES (%s, %s, %s)",
            [(document_id, p.page_no, p.text) for p in doc.pages],
        )
    conn.execute(
        "UPDATE documents SET num_pages = %s, unit_hint = %s WHERE id = %s",
        (len(doc.pages), unit_hint, document_id),
    )


def existing_chunk_hashes(conn: Conn, document_id: int) -> set[str]:
    rows = conn.execute("SELECT content_hash FROM chunks WHERE document_id = %s", (document_id,)).fetchall()
    return {r["content_hash"] for r in rows}


def write_chunks(
    conn: Conn, document_id: int, meta: dict[str, Any], chunks: Sequence[Chunk], vectors: Sequence[np.ndarray]
) -> int:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (document_id, chunk_index, page_start, page_end, header, section, is_table, content,
                                content_hash, token_count, ticker, fiscal_year, doc_type, corpus, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (document_id, content_hash) DO NOTHING
            """,
            [
                (
                    document_id, c.chunk_index, c.page_no, c.page_no, meta["header"], c.section, c.is_table, c.content,
                    c.content_hash, c.token_count, meta["ticker"], meta["fiscal_year"], meta["doc_type"],
                    meta["corpus"], v,
                )
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )  # fmt: skip
    return len(chunks)


def write_financials(conn: Conn, document_id: int, rows: Sequence[FinancialRow]) -> int:
    conn.execute("DELETE FROM financials WHERE document_id = %s", (document_id,))
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO financials (document_id, ticker, fiscal_year, scope, metric, value, unit, source_page,
                                    raw_label, raw_value, confidence, method, notes)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    document_id, r.ticker, r.fiscal_year, r.scope, r.metric, r.value, r.unit, r.source_page,
                    r.raw_label, r.raw_value, r.confidence, r.method, "; ".join(r.notes) or None,
                )
                for r in rows
            ],
        )  # fmt: skip
    return len(rows)


def mark_done(conn: Conn, document_id: int) -> None:
    conn.execute("UPDATE documents SET status = 'done', ingested_at = now() WHERE id = %s", (document_id,))
