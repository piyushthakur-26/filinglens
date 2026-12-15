"""FakeLLM implementations of the agent prompts (deterministic heuristics; see backend/llm/fake.py).

They follow each prompt's contract using only the prompt's variables, so the full graph (tools, calculator,
verifier, repair loop) runs offline in CI. They are deliberately simple.
"""

from __future__ import annotations

import json
import re
from typing import Any

from backend.core.metrics import DERIVED_METRICS
from backend.core.numbers import extract_numbers, format_amount
from backend.llm.fake import register
from backend.retrieval.models import lexical_tokens

_REASON_CUES = re.compile(
    r"\b(due to|because|driven by|drivers?|reasons? (were|was|is|are)|main reasons|helped by|factors?|"
    r"impacted by|on account of|led to|attributable to|owing to|three factors|pressure)\b",
    re.I,
)


@register("understand")
def understand(v: dict[str, Any]) -> dict[str, Any]:
    detected = json.loads(v["detected"])
    return {
        "question_type": detected["question_type"],
        "companies": detected.get("unknown_companies", []),
        "tickers": detected["tickers"],
        "years": detected["years"],
        "metrics": detected["metrics"],
        "scope": detected["scope"],
        "is_follow_up": bool(v.get("history")) and detected.get("looks_follow_up", False),
        "standalone_question": v["question"],
    }


@register("plan")
def plan(v: dict[str, Any]) -> dict[str, Any]:
    company = v.get("company") or ""
    keywords = " ".join(t for t in lexical_tokens(v["question"]) if len(t) > 3)
    return {"queries": [f"{company} management discussion chairman {keywords}".strip()]}


@register("grade_evidence")
def grade_evidence(v: dict[str, Any]) -> dict[str, Any]:
    insufficient = []
    question_words = {t for t in lexical_tokens(v["question"]) if len(t) > 3}
    for sq in v["sub_questions"]:
        best = 0.0
        for e in sq["evidence"]:
            words = set(lexical_tokens(e["content"]))
            best = max(best, len(question_words & words) / max(1, len(question_words)))
        if best < 0.25:
            insufficient.append(sq["id"])
    return {"insufficient_ids": insufficient, "reason": "low keyword overlap" if insufficient else ""}


@register("rewrite_query")
def rewrite_query(v: dict[str, Any]) -> dict[str, Any]:
    company = v.get("company") or ""
    base = " ".join(t for t in lexical_tokens(v["question"]) if len(t) > 3)
    candidates = [
        f"{company} Management Discussion and Analysis {base}",
        f"{company} Chairman's message {base}",
    ]
    return {"queries": [q.strip() for q in candidates if q.strip() not in v["tried"]][:1]}


def _fmt(value: float, unit: str) -> str:
    if unit in ("%", "x"):
        return f"{value:.2f}{unit if unit == '%' else 'x'}"
    return format_amount(value, unit)


def _metric_claims(v: dict[str, Any]) -> list[dict[str, Any]]:
    """One claim per metric sub-question, from a calculation (derived) or a fact (base)."""
    claims = []
    facts = {(f["ticker"], f["metric"], f["fiscal_year"]): f for f in v["facts"]}
    calcs = {(c["ticker"], c["metric"], c["fiscal_year"]): c for c in v["calculations"]}
    for sq in v["sub_questions"]:
        if sq["kind"] != "metric":
            continue
        key = (sq["ticker"], sq["metric"], sq["fiscal_year"])
        fy = f"FY{sq['fiscal_year'] % 100}"
        if sq["metric"] in DERIVED_METRICS and key in calcs:
            c = calcs[key]
            text = f"{c['company']}'s {c['metric_name'].lower()} in {fy} was {_fmt(c['result'], c['unit'])}"
            claims.append(
                {"text": text, "value": round(c["result"], 2), "unit": c["unit"], "sources": [c["id"]]}
            )
        elif key in facts:
            f = facts[key]
            text = f"{f['company']}'s {f['scope']} {f['metric_name'].lower()} in {fy} was {_fmt(f['value'], f['unit'])}"
            claims.append({"text": text, "value": f["value"], "unit": f["unit"], "sources": [f["id"]]})
    return claims


def _reason_claims(v: dict[str, Any], limit: int = 3) -> list[dict[str, Any]]:
    """Explanations: sentences from the best-matching passages that contain cause/effect wording."""
    question_words = {t for t in lexical_tokens(v["question"]) if len(t) > 3}
    scored = []
    for e in v["evidence"]:
        for sentence in re.split(r"(?<=[.!?])\s+", e["content"].replace("\n", " ")):
            if len(sentence) < 30 or "[removed:" in sentence or "|" in sentence:
                continue
            overlap = len(question_words & set(lexical_tokens(sentence))) / max(1, len(question_words))
            cue = 0.3 if _REASON_CUES.search(sentence) else 0.0
            scored.append((overlap + cue, sentence.strip(), e["id"]))
    scored.sort(key=lambda s: -s[0])
    claims, seen = [], set()
    for score, sentence, eid in scored:
        if score < 0.35 or sentence in seen:
            continue
        seen.add(sentence)
        claims.append({"text": sentence, "value": None, "unit": None, "sources": [eid]})
        if len(claims) >= limit:
            break
    return claims


def _narrative(claims: list[dict[str, Any]]) -> str:
    lines = []
    for c in claims:
        markers = "".join(f"[{s}]" for s in c["sources"])
        lines.append(f"{c['text'].rstrip('.')}. {markers}")
    return " ".join(lines)


@register("answer")
def answer(v: dict[str, Any]) -> dict[str, Any]:
    claims = [] if v["question_type"] == "explanation" else _metric_claims(v)
    if not claims:
        claims = _reason_claims(v)
    if not claims:
        return {
            "narrative": "I couldn't find this in the reports I have.",
            "claims": [],
            "insufficient": True,
        }
    return {"narrative": _narrative(claims), "claims": claims, "insufficient": False}


@register("repair")
def repair(v: dict[str, Any]) -> dict[str, Any]:
    """Drop the claims the verifier rejected."""
    previous = v["previous"]
    bad = {c["claim_index"] for c in v["checks"] if c["status"] == "unverified"}
    claims = [c for i, c in enumerate(previous["claims"]) if i not in bad]
    if not claims:
        return {
            "narrative": "I couldn't verify an answer from the reports.",
            "claims": [],
            "insufficient": True,
        }
    return {"narrative": _narrative(claims), "claims": claims, "insufficient": False}


@register("baseline_answer")
def baseline_answer(v: dict[str, Any]) -> dict[str, Any]:
    """Naive single-call RAG: best-overlapping sentence/row from the top passages, first number in it.

    No SQL, no calculator, no unit handling - which is the point of the baseline."""
    question_words = {t for t in lexical_tokens(v["question"]) if len(t) > 3}
    best: tuple[float, str, str] | None = None
    for e in v["evidence"]:
        for line in re.split(r"(?<=[.!?])\s+|\n", e["content"]):
            line = line.strip(" |")
            if len(line) < 8 or "[removed:" in line:
                continue
            overlap = len(question_words & set(lexical_tokens(line))) / max(1, len(question_words))
            if best is None or overlap > best[0]:
                best = (overlap, line, e["id"])
    if best is None or best[0] < 0.2:
        return {"narrative": "The passages don't answer this.", "claims": [], "insufficient": True}
    numbers = extract_numbers(best[1])
    value = numbers[0].value if numbers else None
    claim = {"text": best[1].replace(" | ", " "), "value": value, "unit": None, "sources": [best[2]]}
    return {"narrative": f"{claim['text']} [{best[2]}]", "claims": [claim], "insufficient": False}
