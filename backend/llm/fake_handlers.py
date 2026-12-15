"""Heuristic implementations of each prompt for the FakeLLM.

Each handler receives the prompt's template variables and returns what a well-behaved model would return.
Agent-related handlers live in `backend/agent/fake_handlers.py` and are imported here so registration happens once.
"""

from __future__ import annotations

from typing import Any

from backend.core.metrics import match_label
from backend.core.numbers import parse_number
from backend.llm.fake import register


@register("extract_financials")
def extract_financials(v: dict[str, Any]) -> dict[str, Any]:
    """Same line-based reading as the rules extractor (so offline runs agree with it)."""
    from backend.ingestion.financials import statement_lines

    items = []
    seen: set[tuple[str, int]] = set()
    for line in statement_lines(v["page_text"]):
        metric = match_label(line.label)
        if not metric:
            continue
        for year, raw in zip(line.years, line.values, strict=True):
            value = 0.0 if raw in ("—", "–", "-") else parse_number(raw)
            if value is not None and (metric, year) not in seen:
                seen.add((metric, year))
                items.append({"metric": metric, "fiscal_year": year, "value": value, "raw_label": line.label})
    return {"items": items}


# Agent prompt handlers register themselves on import.
from backend.agent import fake_handlers as _agent_handlers  # noqa: E402,F401
