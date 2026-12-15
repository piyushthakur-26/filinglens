"""Naive RAG baseline for evals: retrieve top-k chunks for the raw question, one LLM call, done.

No question understanding, no filters, no SQL tool, no calculator, no evidence grading, no repair. The same
deterministic verifier runs afterwards (report-only) so the comparison with the agent is apples to apples.
"""

from __future__ import annotations

import time
from typing import Any, Literal

from backend.agent.respond import CitationIndex
from backend.agent.state import AnswerDraft, Evidence
from backend.agent.verify import Verifier
from backend.app.settings import Settings
from backend.db.repo import PageStore
from backend.guardrails.checks import DISCLAIMER, sanitize_document_text
from backend.llm.base import LLMError, LLMProvider, complete_structured
from backend.llm.chain import MeteredLLM, UsageMeter
from backend.llm.prompts import render
from backend.retrieval.search import Filters, Retriever


def run_baseline(
    question: str,
    *,
    settings: Settings,
    retriever: Retriever,
    pages: PageStore,
    llm: LLMProvider,
    corpora: tuple[str, ...],
    k: int = 6,
    rerank: bool = True,
    mode: Literal["hybrid", "vector", "keyword"] = "hybrid",
) -> dict[str, Any]:
    start = time.perf_counter()
    meter = UsageMeter(settings.agent_token_budget)
    metered = MeteredLLM(llm, meter)
    results = retriever.search(question, Filters(corpora=corpora), k=k, mode=mode, rerank=rerank)
    evidence = [
        Evidence(
            id=f"E{i}", chunk_id=r.chunk_id, document_id=r.document_id, ticker=r.ticker, company=r.company,
            fiscal_year=r.fiscal_year, doc_type=r.doc_type, page=r.page, section=r.section, is_table=r.is_table,
            content=sanitize_document_text(r.content)[0], doc_title=r.doc_title, source_url=r.source_url,
            score=r.score,
        )
        for i, r in enumerate(results, start=1)
    ]  # fmt: skip
    try:
        draft, _ = complete_structured(
            metered, render("baseline_answer", question=question, evidence=[e.model_dump() for e in evidence]),
            AnswerDraft,
        )  # fmt: skip
    except LLMError as err:
        draft = AnswerDraft(narrative=f"LLM error: {err}", claims=[], insufficient=True)
    page_texts = pages.get_many({(e.document_id, e.page) for e in evidence})
    report = Verifier([], [], evidence, page_texts).verify(draft)
    index = CitationIndex([], [], evidence, {e.document_id: e.doc_type for e in evidence})
    checks = {c.claim_index: c for c in report.checks}
    claims = []
    for i, claim in enumerate(draft.claims):
        nums: list[int] = []
        for sid in claim.sources:
            nums += [n for n in index.numbers_for(sid) if n not in nums]
        check = checks.get(i)
        claims.append(
            {**claim.model_dump(), "citations": nums, "status": check.status if check else "unverified"}
        )
    return {
        "answer": index.render_markers(draft.narrative),
        "claims": claims,
        "citations": [c.model_dump() for c in index.citations],
        "verification": report.model_dump(exclude={"checks"}),
        "refusal": None,
        "insufficient": draft.insufficient,
        "retrieved": [{"ticker": e.ticker, "fiscal_year": e.fiscal_year, "page": e.page} for e in evidence],
        "disclaimer": DISCLAIMER,
        "usage": meter.summary(),
        "latency_ms": round((time.perf_counter() - start) * 1000),
    }
