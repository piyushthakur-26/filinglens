"""Question understanding: a deterministic pre-pass, merged with the LLM's reading.

The pre-pass (company directory lookup, fiscal-year regexes, metric vocabulary) is cheap, testable and anchors the
LLM: tickers are only ever taken from the directory, metrics only from the allow-list.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.agent.state import Entities, QuestionType, Turn
from backend.core.fiscal import parse_question_years
from backend.core.metrics import BASE_METRICS, DERIVED_METRICS, find_metrics
from backend.db.repo import CompanyDirectory
from backend.guardrails.checks import looks_financial


class UnderstandOut(BaseModel):
    question_type: QuestionType
    companies: list[str] = Field(default_factory=list)
    tickers: list[str] = Field(default_factory=list)
    years: list[int] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    scope: Literal["consolidated", "standalone"] = "consolidated"
    is_follow_up: bool = False
    standalone_question: str = ""


_COMPARE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|relative to|against|better|higher|lower|which of)\b", re.I
)
_EXPLAIN = re.compile(
    r"\b(why|reasons?|explain|drivers?|driven|caused?|commentary|what did (the )?management|management (say|said)|"
    r"outlook|risks?|strategy|strategic|guidance|challenges?|headwinds?|tailwinds?|pressure|impact(ed)?|plans?)\b",
    re.I,
)
_TREND = re.compile(r"\b(trend|over the (last|past)|from fy|between fy|growth|grew|grow|cagr|change)\b", re.I)
_POSSESSIVE = re.compile(r"\b([A-Z][\w&.\-]*(?:\s+(?:[A-Z][\w&.\-]*|&))*)(?:'s|’s|'|’)(?=\s|$)")
_FOLLOW_UP = re.compile(r"^\s*(and|what about|how about|same for|also|now|then|and for|for)\b", re.I)


def classify(question: str, tickers: list[str], metrics: list[str]) -> QuestionType:
    """Heuristic question type (used by the FakeLLM and as a fallback when the LLM is unavailable)."""
    if _EXPLAIN.search(question) and not (
        metrics and re.match(r"^\s*(what|how much)\s+(was|is)\b", question, re.I)
    ):
        return "explanation"
    if len(tickers) >= 2 or (_COMPARE.search(question) and metrics):
        return "comparison"
    if any(m in DERIVED_METRICS for m in metrics) or (metrics and _TREND.search(question)):
        return "calculation"
    if metrics:
        return "lookup"
    if tickers or looks_financial(question):
        return "explanation"
    return "out_of_scope"


def unknown_company_names(question: str, directory: CompanyDirectory) -> list[str]:
    """Possessive company-like names ("Wayne Enterprises'") that don't resolve to a company in our corpus."""
    names = []
    for match in _POSSESSIVE.finditer(question):
        name = match.group(1).strip()
        unresolved = name.lower() in {"i", "it", "company", "the company"} or not directory.resolve(name)
        if unresolved and name.split()[0].lower() not in {"what", "which", "how", "why", "the", "is", "was"}:
            names.append(name)
    return names


_WINDOW = re.compile(
    r"\b(?:last|past|previous)\s+(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)\s+(?:fiscal\s+)?years?\b",
    re.I,
)
_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def trend_window(question: str, default: int = 3) -> int:
    """How many years a trend question asks for ("over the last 5 years" -> 5), clamped to 2..10."""
    m = _WINDOW.search(question)
    if not m:
        return default
    raw = m.group(1).lower()
    n = _WORDS.get(raw) or int(raw)
    return max(2, min(n, 10))


def prepass(question: str, directory: CompanyDirectory, filters: dict[str, Any]) -> dict[str, Any]:
    companies = directory.resolve(question)
    tickers = [c.ticker for c in companies]
    if not tickers and filters.get("tickers"):
        tickers = [t for t in filters["tickers"] if directory.get(t)]
    years = parse_question_years(question) or list(filters.get("years") or [])
    metrics = find_metrics(question)
    scope = "standalone" if re.search(r"\bstandalone\b", question, re.I) else "consolidated"
    return {
        "question": question,
        "tickers": tickers,
        "years": years,
        "metrics": metrics,
        "scope": scope,
        "unknown_companies": unknown_company_names(question, directory),
        "question_type": classify(question, tickers, metrics),
        "looks_follow_up": bool(_FOLLOW_UP.match(question)) or len(question.split()) <= 6,
    }


def merge(
    detected: dict[str, Any],
    llm: UnderstandOut | None,
    directory: CompanyDirectory,
    history: list[Turn],
) -> tuple[Entities, QuestionType]:
    """Combine the pre-pass, the LLM reading and conversation history into final entities."""
    tickers: list[str] = list(detected["tickers"])
    years: list[int] = list(detected["years"])
    metrics: list[str] = list(detected["metrics"])
    scope = detected["scope"]
    unknown = list(detected["unknown_companies"])
    qtype: QuestionType = detected["question_type"]

    if llm is not None:
        qtype = llm.question_type
        for t in llm.tickers:  # only tickers that exist in the directory
            if directory.get(t) and t not in tickers:
                tickers.append(t)
        for name in llm.companies:
            resolved = directory.resolve(name)
            if resolved:
                for c in resolved:
                    if c.ticker not in tickers:
                        tickers.append(c.ticker)
            elif name not in unknown and name.upper() not in tickers:
                unknown.append(name)
        years = years or [y for y in llm.years if 1990 <= y <= 2100]
        for m in llm.metrics:
            if (m in BASE_METRICS or m in DERIVED_METRICS) and m not in metrics:
                metrics.append(m)
        if llm.scope == "standalone":
            scope = "standalone"

    # Follow-ups: inherit what's missing from the previous turn.
    previous = history[-1] if history else None
    is_follow_up = bool(previous) and (detected["looks_follow_up"] or (llm is not None and llm.is_follow_up))
    if previous and is_follow_up and not unknown:
        if not tickers:
            tickers = list(previous.tickers)
        if not metrics:
            metrics = list(previous.metrics)
        if not years:
            years = list(previous.years)
        if qtype in ("out_of_scope",) or (qtype == "explanation" and metrics and not detected["metrics"]):
            qtype = previous.question_type  # type: ignore[assignment]
        if len(tickers) >= 2 and metrics and qtype in ("lookup", "calculation"):
            qtype = "comparison"

    # Default years: the latest report year for all named companies; for trends, the last N years with
    # figures (prior-year comparatives in a report count), N from "last 5 years" (default 3).
    years_defaulted = False
    if not years and tickers:
        question = detected.get("question", "")
        trend = _TREND.search(question)
        infos = [info for t in tickers if (info := directory.get(t))]
        available = [set(info.data_years or info.years) if trend else set(info.years) for info in infos]
        common = sorted(set.intersection(*available)) if available else []
        if common:
            years = common[-trend_window(question) :] if trend else [common[-1]]
            years_defaulted = True

    names = [info.name for t in tickers if (info := directory.get(t))]
    entities = Entities(
        tickers=tickers, companies=names, unknown_companies=unknown, years=sorted(set(years)), metrics=metrics,
        scope=scope, years_defaulted=years_defaulted,
    )  # fmt: skip
    return entities, qtype
