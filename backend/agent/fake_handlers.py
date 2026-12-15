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
    if not claims and v["question_type"] != "explanation" and not v.get("facts"):
        # No structured facts (e.g. the SQL tool is switched off): read a number from the passages, like the
        # naive baseline does.
        read = baseline_answer({"question": v["question"], "evidence": v.get("evidence", [])})
        claims = [c for c in read["claims"] if c.get("value") is not None]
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


# ---- eval prompts (judges, golden-set drafting) --------------------------------------------------------------

_MARKER = re.compile(r"\[\d+\]|\[[FCE]\d+\]")
_UNIT_WORDS = {"crore", "lakh", "million", "billion", "thousand", "rupee", "rupees"}


@register("judge_faithfulness")
def judge_faithfulness(v: dict[str, Any]) -> dict[str, Any]:
    """Supported = every number in the claim appears in some source, and most of its words do too."""
    from backend.core.numbers import UNIT_SCALE

    sources = [s["text"] for s in v["sources"]]
    source_numbers = [n.value for text in sources for n in extract_numbers(text)]
    source_words = set(lexical_tokens(" ".join(sources)))

    def on_sources(value: float, unit: str | None) -> bool:
        # a figure stated in crore may be printed in lakh/million on the page: try every scale
        scales = [UNIT_SCALE[unit] / s for s in UNIT_SCALE.values()] if unit in UNIT_SCALE else [1.0]
        return any(abs(value * k - b) <= max(0.011, abs(b) * 0.005) for k in scales for b in source_numbers)

    verdicts = []
    for i, claim in enumerate(v["claims"]):
        text = _MARKER.sub("", claim)
        numbers_ok = all(on_sources(n.value, n.unit) for n in extract_numbers(text))
        words = {t for t in lexical_tokens(text) if len(t) > 3} - _UNIT_WORDS
        overlap = len(words & source_words) / max(1, len(words))
        verdicts.append(
            {"claim": i, "supported": numbers_ok and overlap >= 0.3, "reason": f"overlap {overlap:.2f}"}
        )
    return {"verdicts": verdicts}


@register("judge_explanation")
def judge_explanation(v: dict[str, Any]) -> dict[str, Any]:
    """Score by coverage of the key points (or of the reference's words when there are none)."""
    answer = v["answer"].lower()
    points = [p.lower() for p in v.get("key_points") or []]
    if points:
        covered = [p for p in points if p in answer]
        coverage = len(covered) / len(points)
        missing = [p for p in points if p not in covered]
    else:
        ref = {t for t in lexical_tokens(v["reference"]) if len(t) > 3}
        coverage = len(ref & set(lexical_tokens(answer))) / max(1, len(ref))
        missing = []
    return {
        "score": 1 + round(4 * coverage),
        "missing": missing,
        "errors": [],
        "reason": f"coverage {coverage:.2f}",
    }


@register("golden_candidates")
def golden_candidates(v: dict[str, Any]) -> dict[str, Any]:
    """Lookup questions from statement rows on the page whose label maps to a known metric."""
    from backend.core.metrics import match_label, metric_name
    from backend.core.numbers import parse_number
    from backend.ingestion.financials import statement_lines

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in statement_lines(v["text"]):
        metric = match_label(line.label)
        if not metric or metric in seen or not line.values or not line.years:
            continue
        value = parse_number(line.values[0])
        if value is None:
            continue
        seen.add(metric)
        year = line.years[0]
        out.append({
            "question": f"What was {v['company']}'s {metric_name(metric).lower()} in FY{year % 100:02d}?",
            "answer": value, "answer_type": "number", "unit": None, "question_type": "lookup", "must_include": [],
        })  # fmt: skip
        if len(out) >= int(v.get("n", 3)):
            break
    return {"candidates": out}
