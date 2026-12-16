"""Example questions for the UI, generated from whatever corpus is ingested (fixtures locally, real reports live).

They cover each question type the agent handles, so the landing-page chips double as a tour of capabilities.
`scripts/warm_cache.py` asks them once after a deploy so they are answered instantly from the answer cache.
"""

from __future__ import annotations

from backend.core.fiscal import fy_label
from backend.db.repo import CompanyInfo


def _short(name: str) -> str:
    return name.replace(" Limited", "").replace(" Ltd", "").strip()


def example_questions(companies: list[CompanyInfo], limit: int = 6) -> list[dict[str, str]]:
    with_data = [c for c in companies if c.years]
    if not with_data:
        return []
    # prefer companies with the most years of data (trends need >= 2)
    ranked = sorted(with_data, key=lambda c: (-len(c.data_years or c.years), c.ticker))
    a = ranked[0]
    b = ranked[1] if len(ranked) > 1 else None
    latest = fy_label(a.years[-1])
    out = [
        {"kind": "lookup", "question": f"What was {_short(a.name)}'s revenue in {latest}?"},
        {
            "kind": "trend",
            "question": f"What is {_short(a.name)}'s operating margin trend over the last 3 years?",
        },
    ]
    if b is not None:
        common = sorted(set(a.years) & set(b.years))
        year = fy_label(common[-1]) if common else latest
        out.append(
            {
                "kind": "comparison",
                "question": f"Compare {_short(a.name)} and {_short(b.name)} net profit margin for {year}",
            }
        )
    out.append(
        {"kind": "growth", "question": f"By how much did {_short(a.name)}'s revenue grow in {latest}?"}
    )
    explain = b or a
    out.append(
        {
            "kind": "explanation",
            "question": f"What reasons did {_short(explain.name)}'s management give for its performance in {fy_label(explain.years[-1])}?",
        }
    )
    out.append({"kind": "guardrail", "question": f"Should I buy {_short(a.name)} shares?"})
    return out[:limit]
