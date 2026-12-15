"""Extract key line items from financial-statement pages into rows for the `financials` table.

Why line-based: PDF table detection is unreliable on real statements (year headers sit outside the detected table,
`$` signs shift columns). The page *text* is stable: a statement row is a label followed by one number per year,
and a header line above lists those years ("FY 2024-25 FY 2023-24", "2022 2021 2020", "31 March 2025 ...").

Pipeline per page:
  1. **Rules** - for each line, label -> metric (`core.metrics.match_label`); the trailing numbers are aligned to the
     nearest year-header line above. Amounts are normalised to ₹ crore (or USD million) using the unit the page
     declares ("Rs. in lakh"). Pages without a year header are skipped: we never guess which column is which year.
  2. **LLM** (optional) - the `extract_financials` prompt reads statement-like pages with a strict schema
     (catches label variants the rules miss). Its as-printed values go through the same deterministic unit logic.
  3. **Merge + validate** - values both agree on are `high` confidence; one-sided values are `medium`;
     disagreements or failed sanity checks (sign, equity <= assets, PAT <= total income) are `low`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import BaseModel, Field

from backend.core.fiscal import parse_fiscal_years
from backend.core.metrics import BASE_METRICS, match_label
from backend.core.numbers import close_enough, convert, detect_currency, detect_page_units, parse_number
from backend.ingestion.parse import ParsedDocument, ParsedPage
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.prompts import render

log = logging.getLogger(__name__)

Scope = Literal["consolidated", "standalone"]
Confidence = Literal["high", "medium", "low"]


@dataclass
class FinancialRow:
    ticker: str
    fiscal_year: int
    scope: Scope
    metric: str
    value: float
    unit: str
    source_page: int
    raw_label: str
    raw_value: str
    confidence: Confidence
    method: str
    notes: list[str] = field(default_factory=list)


class ExtractedItem(BaseModel):
    """One line item as returned by the LLM extraction prompt."""

    metric: str = Field(description="One of the allowed metric keys")
    fiscal_year: int = Field(description="Year the fiscal year ends, e.g. 2025 for FY2024-25")
    value: float = Field(description="The number as printed, no unit conversion; negative if in parentheses")
    raw_label: str


class ExtractedPage(BaseModel):
    items: list[ExtractedItem] = Field(default_factory=list)


@dataclass
class StatementLine:
    label: str
    values: list[str]  # raw value tokens aligned to `years`
    years: list[int]


# A value token: 1,53,670 | (370) | -12.5 | 43.58 | — (nil)
_VALUE_TOKEN = r"(?:\(?-?\d[\d,]*(?:\.\d+)?\)?|[—–-])"  # noqa: S105 (regex, not a password)
_ROW_RE = re.compile(rf"^(?P<label>.*?[A-Za-z)].*?)\s+(?P<values>(?:\$?\s?{_VALUE_TOKEN}\s*)+)$")
_BARE_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")


def _year_header(line: str) -> list[int] | None:
    """Years listed on a header line, or None if the line is not a year header."""
    years = parse_fiscal_years(line)
    if len(years) < 2:
        stripped = re.sub(r"(?i)\b(year|years|ended|as at|as of|fy|particulars|note|notes|to|march|december|"
                          r"june|september|\d{1,2},?)\b", " ", line)  # fmt: skip
        bare = [int(y) for y in _BARE_YEAR.findall(stripped)]
        leftover = _BARE_YEAR.sub(" ", stripped)
        if len(bare) >= 2 and not re.search(r"\d", leftover):
            years = bare
    if len(years) >= 2 and len(set(years)) == len(years):
        return years
    return None


def statement_lines(text: str) -> list[StatementLine]:
    """Statement rows on a page, each aligned to the most recent year-header line above it."""
    out: list[StatementLine] = []
    years: list[int] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        header = _year_header(line)
        if header:
            years = header
            continue
        if not years:
            continue
        match = _ROW_RE.match(line)
        if not match:
            continue
        tokens = re.findall(_VALUE_TOKEN, match.group("values"))
        if len(tokens) < len(years):
            continue
        # Extra leading tokens are note references ("Revenue from operations 24 12,450 11,200").
        out.append(StatementLine(match.group("label").strip(" .:$"), tokens[-len(years) :], years))
    return out


def _scope(text: str) -> tuple[Scope, bool]:
    lowered = text.lower()
    if "standalone" in lowered:
        return "standalone", True
    if "consolidated" in lowered:
        return "consolidated", True
    return "consolidated", False


def _target_unit(currency: str, kind: str) -> tuple[str, str]:
    """(storage unit label, scale unit) for a metric kind."""
    if kind == "per_share":
        return currency, "unit"
    return (f"{currency} crore", "crore") if currency == "INR" else (f"{currency} million", "million")


@dataclass
class PageContext:
    ticker: str
    doc_year: int
    page: ParsedPage
    corpus: str = "india"

    @property
    def currency(self) -> str:
        return detect_currency(self.page.text, "USD" if self.corpus == "financebench" else "INR")

    @property
    def source_scale(self) -> tuple[str, bool]:
        units = detect_page_units(self.page.text)
        if units:
            return units[0], True
        return ("crore" if self.currency == "INR" else "million"), False


def _make_row(
    ctx: PageContext, metric: str, year: int, raw_value: str, label: str, method: str
) -> FinancialRow | None:
    value = 0.0 if raw_value.strip() in ("—", "–", "-") else parse_number(raw_value)
    if value is None:
        return None
    kind = BASE_METRICS[metric].kind
    unit_label, target_scale = _target_unit(ctx.currency, kind)
    src_scale, unit_known = ctx.source_scale
    if kind == "amount":
        value = round(convert(value, src_scale, target_scale), 4)
    scope, scope_known = _scope(ctx.page.text)
    notes = []
    if not scope_known:
        notes.append("scope not stated; assumed consolidated")
    if kind == "amount" and not unit_known:
        notes.append(f"unit not stated; assumed {src_scale}")
    return FinancialRow(
        ticker=ctx.ticker, fiscal_year=year, scope=scope, metric=metric, value=value, unit=unit_label,
        source_page=ctx.page.page_no, raw_label=label, raw_value=raw_value, confidence="medium" if notes else "high",
        method=method, notes=notes,
    )  # fmt: skip


def extract_rules(ctx: PageContext) -> list[FinancialRow]:
    rows: list[FinancialRow] = []
    seen: set[tuple[str, int]] = set()
    for line in statement_lines(ctx.page.text):
        metric = match_label(line.label)
        if metric is None:
            continue
        for year, raw_value in zip(line.years, line.values, strict=True):
            if (metric, year) in seen:  # first occurrence on a page wins
                continue
            row = _make_row(ctx, metric, year, raw_value, line.label, "rules")
            if row:
                seen.add((metric, year))
                rows.append(row)
    return _derive_total_debt(rows)


def _derive_total_debt(rows: list[FinancialRow]) -> list[FinancialRow]:
    """total_debt = non-current + current borrowings when the statement doesn't print a total."""
    have_total = {(r.fiscal_year, r.scope) for r in rows if r.metric == "total_debt"}
    parts: dict[tuple[int, str], list[FinancialRow]] = {}
    for r in rows:
        if r.metric in ("non_current_borrowings", "current_borrowings"):
            parts.setdefault((r.fiscal_year, r.scope), []).append(r)
    out = list(rows)
    for key, items in parts.items():
        if key in have_total or len({i.metric for i in items}) != 2:
            continue
        first = items[0]
        out.append(
            replace(
                first, metric="total_debt", value=round(sum(i.value for i in items), 4),
                raw_label=" + ".join(i.raw_label for i in items), raw_value=" + ".join(i.raw_value for i in items),
                method=first.method + "+sum", notes=[*first.notes, "sum of non-current and current borrowings"],
            )
        )  # fmt: skip
    return out


def looks_like_statement(page: ParsedPage) -> bool:
    """Only statement-like pages are sent to the LLM (saves free-tier quota)."""
    return sum(1 for line in statement_lines(page.text) if match_label(line.label)) >= 2


def extract_llm(ctx: PageContext, llm: LLMProvider) -> list[FinancialRow]:
    prompt = render(
        "extract_financials",
        page_text=ctx.page.text[:6000],
        doc_year=ctx.doc_year,
        metrics={k: m.name for k, m in BASE_METRICS.items()},
    )
    try:
        parsed, _ = complete_structured(llm, prompt, ExtractedPage)
    except LLMError as err:
        log.warning("llm extraction failed on page %s: %s", ctx.page.page_no, err)
        return []
    rows = []
    for item in parsed.items:
        if item.metric in BASE_METRICS:
            row = _make_row(ctx, item.metric, item.fiscal_year, str(item.value), item.raw_label, "llm")
            if row:
                rows.append(row)
    return _derive_total_debt(rows)


def merge(rule_rows: list[FinancialRow], llm_rows: list[FinancialRow]) -> list[FinancialRow]:
    def key(r: FinancialRow) -> tuple[int, str, str]:
        return (r.fiscal_year, r.scope, r.metric)

    llm_by_key = {key(r): r for r in llm_rows}
    out: list[FinancialRow] = []
    for r in rule_rows:
        other = llm_by_key.pop(key(r), None)
        if other is None:
            out.append(r)
        elif close_enough(r.value, other.value):
            out.append(replace(r, method=f"{r.method}+llm"))
        else:
            out.append(
                replace(r, confidence="low", notes=[*r.notes, f"llm read {other.value} (rules {r.value})"])
            )
    out.extend(replace(r, confidence="medium") for r in llm_by_key.values())
    return out


def validate(rows: list[FinancialRow]) -> list[FinancialRow]:
    """Sanity checks across metrics of the same (year, scope). Failures downgrade confidence to low."""
    by_key: dict[tuple[int, str], dict[str, FinancialRow]] = {}
    for r in rows:
        by_key.setdefault((r.fiscal_year, r.scope), {})[r.metric] = r

    def flag(r: FinancialRow, why: str) -> None:
        r.confidence = "low"
        r.notes.append(why)

    for metrics in by_key.values():
        for m in ("revenue", "total_income", "total_assets", "interest_earned", "deposits"):
            if m in metrics and metrics[m].value <= 0:
                flag(metrics[m], f"{m} should be positive")
        equity, assets = metrics.get("total_equity"), metrics.get("total_assets")
        if equity and assets and equity.value > assets.value:
            flag(equity, "equity exceeds total assets")
        top = metrics.get("total_income") or metrics.get("revenue")
        if top and "pat" in metrics and abs(metrics["pat"].value) > abs(top.value) * 1.05:
            flag(metrics["pat"], "profit larger than income")
        ebitda, ebit = metrics.get("ebitda"), metrics.get("operating_profit")
        if ebitda and ebit and ebit.value > ebitda.value + 1e-6:
            flag(ebit, "EBIT above EBITDA")
        if "eps" in metrics and "pat" in metrics and (metrics["eps"].value < 0) != (metrics["pat"].value < 0):
            flag(metrics["eps"], "EPS sign differs from profit")
    return rows


def extract_document(
    doc: ParsedDocument, ticker: str, fiscal_year: int, corpus: str = "india", llm: LLMProvider | None = None
) -> list[FinancialRow]:
    """All financial rows from a parsed document (rules, optional LLM cross-check, validation)."""
    rows: list[FinancialRow] = []
    for page in doc.pages:
        ctx = PageContext(ticker=ticker, doc_year=fiscal_year, page=page, corpus=corpus)
        rule_rows = extract_rules(ctx)
        llm_rows = extract_llm(ctx, llm) if llm is not None and looks_like_statement(page) else []
        rows.extend(merge(rule_rows, llm_rows) if llm_rows else rule_rows)
    # The same (year, scope, metric) may appear on several pages (highlights + statement + notes). Keep the
    # best: higher confidence first, then the earliest page (primary statements precede the notes).
    rank = {"high": 0, "medium": 1, "low": 2}
    best: dict[tuple[int, str, str], FinancialRow] = {}
    for r in rows:
        k = (r.fiscal_year, r.scope, r.metric)
        if k not in best or (rank[r.confidence], r.source_page) < (
            rank[best[k].confidence],
            best[k].source_page,
        ):
            best[k] = r
    return validate(list(best.values()))
