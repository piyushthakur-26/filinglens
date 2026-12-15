"""The FilingLens agent: an explicit, bounded LangGraph state machine.

    input_guard ─► understand ─► plan ─► act ─► grade_evidence ─┬─► answer ─► verify ─┬─► finalize ─► END
         │              │                 ▲                     │                     │
         │              │                 └──── rewrite_query ◄─┘ (max 2)   repair ◄──┘ (once)
         └──────────────┴─► finalize (refusals: advice, out of scope, no data)

Why a fixed graph rather than a free-running ReAct loop: every path is bounded (step limit, rewrite limit, one
repair), each step is visible in the UI timeline and in traces, and cost per question is predictable.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from backend.agent import understanding
from backend.agent.calculator import CalculatorError, evaluate
from backend.agent.state import (
    AgentState,
    AnswerDraft,
    Calculation,
    Entities,
    Evidence,
    Fact,
    SubQuestion,
    Turn,
    VerificationReport,
)
from backend.agent.tools import FinancialsTool, ToolCall, timed_search
from backend.agent.verify import Verifier
from backend.app.settings import Settings
from backend.core.fiscal import fy_label
from backend.core.metrics import BASE_METRICS, DERIVED_METRICS, metric_name, search_terms
from backend.core.tracing import NOOP_TRACE, RequestTrace, SpanType
from backend.db.repo import CompanyDirectory, PageStore
from backend.guardrails.checks import check_input, refusal_message, sanitize_document_text
from backend.llm.base import BudgetExceededError, LLMError, LLMProvider, complete_structured
from backend.llm.prompts import render
from backend.retrieval.search import Filters, Retriever

log = logging.getLogger(__name__)

MAX_SUB_QUESTIONS = 12
MAX_EVIDENCE_FOR_ANSWER = 10


class PlanOut(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


class GradeOut(BaseModel):
    insufficient_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class RewriteOut(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


@dataclass
class AgentDeps:
    settings: Settings
    llm: LLMProvider
    retriever: Retriever
    financials: FinancialsTool
    directory: CompanyDirectory
    pages: PageStore
    corpora: tuple[str, ...] = ()
    started_at: float = field(default_factory=time.monotonic)
    trace: RequestTrace = NOOP_TRACE


# --------------------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------------------


def _llm_structured(deps: AgentDeps, prompt_id: str, schema: type[BaseModel], **variables: Any) -> Any:
    parsed, _ = complete_structured(deps.llm, render(prompt_id, **variables), schema)
    return parsed


def _required_inputs(metric: str, year: int) -> list[tuple[str, int]]:
    """Base metrics (and years) needed to answer a metric sub-question."""
    if metric in DERIVED_METRICS:
        d = DERIVED_METRICS[metric]
        needed = [(i, year) for i in d.inputs]
        if d.needs_previous_year:
            needed += [(i, year - 1) for i in d.inputs]
        return needed
    return [(metric, year)]


def _fact_view(f: Fact) -> dict[str, Any]:
    return {**f.model_dump(), "metric_name": metric_name(f.metric)}


def _calc_view(c: Calculation) -> dict[str, Any]:
    return {**c.model_dump(), "metric_name": metric_name(c.metric)}


def _select_evidence(evidence: list[Evidence], limit: int = MAX_EVIDENCE_FOR_ANSWER) -> list[Evidence]:
    """Interleave evidence across sub-questions so every company/year gets a share of the context."""
    groups: dict[str | None, list[Evidence]] = {}
    for e in sorted(evidence, key=lambda e: -e.score):
        groups.setdefault(e.sub_question_id, []).append(e)
    out: list[Evidence] = []
    while len(out) < limit and any(groups.values()):
        for key in list(groups):
            if groups[key] and len(out) < limit:
                out.append(groups[key].pop(0))
    return out


def _steps(state: AgentState) -> int:
    return int(state.get("step_count", 0)) + 1


# --------------------------------------------------------------------------------------------------------------
# graph
# --------------------------------------------------------------------------------------------------------------


_TRACE_KEYS = (
    "blocked",
    "error",
    "question_type",
    "entities",
    "sub_questions",
    "grade",
    "verification",
    "draft",
)


def _trace_view(update: dict[str, Any] | None) -> dict[str, Any]:
    """What a node decided, without the bulky evidence/fact lists (those appear as tool spans)."""
    update = update or {}
    view = {k: update[k] for k in _TRACE_KEYS if update.get(k)}
    for k in ("evidence", "facts", "calculations"):
        if k in update:
            view[f"{k}_count"] = len(update[k])
    if update.get("response"):
        view["answer"] = str(update["response"].get("answer", ""))[:2000]
    return view


def build_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver[Any] | None = None) -> Any:
    settings = deps.settings

    def over_budget(state: AgentState) -> bool:
        return (
            state.get("step_count", 0) >= settings.agent_max_steps
            or time.monotonic() - deps.started_at > settings.agent_timeout_s
        )

    # ---- 1. input_guard -------------------------------------------------------------------------------------
    def input_guard(state: AgentState) -> dict[str, Any]:
        verdict = check_input(state["question"], settings.max_question_chars)
        update: dict[str, Any] = {"question": verdict.question, "step_count": _steps(state)}
        if not verdict.ok:
            update["blocked"] = {"kind": verdict.kind, "message": verdict.message}
            update["question_type"] = "out_of_scope"
        return update

    # ---- 2. understand --------------------------------------------------------------------------------------
    def understand(state: AgentState) -> dict[str, Any]:
        question = state["question"]
        history = [Turn.model_validate(t) for t in state.get("history", [])]
        detected = understanding.prepass(question, deps.directory, state.get("filters") or {})
        llm_out: understanding.UnderstandOut | None = None
        try:
            llm_out = _llm_structured(
                deps, "understand", understanding.UnderstandOut,
                question=question, history=[t.model_dump() for t in history],
                known_companies=[f"{c.ticker}: {c.name}" for c in deps.directory.all()],
                metrics=[*BASE_METRICS, *DERIVED_METRICS], detected=json.dumps(
                    {k: v for k, v in detected.items() if k != "question"}),
            )  # fmt: skip
        except BudgetExceededError:
            raise
        except LLMError as err:  # degrade gracefully to the deterministic reading
            log.warning("understand: LLM unavailable, using pre-pass: %s", err)
        entities, qtype = understanding.merge(detected, llm_out, deps.directory, history)
        update: dict[str, Any] = {
            "entities": entities.model_dump(),
            "question_type": qtype,
            "step_count": _steps(state),
        }
        # Refusals decided here: out of scope, or companies/years we have no reports for.
        if qtype == "out_of_scope":
            update["blocked"] = {"kind": "out_of_scope", "message": refusal_message("out_of_scope")}
        elif entities.unknown_companies and not entities.tickers:
            names = ", ".join(entities.unknown_companies)
            update["blocked"] = {
                "kind": "no_data",
                "message": refusal_message("no_data", what=f"reports for {names}"),
            }
        elif entities.tickers and entities.years:
            missing = []
            for t in entities.tickers:
                info = deps.directory.get(t)
                have = set(info.data_years) if info else set()
                if not have & set(entities.years):
                    missing.append(
                        f"{info.name if info else t} {', '.join(fy_label(y) for y in entities.years)}"
                    )
            if len(missing) == len(entities.tickers):
                update["blocked"] = {
                    "kind": "no_data",
                    "message": refusal_message("no_data", what="the report for " + "; ".join(missing)),
                }
        return update

    # ---- 3. plan --------------------------------------------------------------------------------------------
    def plan(state: AgentState) -> dict[str, Any]:
        e = Entities.model_validate(state["entities"])
        qtype = state["question_type"]
        subs: list[SubQuestion] = []
        tickers: list[str | None] = list(e.tickers) or [None]
        years: list[int | None] = list(e.years) or [None]
        name = {t: c.name for t in e.tickers if (c := deps.directory.get(t))}
        if e.metrics and qtype != "explanation":
            for t in tickers:
                for y in years:
                    for m in e.metrics:
                        if t is None or y is None:
                            continue
                        q = f"{name.get(t, t)} {metric_name(m)} {fy_label(y)} {search_terms(m)}"
                        subs.append(SubQuestion(id=f"S{len(subs) + 1}", kind="metric", ticker=t, company=name.get(t),
                                                fiscal_year=y, metric=m, queries=[q]))  # fmt: skip
        if qtype == "explanation" or not subs:
            for t in tickers:
                for y in years[:3]:
                    queries = [state["question"]]
                    try:
                        out: PlanOut = _llm_structured(deps, "plan", PlanOut, question=state["question"],
                                                       company=name.get(t or ""), fiscal_year=y)  # fmt: skip
                        queries += [q for q in out.queries if q and q not in queries]
                    except BudgetExceededError:
                        raise
                    except LLMError as err:
                        log.warning("plan: LLM unavailable: %s", err)
                    subs.append(SubQuestion(id=f"S{len(subs) + 1}", kind="text", ticker=t, company=name.get(t or ""),
                                            fiscal_year=y, queries=queries[:3]))  # fmt: skip
        return {
            "sub_questions": [s.model_dump() for s in subs[:MAX_SUB_QUESTIONS]],
            "step_count": _steps(state),
        }

    # ---- 4. act ---------------------------------------------------------------------------------------------
    def act(state: AgentState) -> dict[str, Any]:
        e = Entities.model_validate(state["entities"])
        subs = [SubQuestion.model_validate(s) for s in state["sub_questions"]]
        facts = [Fact.model_validate(f) for f in state.get("facts", [])]
        calcs = [Calculation.model_validate(c) for c in state.get("calculations", [])]
        evidence = [Evidence.model_validate(x) for x in state.get("evidence", [])]
        calls: list[dict[str, Any]] = list(state.get("tool_calls", []))
        pending = [s for s in subs if s.status == "pending"]

        # 4a. structured lookup for all pending metric sub-questions in one allow-listed query
        metric_subs = [s for s in pending if s.kind == "metric" and s.ticker and s.fiscal_year]
        needed = {
            (s.ticker, m, y)
            for s in metric_subs
            for m, y in _required_inputs(s.metric or "", s.fiscal_year or 0)
        }
        have = {(f.ticker, f.metric, f.fiscal_year) for f in facts}
        todo = needed - have if settings.agent_use_sql else set()
        if todo:
            tickers = sorted({t for t, _, _ in todo if t})
            years = sorted({y for _, _, y in todo})
            metrics = sorted({m for _, m, _ in todo})
            args: dict[str, Any] = {"tickers": tickers, "years": years, "metrics": metrics, "scope": e.scope}
            start = time.perf_counter()
            with deps.trace.span("query_financials", as_type="tool", input=args) as span:
                try:
                    rows = deps.financials.query(tickers, years, metrics, e.scope)
                    error = None
                except Exception as err:  # tool failure is reported, the agent falls back to document search
                    rows, error = [], str(err)[:200]
                span.update(output={"rows": len(rows), "error": error})
            calls.append(ToolCall("query_financials", args, f"{len(rows)} rows", (time.perf_counter() - start) * 1000,
                                  error).as_dict())  # fmt: skip
            for r in rows:
                if (r["ticker"], r["metric"], r["fiscal_year"]) in needed and (
                    r["ticker"], r["metric"], r["fiscal_year"]) not in have:  # fmt: skip
                    facts.append(Fact(id=f"F{len(facts) + 1}", **{k: r[k] for k in (
                        "ticker", "company", "fiscal_year", "scope", "metric", "value", "unit", "document_id",
                        "doc_year", "source_page", "raw_value", "doc_title", "source_url", "confidence")}))  # fmt: skip
                    have.add((r["ticker"], r["metric"], r["fiscal_year"]))

        # 4b. calculator for derived metrics whose inputs were found
        by_key = {(f.ticker, f.metric, f.fiscal_year): f for f in facts}
        done_calcs = {(c.ticker, c.metric, c.fiscal_year) for c in calcs}
        for s in metric_subs:
            if not (s.metric and s.ticker and s.fiscal_year):
                continue
            inputs = _required_inputs(s.metric, s.fiscal_year)
            found = all((s.ticker, m, y) in by_key for m, y in inputs)
            if (
                s.metric in DERIVED_METRICS
                and found
                and (s.ticker, s.metric, s.fiscal_year) not in done_calcs
            ):
                d = DERIVED_METRICS[s.metric]
                variables, refs = {}, {}
                for m, y in inputs:
                    var = m if y == s.fiscal_year else f"prev_{m}"
                    variables[var] = by_key[(s.ticker, m, y)].value
                    refs[var] = by_key[(s.ticker, m, y)].id
                start = time.perf_counter()
                try:
                    with deps.trace.span("calculator", as_type="tool",
                                         input={"expression": d.formula, "variables": variables}) as span:  # fmt: skip
                        result = evaluate(d.formula, variables)
                        span.update(output=result)
                    calcs.append(Calculation(id=f"C{len(calcs) + 1}", ticker=s.ticker, company=s.company or s.ticker,
                                             fiscal_year=s.fiscal_year, metric=s.metric, expression=d.formula,
                                             inputs=refs, values=variables, result=result, unit=d.unit))  # fmt: skip
                    summary, error = f"{metric_name(s.metric)} = {result:.4g}", None
                except CalculatorError as err:
                    summary, error = "error", str(err)
                calls.append(ToolCall("calculator", {"expression": d.formula, "variables": variables}, summary,
                                      (time.perf_counter() - start) * 1000, error).as_dict())  # fmt: skip
            s.status = "done" if found else "insufficient"

        # 4c. document search: text sub-questions, plus a few supporting passages for metric ones
        seen_chunks = {x.chunk_id for x in evidence}
        for s in pending:
            k = 5 if s.kind == "text" else (2 if s.status == "done" else 4)
            queries = s.queries[-1:] if s.kind == "metric" else s.queries[-2:]
            for query in queries:
                filters = Filters(
                    tickers=(s.ticker,) if s.ticker else (), fiscal_years=(s.fiscal_year,) if s.fiscal_year else (),
                    corpora=deps.corpora,
                )  # fmt: skip
                with deps.trace.span("search_documents", as_type="retriever",
                                     input={"query": query, "tickers": filters.tickers, "years": filters.fiscal_years, "k": k}) as span:  # fmt: skip
                    results, call = timed_search(deps.retriever, query, filters, k)
                    span.update(
                        output=[
                            f"{h.ticker} FY{h.fiscal_year % 100} p.{h.page} ({h.score:.3f})" for h in results
                        ]
                    )
                calls.append(call.as_dict())
                for hit in results:
                    if hit.chunk_id in seen_chunks:
                        continue
                    seen_chunks.add(hit.chunk_id)
                    clean, flagged = sanitize_document_text(hit.content)
                    evidence.append(Evidence(
                        id=f"E{len(evidence) + 1}", chunk_id=hit.chunk_id, document_id=hit.document_id, ticker=hit.ticker,
                        company=hit.company, fiscal_year=hit.fiscal_year, doc_type=hit.doc_type, page=hit.page,
                        section=hit.section, is_table=hit.is_table, content=clean, doc_title=hit.doc_title,
                        source_url=hit.source_url, score=hit.score, sub_question_id=s.id, injection_flagged=flagged,
                    ))  # fmt: skip
            if s.kind == "text":
                s.status = "done"
        return {
            "sub_questions": [s.model_dump() for s in subs],
            "facts": [f.model_dump() for f in facts],
            "calculations": [c.model_dump() for c in calcs],
            "evidence": [x.model_dump() for x in evidence],
            "tool_calls": calls,
            "step_count": _steps(state),
        }

    # ---- 5. grade_evidence ----------------------------------------------------------------------------------
    def grade_evidence(state: AgentState) -> dict[str, Any]:
        subs = [SubQuestion.model_validate(s) for s in state["sub_questions"]]
        evidence = [Evidence.model_validate(x) for x in state["evidence"]]
        insufficient = {s.id for s in subs if s.status == "insufficient"}
        text_subs = [s for s in subs if s.kind == "text"]
        reason = ""
        if text_subs:
            payload = [
                {"id": s.id, "company": s.company, "fiscal_year": s.fiscal_year, "query": s.queries[0],
                 "evidence": [x.model_dump() for x in evidence if x.sub_question_id == s.id][:5]}
                for s in text_subs
            ]  # fmt: skip
            try:
                out: GradeOut = _llm_structured(deps, "grade_evidence", GradeOut, question=state["question"],
                                                sub_questions=payload)  # fmt: skip
                valid = {s.id for s in text_subs}
                insufficient |= {i for i in out.insufficient_ids if i in valid}
                reason = out.reason
            except BudgetExceededError:
                raise
            except LLMError as err:
                log.warning("grade: LLM unavailable, assuming sufficient: %s", err)
        for s in subs:
            if s.id in insufficient:
                s.status = "insufficient"
            elif s.kind == "text":
                s.status = "done"
        return {
            "sub_questions": [s.model_dump() for s in subs],
            "grade": {"insufficient": sorted(insufficient), "reason": reason},
            "step_count": _steps(state),
        }

    # ---- 6. rewrite_query -----------------------------------------------------------------------------------
    def rewrite_query(state: AgentState) -> dict[str, Any]:
        subs = [SubQuestion.model_validate(s) for s in state["sub_questions"]]
        for s in subs:
            if s.status != "insufficient":
                continue
            new: list[str] = []
            try:
                out: RewriteOut = _llm_structured(deps, "rewrite_query", RewriteOut, question=state["question"],
                                                  company=s.company, fiscal_year=s.fiscal_year, tried=s.queries)  # fmt: skip
                new = [q for q in out.queries if q and q not in s.queries]
            except BudgetExceededError:
                raise
            except LLMError as err:
                log.warning("rewrite: LLM unavailable: %s", err)
            if not new and s.metric:
                new = [f"{s.company or ''} {search_terms(s.metric)} {fy_label(s.fiscal_year or 0)}".strip()]
            if new:
                s.queries = [*s.queries, *new][:6]
                s.status = "pending"
        return {
            "sub_questions": [s.model_dump() for s in subs],
            "rewrites": int(state.get("rewrites", 0)) + 1,
            "step_count": _steps(state),
        }

    # ---- 7. answer ------------------------------------------------------------------------------------------
    def answer(state: AgentState) -> dict[str, Any]:
        facts = [Fact.model_validate(f) for f in state["facts"]]
        calcs = [Calculation.model_validate(c) for c in state["calculations"]]
        evidence = _select_evidence([Evidence.model_validate(x) for x in state["evidence"]])
        subs = [SubQuestion.model_validate(s) for s in state["sub_questions"]]
        e = Entities.model_validate(state["entities"])
        notes = []
        if e.years_defaulted:
            notes.append(
                f"No year was given; using the latest available ({', '.join(fy_label(y) for y in e.years)})."
            )
        missing = [s for s in subs if s.status == "insufficient"]
        if missing:
            notes.append("Not found in the financials database: " + "; ".join(
                f"{s.company} {fy_label(s.fiscal_year or 0)} {metric_name(s.metric or '')}" if s.metric
                else f"{s.company or 'any company'}: {s.queries[0]}" for s in missing))  # fmt: skip
        draft: AnswerDraft = _llm_structured(
            deps, "answer", AnswerDraft, question=state["question"], question_type=state["question_type"],
            notes=" ".join(notes), facts=[_fact_view(f) for f in facts], calculations=[_calc_view(c) for c in calcs],
            evidence=[x.model_dump() for x in evidence], sub_questions=[s.model_dump() for s in subs],
        )  # fmt: skip
        return {"draft": draft.model_dump(), "step_count": _steps(state)}

    # ---- 8. verify ------------------------------------------------------------------------------------------
    def verify(state: AgentState) -> dict[str, Any]:
        draft = AnswerDraft.model_validate(state["draft"])
        facts = [Fact.model_validate(f) for f in state["facts"]]
        evidence = [Evidence.model_validate(x) for x in state["evidence"]]
        keys = {(f.document_id, f.source_page) for f in facts} | {(x.document_id, x.page) for x in evidence}
        verifier = Verifier(facts, [Calculation.model_validate(c) for c in state["calculations"]], evidence,
                            deps.pages.get_many(keys))  # fmt: skip
        report = verifier.verify(draft)
        return {"verification": report.model_dump(), "step_count": _steps(state)}

    # ---- 9. repair (once) -----------------------------------------------------------------------------------
    def repair(state: AgentState) -> dict[str, Any]:
        report = VerificationReport.model_validate(state["verification"])
        facts = [Fact.model_validate(f) for f in state["facts"]]
        calcs = [Calculation.model_validate(c) for c in state["calculations"]]
        evidence = _select_evidence([Evidence.model_validate(x) for x in state["evidence"]])
        draft: AnswerDraft = _llm_structured(
            deps, "repair", AnswerDraft, question=state["question"], issues=report.issues,
            draft=json.dumps(state["draft"], ensure_ascii=False), checks=[c.model_dump() for c in report.checks],
            facts=[_fact_view(f) for f in facts], calculations=[_calc_view(c) for c in calcs],
            evidence=[x.model_dump() for x in evidence], previous=state["draft"],
        )  # fmt: skip
        return {
            "draft": draft.model_dump(),
            "repairs": int(state.get("repairs", 0)) + 1,
            "step_count": _steps(state),
        }

    # ---- 10. finalize ---------------------------------------------------------------------------------------
    def finalize(state: AgentState) -> dict[str, Any]:
        from backend.agent.respond import build_response

        response = build_response(state, deps)
        e = Entities.model_validate(state.get("entities") or {})
        turn = Turn(
            question=state["question"], tickers=e.tickers, years=e.years, metrics=e.metrics,
            question_type=state.get("question_type", "lookup"), answer_summary=response["answer"][:300],
        )  # fmt: skip
        return {"response": response, "history": [turn.model_dump()], "step_count": _steps(state)}

    # ---- error handling wrapper: budget/LLM failures end the run gracefully ---------------------------------
    def guarded(fn: Callable[[AgentState], dict[str, Any]]) -> Callable[[AgentState], dict[str, Any]]:
        def wrapper(state: AgentState) -> dict[str, Any]:
            try:
                return fn(state)
            except BudgetExceededError as err:
                return {"error": f"budget: {err}", "step_count": _steps(state)}
            except LLMError as err:
                return {"error": f"llm: {err}", "step_count": _steps(state)}

        wrapper.__name__ = fn.__name__
        return wrapper

    # ---- tracing wrapper: one span per node, with a compact view of what the node decided ------------------
    def traced(
        name: str, fn: Callable[[AgentState], dict[str, Any]]
    ) -> Callable[[AgentState], dict[str, Any]]:
        as_type: SpanType = "guardrail" if name in ("input_guard", "verify") else "chain"

        def wrapper(state: AgentState) -> dict[str, Any]:
            node_input = (
                {"question": state.get("question")} if name in ("input_guard", "understand") else None
            )
            with deps.trace.span(name, as_type=as_type, input=node_input) as span:
                update = fn(state)
                span.update(output=_trace_view(update))
                return update

        wrapper.__name__ = fn.__name__
        return wrapper

    # ---- routing --------------------------------------------------------------------------------------------
    def after_guard(state: AgentState) -> str:
        return "finalize" if state.get("blocked") or state.get("error") else "understand"

    def after_understand(state: AgentState) -> str:
        return "finalize" if state.get("blocked") or state.get("error") else "plan"

    def after_grade(state: AgentState) -> str:
        if state.get("error") or over_budget(state):
            return "answer" if not state.get("error") else "finalize"
        insufficient = state.get("grade", {}).get("insufficient", [])
        if insufficient and int(state.get("rewrites", 0)) < settings.agent_max_rewrites:
            return "rewrite_query"
        return "answer"

    def after_answer(state: AgentState) -> str:
        return "finalize" if state.get("error") or not settings.agent_verify else "verify"

    def after_verify(state: AgentState) -> str:
        report = state.get("verification") or {}
        needs_repair = report.get("status") in ("partial", "unverified") and int(state.get("repairs", 0)) < 1
        if needs_repair and not over_budget(state) and not state.get("error"):
            return "repair"
        return "finalize"

    def after_simple(state: AgentState) -> str:
        return "finalize" if state.get("error") else "next"

    g: Any = StateGraph(AgentState)  # node callables are typed loosely by LangGraph's overloads
    for name, fn in [
        ("input_guard", input_guard), ("understand", understand), ("plan", plan), ("act", act),
        ("grade_evidence", grade_evidence), ("rewrite_query", rewrite_query), ("answer", answer),
        ("verify", verify), ("repair", repair),
    ]:  # fmt: skip
        g.add_node(name, guarded(traced(name, fn)))
    g.add_node("finalize", traced("finalize", finalize))
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", after_guard, ["understand", "finalize"])
    g.add_conditional_edges("understand", after_understand, ["plan", "finalize"])
    g.add_conditional_edges("plan", after_simple, {"next": "act", "finalize": "finalize"})
    g.add_conditional_edges("act", after_simple, {"next": "grade_evidence", "finalize": "finalize"})
    g.add_conditional_edges("grade_evidence", after_grade, ["rewrite_query", "answer", "finalize"])
    g.add_conditional_edges("rewrite_query", after_simple, {"next": "act", "finalize": "finalize"})
    g.add_conditional_edges("answer", after_answer, ["verify", "finalize"])
    g.add_conditional_edges("verify", after_verify, ["repair", "finalize"])
    g.add_conditional_edges("repair", after_simple, {"next": "verify", "finalize": "finalize"})
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
