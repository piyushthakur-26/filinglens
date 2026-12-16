"""Turn the final agent state into the API response: numbered citations, claim statuses, chart data, follow-ups."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from backend.agent.state import (
    AgentState,
    AnswerDraft,
    Calculation,
    Citation,
    Entities,
    Evidence,
    Fact,
    VerificationReport,
)
from backend.core.fiscal import fy_label
from backend.core.metrics import DERIVED_METRICS, metric_name
from backend.core.numbers import format_amount, format_indian
from backend.guardrails.checks import DISCLAIMER

if TYPE_CHECKING:
    from backend.agent.graph import AgentDeps

_PARTS_SEP = re.compile(r"\s+[+-]\s+")
_MARKER_GROUP = re.compile(r"\[((?:[FCE]\d+)(?:\s*[,;]\s*[FCE]\d+)*)\]")
_ADJACENT = re.compile(r"\](\s*)\[")


def _doc_label(company: str, doc_type: str, year: int, page: int) -> str:
    kind = {"annual_report": "AR", "10k": "10-K", "10q": "10-Q"}.get(doc_type, doc_type.replace("_", " "))
    return f"{company.replace(' Ltd', '').replace(' Limited', '')} {kind} {fy_label(year)} · p.{page}"


class CitationIndex:
    """Maps source IDs (F#, C#, E#) to numbered, de-duplicated (document, page) citations."""

    def __init__(self, facts: list[Fact], calcs: list[Calculation], evidence: list[Evidence],
                 doc_types: dict[int, str]) -> None:  # fmt: skip
        self.facts = {f.id: f for f in facts}
        self.calcs = {c.id: c for c in calcs}
        self.evidence = {e.id: e for e in evidence}
        self.doc_types = doc_types
        self.citations: list[Citation] = []
        self._by_page: dict[tuple[int, int], Citation] = {}

    def _add(self, sid: str, doc_id: int, ticker: str, company: str, year: int, page: int, url: str | None,
             snippet: str, highlights: list[str] | None = None) -> int:  # fmt: skip
        key = (doc_id, page)
        if key not in self._by_page:
            doc_type = self.doc_types.get(doc_id, "annual_report")
            cit = Citation(n=len(self.citations) + 1, source_ids=[sid], document_id=doc_id, ticker=ticker,
                           company=company, fiscal_year=year, doc_type=doc_type, page=page,
                           label=_doc_label(company, doc_type, year, page), source_url=url, snippet=snippet[:600])  # fmt: skip
            self.citations.append(cit)
            self._by_page[key] = cit
        cit = self._by_page[key]
        if sid not in cit.source_ids:
            cit.source_ids.append(sid)
        if not cit.snippet and snippet:
            cit.snippet = snippet[:600]
        for h in highlights or []:
            if h and h not in cit.highlights:
                cit.highlights.append(h)
        return cit.n

    def numbers_for(self, sid: str) -> list[int]:
        if sid in self.facts:
            f = self.facts[sid]
            snippet = f"{metric_name(f.metric)}: {format_amount(f.value, f.unit)}"
            # combined figures ("2,900 + 820", bank NII "earned - expended"): highlight each printed part
            parts = [p.strip() for p in _PARTS_SEP.split(f.raw_value or "") if p.strip()]
            return [self._add(sid, f.document_id, f.ticker, f.company, f.doc_year, f.source_page, f.source_url,
                              snippet, parts or [format_indian(f.value, 0 if float(f.value).is_integer() else 2)])]  # fmt: skip
        if sid in self.calcs:
            out: list[int] = []
            for fid in self.calcs[sid].inputs.values():
                out += [n for n in self.numbers_for(fid) if n not in out]
            return out
        if sid in self.evidence:
            e = self.evidence[sid]
            return [self._add(sid, e.document_id, e.ticker, e.company, e.fiscal_year, e.page, e.source_url,
                              e.content)]  # fmt: skip
        return []

    def render_markers(self, text: str) -> str:
        """'[F1][C2]' / '[F1, E3]' -> '[1][2]' (numbers the UI turns into citation chips)."""

        def repl(m: re.Match[str]) -> str:
            nums: list[int] = []
            for sid in re.split(r"\s*[,;]\s*", m.group(1)):
                nums += [n for n in self.numbers_for(sid) if n not in nums]
            return "".join(f"[{n}]" for n in nums)

        text = _ADJACENT.sub(r"]\1[", text)
        rendered = _MARKER_GROUP.sub(repl, text)
        # collapse duplicate adjacent markers like [1][1]
        return re.sub(r"(\[\d+\])(?:\1)+", r"\1", rendered)


def _chart(e: Entities, facts: list[Fact], calcs: list[Calculation], qtype: str) -> dict[str, Any] | None:
    """Bar chart for comparisons, line chart for multi-year trends (only from verified-source numbers)."""
    metric = next((m for m in e.metrics), None)
    if not metric or qtype not in ("comparison", "calculation", "lookup"):
        return None
    if len(e.years) < 2 and len(e.tickers) < 2:
        return None
    points: dict[str, dict[int, float]] = {}
    unit = "%"
    if metric in DERIVED_METRICS:
        for c in calcs:
            if c.metric == metric:
                points.setdefault(c.company, {})[c.fiscal_year] = round(c.result, 2)
                unit = c.unit
    else:
        for f in facts:
            if f.metric == metric:
                points.setdefault(f.company, {})[f.fiscal_year] = f.value
                unit = f.unit
    if not points or sum(len(v) for v in points.values()) < 2:
        return None
    years = sorted({y for v in points.values() for y in v})
    return {
        "type": "line" if len(years) >= 2 and len(points) == 1 else "bar",
        "title": f"{metric_name(metric)}"
        + (
            f" · {fy_label(years[0])}–{fy_label(years[-1])}" if len(years) > 1 else f" · {fy_label(years[0])}"
        ),
        "unit": unit,
        "x": [fy_label(y) for y in years],
        "series": [
            {"name": company, "values": [vals.get(y) for y in years]} for company, vals in points.items()
        ],
    }


def _follow_ups(e: Entities, qtype: str, deps: AgentDeps) -> list[str]:
    out: list[str] = []
    if not e.tickers:
        return out
    first = deps.directory.get(e.tickers[0])
    name = first.name.replace(" Ltd", "") if first else e.tickers[0]
    metric = e.metrics[0] if e.metrics else None
    if metric and first and e.years:
        earlier = [y for y in first.years if y < min(e.years)]
        if earlier:
            out.append(f"And what about {fy_label(earlier[-1])}?")
        if len(e.years) == 1 and len(first.years) >= 2:
            out.append(
                f"What is {name}'s {metric_name(metric).lower()} trend over the last {len(first.years)} years?"
            )
    others = [c for c in deps.directory.all() if c.ticker not in e.tickers]
    if metric and others:
        out.append(f"Compare {name} and {others[0].name.replace(' Ltd', '')} {metric_name(metric).lower()}"
                   + (f" for {fy_label(e.years[-1])}" if e.years else ""))  # fmt: skip
    if qtype != "explanation":
        out.append(f"What reasons did {name}'s management give for the change?")
    else:
        out.append(f"What risks does {name} highlight in its annual report?")
    return out[:3]


def build_response(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    base: dict[str, Any] = {
        "answer": "",
        "claims": [],
        "citations": [],
        "verification": {
            "status": "not_applicable",
            "issues": [],
            "numbers_checked": 0,
            "numbers_verified": 0,
        },
        "chart": None,
        "question_type": state.get("question_type", "lookup"),
        "entities": state.get("entities") or {},
        "follow_ups": [],
        "refusal": None,
        "disclaimer": DISCLAIMER,
        "steps": state.get("tool_calls", []),
        "evidence": [],
    }
    blocked = state.get("blocked")
    if blocked:
        base["answer"] = blocked["message"]
        base["refusal"] = blocked
        if blocked.get("kind") == "no_data":
            # only companies with at least one ingested report (the manifest also lists ones still to come)
            covered = ", ".join(c.name for c in deps.directory.all() if c.years)
            base["answer"] += f"\n\nCompanies I cover: {covered}." if covered else ""
        return base
    if state.get("error") and not state.get("draft"):
        message = (
            "This question needed more steps than the demo budget allows. Try a narrower question."
            if str(state["error"]).startswith("budget")
            else "The language model is unavailable right now. Please try again in a minute."
        )
        base["answer"] = message
        base["refusal"] = {"kind": "error", "message": message}
        return base

    facts = [Fact.model_validate(f) for f in state.get("facts", [])]
    calcs = [Calculation.model_validate(c) for c in state.get("calculations", [])]
    evidence = [Evidence.model_validate(x) for x in state.get("evidence", [])]
    draft = AnswerDraft.model_validate(
        state.get("draft") or {"narrative": "", "claims": [], "insufficient": True}
    )
    report = VerificationReport.model_validate(state.get("verification") or {"status": "not_applicable"})
    e = Entities.model_validate(state.get("entities") or {})
    doc_types = {x.document_id: x.doc_type for x in evidence}
    index = CitationIndex(facts, calcs, evidence, doc_types)

    status_by_claim = {c.claim_index: c for c in report.checks}
    claims = []
    for i, claim in enumerate(draft.claims):
        check = status_by_claim.get(i)
        nums: list[int] = []
        for sid in claim.sources:
            nums += [n for n in index.numbers_for(sid) if n not in nums]
        claims.append({**claim.model_dump(), "citations": nums, "status": check.status if check else "unverified",
                       "reason": check.reason if check else ""})  # fmt: skip
        if claim.value is not None:  # passages: mark the claimed figure as printed (Indian grouping)
            for n in nums:
                cit = index.citations[n - 1]
                if any(sid.startswith("E") for sid in cit.source_ids):
                    text = format_indian(claim.value, 0 if float(claim.value).is_integer() else 2)
                    if text not in cit.highlights:
                        cit.highlights.append(text)

    narrative = index.render_markers(draft.narrative)
    numeric_claims = [c for c in claims if c["value"] is not None]
    if (
        numeric_claims
        and not any(c["status"] == "verified" for c in numeric_claims)
        and report.status == "unverified"
    ):
        narrative = (
            "I found figures for this question but couldn't verify them against the cited pages, so I won't state "
            "them as fact. Please check the sources below."
        )
    elif report.status == "partial":
        bad = sum(1 for c in claims if c["status"] == "unverified")
        loose = sum(1 for i in report.issues if i.startswith("narrative"))
        what = (
            f"{bad} statement{'s' if bad != 1 else ''}"
            if bad
            else f"{loose} number{'s' if loose != 1 else ''} in this answer"
        )
        narrative += f"\n\n> ⚠️ {what} could not be verified against the source pages."
    if draft.insufficient and not claims:
        report = VerificationReport(status="not_applicable", issues=report.issues)

    used = {s for c in draft.claims for s in c.sources}
    base.update(
        answer=narrative,
        claims=claims,
        citations=[c.model_dump() for c in index.citations],
        verification=report.model_dump(exclude={"checks"}),
        chart=_chart(e, facts, calcs, base["question_type"]) if not draft.insufficient else None,
        follow_ups=_follow_ups(e, base["question_type"], deps),
        evidence=[
            {
                "id": x.id,
                "label": _doc_label(x.company, x.doc_type, x.fiscal_year, x.page),
                "document_id": x.document_id,
                "ticker": x.ticker,
                "fiscal_year": x.fiscal_year,
                "page": x.page,
                "content": x.content[:800],
                "used": x.id in used,
                "injection_flagged": x.injection_flagged,
            }
            for x in evidence[:12]
        ],
        insufficient=draft.insufficient,
        retrieved=_retrieved_pages(facts, evidence),
    )
    return base


def _retrieved_pages(facts: list[Fact], evidence: list[Evidence]) -> list[dict[str, Any]]:
    """Pages the agent looked at, in order: SQL-fact source pages first, then search results (for evals)."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    keys = [(f.ticker, f.doc_year, f.source_page) for f in facts] + [
        (x.ticker, x.fiscal_year, x.page) for x in evidence
    ]
    for key in keys:
        if key not in seen:
            seen.add(key)
            out.append({"ticker": key[0], "fiscal_year": key[1], "page": key[2]})
    return out
