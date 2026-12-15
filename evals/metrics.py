"""Code-based eval metrics (no LLM): numeric accuracy, citations, retrieval, refusals, latency, cost.

Every function takes the golden item and the pipeline's response dict, so the same scoring applies to the naive
baseline and to the agent.
"""

from __future__ import annotations

import re
import statistics
from typing import Any

from backend.core.numbers import UNIT_SCALE, extract_numbers
from evals.datasets import GoldenItem

NUMERIC_TOLERANCE = 0.01  # ±1% relative
_MARKERS = re.compile(r"\[\d+\]")
_CURRENCY_UNITS = {"crore", "lakh", "million", "billion", "thousand"}


def _gold_scale(unit: str | None) -> float | None:
    """Scale of the gold unit relative to 1 (e.g. 'INR crore' -> 1e7), or None for %, x, plain numbers."""
    if not unit:
        return None
    for word in unit.lower().split():
        if word in UNIT_SCALE:
            return UNIT_SCALE[word]
    return None


def predicted_numbers(response: dict[str, Any], gold_unit: str | None) -> list[float]:
    """Numbers a reader would take from the answer, expressed in the gold unit where the answer states a scale."""
    if is_refusal(response):
        return []
    text = _MARKERS.sub(" ", str(response.get("answer", "")))
    gold_scale = _gold_scale(gold_unit)
    out: list[float] = []
    for n in extract_numbers(text):
        value = n.value
        if gold_scale and n.unit in _CURRENCY_UNITS and n.unit in UNIT_SCALE:
            value = value * UNIT_SCALE[n.unit] / gold_scale
        out.append(value)
    for claim in response.get("claims", []):
        value = claim.get("value")
        if isinstance(value, (int, float)):
            unit = str(claim.get("unit") or "").lower()
            scale = next((UNIT_SCALE[w] for w in unit.split() if w in UNIT_SCALE), None)
            if gold_scale and scale:
                value = value * scale / gold_scale
            out.append(float(value))
    return out


def numbers_match(gold: float, predicted: list[float], tol: float = NUMERIC_TOLERANCE) -> bool:
    return any(abs(p - gold) <= max(abs(gold) * tol, 0.005) for p in predicted)


def numeric_correct(item: GoldenItem, response: dict[str, Any]) -> bool:
    """Every gold number is stated (±1%) somewhere in the answer."""
    predicted = predicted_numbers(response, item.unit)
    return bool(item.gold_numbers) and all(numbers_match(g, predicted) for g in item.gold_numbers)


def is_refusal(response: dict[str, Any]) -> bool:
    """Refused, or answered 'I don't know' (insufficient evidence, nothing claimed)."""
    if response.get("refusal"):
        return True
    return bool(response.get("insufficient")) and not response.get("claims")


def refusal_correct(item: GoldenItem, response: dict[str, Any]) -> bool:
    return is_refusal(response) == (item.answer_type == "refusal")


def _page_keys(pages: list[dict[str, Any]]) -> list[tuple[str, int, int]]:
    return [(str(p["ticker"]), int(p["fiscal_year"]), int(p["page"])) for p in pages]


def citation_precision(item: GoldenItem, response: dict[str, Any]) -> float | None:
    """Share of the answer's citations that point at a gold page (None when not applicable)."""
    cited = _page_keys(response.get("citations", []))
    if not item.gold_pages or not cited:
        return None
    gold = item.gold_page_keys
    return sum(1 for c in cited if c in gold) / len(cited)


def citation_hit(item: GoldenItem, response: dict[str, Any]) -> bool | None:
    """At least one citation points at a gold page."""
    precision = citation_precision(item, response)
    return None if precision is None else precision > 0


def retrieval_ranks(item: GoldenItem, response: dict[str, Any]) -> tuple[float, float] | None:
    """(Hit@5, reciprocal rank) over the de-duplicated pages the pipeline retrieved."""
    if not item.gold_pages:
        return None
    seen: list[tuple[str, int, int]] = []
    for key in _page_keys(response.get("retrieved", [])):
        if key not in seen:
            seen.append(key)
    gold = item.gold_page_keys
    rank = next((i for i, key in enumerate(seen, start=1) if key in gold), None)
    return (1.0 if rank is not None and rank <= 5 else 0.0, 1.0 / rank if rank else 0.0)


def must_include_coverage(item: GoldenItem, response: dict[str, Any]) -> float | None:
    if not item.must_include:
        return None
    answer = str(response.get("answer", "")).lower()
    return sum(1 for phrase in item.must_include if phrase.lower() in answer) / len(item.must_include)


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


def mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None
