"""Ingestion pipeline: manifest entry + PDF -> pages, chunks (+embeddings) and financials in Postgres.

Idempotent and resumable: documents are keyed by the PDF's SHA-256. A document whose status is `done` is skipped
(unless `force`); a document that failed midway is redone from scratch in a single transaction.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.settings import Settings
from backend.core.numbers import detect_page_units
from backend.db.conn import connection
from backend.ingestion import store
from backend.ingestion.chunk import chunk_document
from backend.ingestion.financials import extract_document
from backend.ingestion.parse import Parser
from backend.llm.base import LLMProvider
from backend.retrieval.models import Embedder

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    file: str
    status: str  # ingested | skipped | missing | failed
    document_id: int | None = None
    pages: int = 0
    chunks: int = 0
    financial_rows: int = 0
    error: str | None = None


_DOC_TYPE_NAMES = {"annual_report": "Annual Report", "10k": "10-K", "10-k": "10-K", "results": "Results"}


def default_title(entry: dict[str, Any]) -> str:
    """Human-readable document title, e.g. "ACME Ltd Annual Report FY25"."""
    doc_type = str(entry.get("doc_type", "annual_report"))
    kind = _DOC_TYPE_NAMES.get(doc_type.lower(), doc_type.replace("_", " ").title())
    return f"{entry.get('company', entry['ticker'])} {kind} FY{str(entry['fiscal_year'])[-2:]}"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def ingest_report(
    entry: dict[str, Any],
    pdf_dir: Path,
    *,
    corpus: str,
    settings: Settings,
    parser: Parser,
    embedder: Embedder,
    llm: LLMProvider | None = None,
    force: bool = False,
) -> IngestResult:
    path = pdf_dir / entry["file"]
    if not path.exists():
        return IngestResult(file=entry["file"], status="missing")
    file_hash = file_sha256(path)
    with connection(settings.database_url) as conn:
        store.ensure_embedder(conn, embedder.model_id)
        existing = store.find_document(conn, file_hash)
        if existing and existing["status"] == "done" and not force:
            return IngestResult(file=entry["file"], status="skipped", document_id=int(existing["id"]))

    parsed = parser.parse(path)
    chunks = chunk_document(parsed)
    company = entry.get("company") or entry["ticker"]
    doc_type = entry.get("doc_type", "annual_report").replace("_", " ")
    header = (
        f"{company} ({entry['ticker']}) {doc_type} FY{str(entry['fiscal_year'])[-2:]} {entry['fiscal_year']}"
    )
    vectors = embedder.embed_documents([f"{header}\n{c.section or ''}\n{c.content}" for c in chunks])
    rows = extract_document(parsed, entry["ticker"], int(entry["fiscal_year"]), corpus=corpus, llm=llm)
    first_units = next((u for p in parsed.pages if (u := detect_page_units(p.text))), [])
    meta = {
        "ticker": entry["ticker"],
        "fiscal_year": int(entry["fiscal_year"]),
        "doc_type": entry.get("doc_type", "annual_report"),
        "title": entry.get("title") or default_title(entry),
        # only real links: manifest placeholders ("TODO: paste the URL") must never become an "Open original" link
        "source_url": url if str(url := entry.get("source_url") or "").startswith("https://") else None,
        "file_name": entry["file"],
        "corpus": corpus,
        "header": header,
    }
    with connection(settings.database_url) as conn, conn.transaction():
        doc_id = store.create_document(conn, meta, file_hash)
        conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc_id,))
        store.write_pages(conn, doc_id, parsed, first_units[0] if first_units else None)
        store.write_chunks(conn, doc_id, meta, chunks, vectors)
        store.write_financials(conn, doc_id, rows)
        store.mark_done(conn, doc_id)
    log.info(
        "ingested %s: %d pages, %d chunks, %d financial rows",
        path.name,
        len(parsed.pages),
        len(chunks),
        len(rows),
    )
    return IngestResult(
        file=entry["file"], status="ingested", document_id=doc_id, pages=len(parsed.pages), chunks=len(chunks),
        financial_rows=len(rows),
    )  # fmt: skip
