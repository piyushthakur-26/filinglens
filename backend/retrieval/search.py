"""Hybrid retrieval over `chunks`: pgvector (HNSW, cosine) + Postgres full-text search, fused with Reciprocal Rank
Fusion in one SQL statement, filtered by company / fiscal year / doc type / corpus, then optionally reranked.

    RRF score(d) = sum over rankings r of 1 / (k + rank_r(d)),  k = 60

RRF only needs ranks, so the two very different score scales (cosine distance vs ts_rank_cd) never have to be
calibrated against each other.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal

import psycopg

from backend.app.settings import Settings
from backend.db.conn import connection
from backend.retrieval.models import Embedder, Reranker

log = logging.getLogger(__name__)

Mode = Literal["vector", "keyword", "hybrid"]


@dataclass(frozen=True)
class Filters:
    tickers: tuple[str, ...] = ()
    fiscal_years: tuple[int, ...] = ()
    doc_types: tuple[str, ...] = ()
    corpora: tuple[str, ...] = ()

    def where(self, alias: str = "c") -> tuple[str, dict[str, Any]]:
        clauses: list[str] = ["TRUE"]
        params: dict[str, Any] = {}
        if self.tickers:
            clauses.append(f"{alias}.ticker = ANY(%(f_tickers)s)")
            params["f_tickers"] = list(self.tickers)
        if self.fiscal_years:
            clauses.append(f"{alias}.fiscal_year = ANY(%(f_years)s)")
            params["f_years"] = list(self.fiscal_years)
        if self.doc_types:
            clauses.append(f"{alias}.doc_type = ANY(%(f_doc_types)s)")
            params["f_doc_types"] = list(self.doc_types)
        if self.corpora:
            clauses.append(f"{alias}.corpus = ANY(%(f_corpora)s)")
            params["f_corpora"] = list(self.corpora)
        return " AND ".join(clauses), params


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: int
    ticker: str
    company: str
    fiscal_year: int
    doc_type: str
    page: int
    section: str | None
    is_table: bool
    content: str
    doc_title: str
    source_url: str | None
    score: float
    ranks: dict[str, int | None] = field(default_factory=dict)

    @property
    def citation_label(self) -> str:
        return f"{self.company} {self.doc_type.replace('_', ' ').title()} FY{str(self.fiscal_year)[-2:]} · p.{self.page}"


_SELECT = """
    c.id AS chunk_id, c.document_id, c.ticker, co.name AS company, c.fiscal_year, c.doc_type, c.page_start AS page,
    c.section, c.is_table, c.content, d.title AS doc_title, d.source_url
"""

_VECTOR_CTE = """
vec AS (
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> %(qvec)s) AS rank
    FROM chunks c WHERE {where}
    ORDER BY c.embedding <=> %(qvec)s LIMIT %(n)s
)"""

# OR-query over the question's lexemes: plainto_tsquery ANDs terms, which is too strict for questions.
_KEYWORD_CTE = """
kw AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id) AS rank
    FROM chunks c,
         (SELECT NULLIF(replace(plainto_tsquery('english', %(qtext)s)::text, '&', '|'), '')::tsquery AS query) q
    WHERE q.query IS NOT NULL AND c.tsv @@ q.query AND {where}
    ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id LIMIT %(n)s
)"""


class Retriever:
    _iterative_scan: bool | None = None  # pgvector capability, detected once per process

    def __init__(self, settings: Settings, embedder: Embedder, reranker: Reranker | None = None) -> None:
        self.settings = settings
        self.embedder = embedder
        self.reranker = reranker
        self._checked_embedder = False

    def check_embedder(self) -> None:
        """Fail fast if the DB was embedded with a different model than the one we query with."""
        if self._checked_embedder:
            return
        with connection(self.settings.database_url) as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key = 'embedder'").fetchone()
        if row and row["value"] != self.embedder.model_id:
            raise RuntimeError(
                f"Embedder mismatch: database has {row['value']!r}, serving uses {self.embedder.model_id!r}"
            )
        self._checked_embedder = True

    def search(
        self,
        query: str,
        filters: Filters | None = None,
        k: int = 6,
        *,
        mode: Mode = "hybrid",
        rerank: bool = True,
        candidates: int | None = None,
    ) -> list[RetrievedChunk]:
        """Top-k chunks for `query`. `mode` and `rerank` exist for the retrieval ablation."""
        self.check_embedder()
        filters = filters or Filters()
        n = candidates or self.settings.retrieval_candidates
        where, params = filters.where("c")
        params |= {"n": n, "rrf_k": self.settings.rrf_k, "qtext": query}
        ctes = []
        if mode in ("vector", "hybrid"):
            params["qvec"] = self.embedder.embed_query(query)
            ctes.append(_VECTOR_CTE.format(where=where))
        if mode in ("keyword", "hybrid"):
            ctes.append(_KEYWORD_CTE.format(where=where))
        if mode == "hybrid":
            fused = """
            fused AS (
                SELECT COALESCE(vec.id, kw.id) AS id,
                       COALESCE(1.0 / (%(rrf_k)s + vec.rank), 0) + COALESCE(1.0 / (%(rrf_k)s + kw.rank), 0) AS score,
                       vec.rank AS vrank, kw.rank AS krank
                FROM vec FULL OUTER JOIN kw ON vec.id = kw.id
            )"""
        elif mode == "vector":
            fused = "fused AS (SELECT id, 1.0 / (%(rrf_k)s + rank) AS score, rank AS vrank, NULL::bigint AS krank FROM vec)"
        else:
            fused = "fused AS (SELECT id, 1.0 / (%(rrf_k)s + rank) AS score, NULL::bigint AS vrank, rank AS krank FROM kw)"
        sql = f"""
            WITH {", ".join([*ctes, fused])}
            SELECT {_SELECT}, f.score, f.vrank, f.krank
            FROM fused f
            JOIN chunks c ON c.id = f.id
            JOIN documents d ON d.id = c.document_id
            JOIN companies co ON co.ticker = c.ticker
            ORDER BY f.score DESC, c.id
            LIMIT %(n)s
        """
        with connection(self.settings.database_url) as conn, conn.transaction():
            if mode != "keyword" and Retriever._iterative_scan is not False:
                # Let HNSW keep scanning when filters remove most neighbours (pgvector >= 0.8). The savepoint
                # keeps an "unknown parameter" error on older versions from aborting the query.
                try:
                    with conn.transaction():
                        conn.execute("SET LOCAL hnsw.iterative_scan = 'relaxed_order'")
                    Retriever._iterative_scan = True
                except psycopg.Error:
                    Retriever._iterative_scan = False
            rows = conn.execute(sql, params).fetchall()
        results = [
            RetrievedChunk(
                chunk_id=r["chunk_id"], document_id=r["document_id"], ticker=r["ticker"], company=r["company"],
                fiscal_year=r["fiscal_year"], doc_type=r["doc_type"], page=r["page"], section=r["section"],
                is_table=r["is_table"], content=r["content"], doc_title=r["doc_title"] or "",
                source_url=r["source_url"], score=float(r["score"]),
                ranks={"vector": r["vrank"], "keyword": r["krank"]},
            )
            for r in rows
        ]  # fmt: skip
        if rerank and self.reranker is not None and results:
            scores = self.reranker.score(
                query, [f"{c.doc_title}\n{c.section or ''}\n{c.content}" for c in results]
            )
            for chunk, score in zip(results, scores, strict=True):
                chunk.ranks["fused"] = results.index(chunk) + 1
                chunk.score = float(score)
            results.sort(key=lambda c: c.score, reverse=True)
        return results[:k]
