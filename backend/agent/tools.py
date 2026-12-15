"""The agent's tools.

* `query_financials` - structured lookup in the `financials` table. **No LLM-written SQL**: the tool takes typed
  arguments, checks them against allow-lists, and runs one fixed, parameterised query over a connection that logs in
  as the read-only `filinglens_reader` role with a statement timeout.
* `search_documents` - hybrid retrieval (see backend/retrieval/search.py).
* `calculator` - safe arithmetic (see backend/agent/calculator.py).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import dict_row

from backend.core.metrics import BASE_METRICS
from backend.retrieval.search import Filters, RetrievedChunk, Retriever

MAX_TICKERS = 6
MAX_YEARS = 10
_TICKER_RE = re.compile(r"^[A-Z0-9&.\-]{1,20}$")

# One fixed statement. Prefer the row from the report *of that year* (comparatives in next year's report can be
# restated), then higher confidence, then the earliest page (primary statements come before notes).
_FINANCIALS_SQL = """
SELECT DISTINCT ON (f.ticker, f.fiscal_year, f.metric)
       f.ticker, c.name AS company, f.fiscal_year, f.scope, f.metric, f.value, f.unit, f.source_page,
       f.confidence, f.document_id, f.raw_value, d.fiscal_year AS doc_year, d.title AS doc_title, d.source_url
FROM financials f
JOIN companies c ON c.ticker = f.ticker
JOIN documents d ON d.id = f.document_id
WHERE f.ticker = ANY(%(tickers)s)
  AND f.fiscal_year = ANY(%(years)s)
  AND f.metric = ANY(%(metrics)s)
  AND f.scope = %(scope)s
  AND f.confidence <> 'low'
ORDER BY f.ticker, f.fiscal_year, f.metric,
         (d.fiscal_year = f.fiscal_year) DESC,
         CASE f.confidence WHEN 'high' THEN 0 ELSE 1 END,
         f.source_page
"""


class ToolArgumentError(ValueError):
    pass


@dataclass
class FinancialsTool:
    reader_dsn: str
    statement_timeout_ms: int = 3000

    def validate(
        self, tickers: list[str], years: list[int], metrics: list[str], scope: str
    ) -> tuple[list[str], list[int], list[str], str]:
        if not tickers or len(tickers) > MAX_TICKERS or not all(_TICKER_RE.match(t) for t in tickers):
            raise ToolArgumentError(f"invalid tickers: {tickers}")
        if (
            not years
            or len(years) > MAX_YEARS
            or not all(isinstance(y, int) and 1990 <= y <= 2100 for y in years)
        ):
            raise ToolArgumentError(f"invalid years: {years}")
        unknown = [m for m in metrics if m not in BASE_METRICS]
        if not metrics or unknown:
            raise ToolArgumentError(f"metrics not allow-listed: {unknown or metrics}")
        if scope not in ("consolidated", "standalone"):
            raise ToolArgumentError(f"invalid scope: {scope}")
        return tickers, years, metrics, scope

    def query(
        self, tickers: list[str], years: list[int], metrics: list[str], scope: str = "consolidated"
    ) -> list[dict[str, Any]]:
        tickers, years, metrics, scope = self.validate(tickers, years, metrics, scope)
        with psycopg.connect(self.reader_dsn, row_factory=dict_row, connect_timeout=5) as conn:
            conn.read_only = True
            conn.execute(f"SET statement_timeout = {int(self.statement_timeout_ms)}")
            rows = conn.execute(
                _FINANCIALS_SQL, {"tickers": tickers, "years": years, "metrics": metrics, "scope": scope}
            ).fetchall()
        return [{**r, "value": float(r["value"])} for r in rows]


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    summary: str
    duration_ms: float
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "args": self.args,
            "summary": self.summary,
            "duration_ms": round(self.duration_ms, 1),
            "error": self.error,
        }


def timed_search(
    retriever: Retriever, query: str, filters: Filters, k: int
) -> tuple[list[RetrievedChunk], ToolCall]:
    start = time.perf_counter()
    results = retriever.search(query, filters, k=k)
    call = ToolCall(
        name="search_documents",
        args={"query": query, "tickers": list(filters.tickers), "years": list(filters.fiscal_years), "k": k},
        summary=f"{len(results)} passages",
        duration_ms=(time.perf_counter() - start) * 1000,
    )
    return results, call
