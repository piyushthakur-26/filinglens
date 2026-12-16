"""Read/write helpers used by the agent and API (companies, pages, answer cache, feedback, usage)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from backend.db.conn import connection


@dataclass
class CompanyInfo:
    ticker: str
    name: str
    aliases: list[str]
    sector: str | None
    corpus: str
    years: list[int] = field(default_factory=list)  # fiscal years we have a report for
    data_years: list[int] = field(default_factory=list)  # + years with figures (prior-year comparatives)
    metrics: list[str] = field(default_factory=list)  # metrics with figures in `financials` ([] = unknown)


class CompanyDirectory:
    """Companies in the corpus and the fiscal years we have reports for. Cached for 60 s."""

    _TTL_S = 60.0

    def __init__(self, dsn: str, corpora: tuple[str, ...] = ()) -> None:
        self.dsn = dsn
        self.corpora = corpora
        self._cache: list[CompanyInfo] | None = None
        self._loaded_at = 0.0
        self._lock = threading.Lock()

    def all(self) -> list[CompanyInfo]:
        with self._lock:
            if self._cache is None or time.monotonic() - self._loaded_at > self._TTL_S:
                self._cache = self._load()
                self._loaded_at = time.monotonic()
            return self._cache

    def _load(self) -> list[CompanyInfo]:
        where, params = "", {}
        if self.corpora:
            where, params = "WHERE c.corpus = ANY(%(corpora)s)", {"corpora": list(self.corpora)}
        with connection(self.dsn) as conn:
            rows = conn.execute(
                f"""
                SELECT c.ticker, c.name, c.aliases, c.sector, c.corpus,
                       COALESCE(array_agg(DISTINCT d.fiscal_year ORDER BY d.fiscal_year)
                                FILTER (WHERE d.status = 'done'), '{{}}') AS years,
                       (SELECT COALESCE(array_agg(DISTINCT f.fiscal_year ORDER BY f.fiscal_year), '{{}}')
                        FROM financials f WHERE f.ticker = c.ticker) AS fin_years,
                       (SELECT COALESCE(array_agg(DISTINCT f.metric ORDER BY f.metric), '{{}}')
                        FROM financials f WHERE f.ticker = c.ticker AND f.confidence <> 'low') AS fin_metrics
                FROM companies c LEFT JOIN documents d ON d.ticker = c.ticker
                {where}
                GROUP BY c.ticker ORDER BY c.name
                """,
                params,
            ).fetchall()
        return [
            CompanyInfo(
                r["ticker"],
                r["name"],
                list(r["aliases"] or []),
                r["sector"],
                r["corpus"],
                list(r["years"]),
                sorted(set(r["years"]) | set(r["fin_years"])),
                list(r["fin_metrics"]),
            )
            for r in rows
        ]

    def get(self, ticker: str) -> CompanyInfo | None:
        return next((c for c in self.all() if c.ticker == ticker), None)

    def resolve(self, text: str) -> list[CompanyInfo]:
        """Companies mentioned in `text` (by name, alias or ticker), in order of first mention."""
        found: list[tuple[int, CompanyInfo]] = []
        for company in self.all():
            names = {company.name, company.ticker, *company.aliases}
            short = re.sub(r"\s+(ltd|limited|inc|corp|corporation|plc)\.?$", "", company.name, flags=re.I)
            names.add(short)
            positions = []
            for name in names:
                if len(name) < 2:
                    continue
                flags = 0 if name.isupper() and len(name) <= 5 else re.I  # "ITC", "TCS": case-sensitive
                m = re.search(r"(?<![\w&])" + re.escape(name) + r"(?![\w&])", text, flags)
                if m:
                    positions.append(m.start())
            if positions:
                found.append((min(positions), company))
        return [c for _, c in sorted(found, key=lambda f: f[0])]


class PageStore:
    """Full page text (the verifier checks numbers against the whole cited page, not just the chunk).

    Keeps a bounded LRU cache so a long-running API process does not grow without limit.
    """

    def __init__(self, dsn: str, max_pages: int = 4000) -> None:
        self.dsn = dsn
        self.max_pages = max_pages
        self._cache: OrderedDict[tuple[int, int], str] = OrderedDict()
        self._lock = threading.Lock()

    def get_many(self, keys: set[tuple[int, int]]) -> dict[tuple[int, int], str]:
        with self._lock:
            missing = [k for k in keys if k not in self._cache]
        if missing:
            with connection(self.dsn) as conn:
                rows = conn.execute(
                    """
                    SELECT p.document_id, p.page_no, p.text FROM pages p
                    JOIN unnest(%s::int[], %s::int[]) AS k(doc, page) ON k.doc = p.document_id AND k.page = p.page_no
                    """,
                    ([k[0] for k in missing], [k[1] for k in missing]),
                ).fetchall()
            fetched = {(r["document_id"], r["page_no"]): r["text"] for r in rows}
        else:
            fetched = {}
        with self._lock:
            self._cache.update(fetched)
            out = {}
            for k in keys:
                if k in self._cache:
                    self._cache.move_to_end(k)
                    out[k] = self._cache[k]
            while len(self._cache) > self.max_pages:
                self._cache.popitem(last=False)
        return out

    def get(self, document_id: int, page_no: int) -> str | None:
        return self.get_many({(document_id, page_no)}).get((document_id, page_no))


def get_document(dsn: str, document_id: int) -> dict[str, Any] | None:
    with connection(dsn) as conn:
        return conn.execute(
            """
            SELECT d.id, d.ticker, c.name AS company, d.fiscal_year, d.doc_type, d.title, d.source_url, d.file_name,
                   d.num_pages, d.corpus
            FROM documents d JOIN companies c ON c.ticker = d.ticker WHERE d.id = %s
            """,
            (document_id,),
        ).fetchone()


def list_documents(dsn: str, corpora: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Ingested documents (for the UI's company/document pickers)."""
    where, params = "WHERE d.status = 'done'", {}
    if corpora:
        where += " AND d.corpus = ANY(%(corpora)s)"
        params = {"corpora": list(corpora)}
    with connection(dsn) as conn:
        return conn.execute(
            f"""
            SELECT d.id, d.ticker, d.fiscal_year, d.doc_type, d.title, d.num_pages, d.corpus,
                   (d.source_url IS NOT NULL AND d.source_url LIKE 'http%%') AS has_source_url
            FROM documents d {where} ORDER BY d.ticker, d.fiscal_year
            """,
            params,
        ).fetchall()


def ping(dsn: str) -> bool:
    """True when the database answers a trivial query."""
    with connection(dsn) as conn:
        return conn.execute("SELECT 1 AS ok").fetchone() is not None


# ---- answer cache -------------------------------------------------------------------------------------------


def normalise_question(q: str) -> str:
    return re.sub(r"[^a-z0-9%.]+", " ", q.lower()).strip()


def cache_key(question: str, filters: dict[str, Any], pipeline_version: str, model: str) -> str:
    payload = json.dumps(
        {"q": normalise_question(question), "f": filters, "v": pipeline_version, "m": model}, sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def cache_get(dsn: str, key: str) -> dict[str, Any] | None:
    with connection(dsn) as conn:
        row = conn.execute(
            "UPDATE answer_cache SET hits = hits + 1 WHERE cache_key = %s RETURNING response", (key,)
        ).fetchone()
    return row["response"] if row else None


def cache_put(dsn: str, key: str, question: str, response: dict[str, Any]) -> None:
    from psycopg.types.json import Jsonb

    with connection(dsn) as conn:
        conn.execute(
            """
            INSERT INTO answer_cache (cache_key, question, response) VALUES (%s, %s, %s)
            ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = now()
            """,
            (key, question, Jsonb(response)),
        )


# ---- feedback + usage ---------------------------------------------------------------------------------------


def save_feedback(dsn: str, fb: dict[str, Any]) -> int:
    with connection(dsn) as conn:
        row = conn.execute(
            """
            INSERT INTO feedback (request_id, thread_id, question, answer, rating, comment)
            VALUES (%(request_id)s, %(thread_id)s, %(question)s, %(answer)s, %(rating)s, %(comment)s) RETURNING id
            """,
            fb,
        ).fetchone()
    assert row is not None
    return int(row["id"])


def record_usage(dsn: str, tokens: int, cost_usd: float, day: date | None = None) -> None:
    with connection(dsn) as conn:
        conn.execute(
            """
            INSERT INTO usage_daily (day, requests, tokens, cost_usd) VALUES (%s, 1, %s, %s)
            ON CONFLICT (day) DO UPDATE SET requests = usage_daily.requests + 1,
                tokens = usage_daily.tokens + EXCLUDED.tokens, cost_usd = usage_daily.cost_usd + EXCLUDED.cost_usd
            """,
            (day or date.today(), tokens, cost_usd),
        )


def usage_today(dsn: str, day: date | None = None) -> dict[str, float]:
    with connection(dsn) as conn:
        row = conn.execute(
            "SELECT requests, tokens, cost_usd FROM usage_daily WHERE day = %s", (day or date.today(),)
        ).fetchone()
    if not row:
        return {"requests": 0, "tokens": 0, "cost_usd": 0.0}
    return {
        "requests": int(row["requests"]),
        "tokens": int(row["tokens"]),
        "cost_usd": float(row["cost_usd"]),
    }
