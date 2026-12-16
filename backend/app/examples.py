"""Example questions for the UI, generated from whatever corpus is ingested (fixtures locally, real reports live).

They cover each question type the agent handles, so the landing-page chips double as a tour of capabilities, and
they only ask for figures the corpus actually has: a bank gets net interest income instead of revenue, a trend
needs three years of data. `scripts/warm_cache.py` asks them once after a deploy so they answer instantly.
"""

from __future__ import annotations

from backend.core.fiscal import fy_label
from backend.db.repo import CompanyInfo


def _short(name: str) -> str:
    return name.replace(" Limited", "").replace(" Ltd", "").replace(" India", "").strip()


def _has(company: CompanyInfo, *metrics: str) -> bool:
    """True when the company has figures for all `metrics` (or when its metrics are unknown)."""
    return not company.metrics or all(m in company.metrics for m in metrics)


def example_questions(companies: list[CompanyInfo], limit: int = 6) -> list[dict[str, str]]:
    with_data = [c for c in companies if c.years]
    if not with_data:
        return []
    # prefer companies with the most years of data (trends need >= 2), then the ones with the usual P&L figures
    ranked = sorted(
        with_data, key=lambda c: (-len(c.data_years or c.years), not _has(c, "revenue"), c.ticker)
    )
    corporates = [c for c in ranked if _has(c, "revenue", "pat")]
    banks = [c for c in ranked if c not in corporates and _has(c, "net_interest_income")]
    a = corporates[0] if corporates else ranked[0]
    b = next((c for c in corporates if c is not a), None)
    latest = fy_label(a.years[-1])
    out: list[dict[str, str]] = []

    if _has(a, "revenue"):
        out.append({"kind": "lookup", "question": f"What was {_short(a.name)}'s revenue in {latest}?"})
    if len(a.data_years) >= 3 and _has(a, "operating_profit", "revenue"):
        out.append(
            {"kind": "trend",
             "question": f"What is {_short(a.name)}'s operating margin trend over the last 3 years?"}
        )  # fmt: skip
    elif banks:
        bank = banks[0]
        out.append(
            {"kind": "lookup",
             "question": f"What was {_short(bank.name)}'s net interest income in {fy_label(bank.years[-1])}?"}
        )  # fmt: skip
    if b is not None:
        common = sorted(set(a.years) & set(b.years))
        year = fy_label(common[-1]) if common else latest
        out.append(
            {"kind": "comparison",
             "question": f"Compare {_short(a.name)} and {_short(b.name)} net profit margin for {year}"}
        )  # fmt: skip
    grower = next(
        (c for c in (b, a) if c is not None and len(c.data_years) >= 2 and _has(c, "revenue")), None
    )
    if grower is not None:
        out.append(
            {"kind": "growth",
             "question": f"By how much did {_short(grower.name)}'s revenue grow in {fy_label(grower.years[-1])}?"}
        )  # fmt: skip
    explain = banks[0] if banks else (b or a)
    out.append(
        {
            "kind": "explanation",
            "question": f"What key risks did {_short(explain.name)} highlight in its "
            f"{fy_label(explain.years[-1])} annual report?",
        }
    )
    out.append({"kind": "guardrail", "question": f"Should I buy {_short(a.name)} shares?"})
    return out[:limit]
