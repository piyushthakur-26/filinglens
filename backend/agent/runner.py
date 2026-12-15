"""Run the agent: build per-request dependencies, stream step events, return the final response.

runner = AgentRunner.from_settings(settings)
for event in runner.stream("What was ACME's FY25 revenue?", thread_id="t1"):
    ...  # {"type": "step", ...} events, then {"type": "final", "response": {...}}
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver

from backend.agent.graph import AgentDeps, build_graph
from backend.agent.state import Entities, Turn, new_turn
from backend.agent.tools import FinancialsTool
from backend.app.settings import Settings
from backend.core.fiscal import fy_label
from backend.core.metrics import metric_name
from backend.core.tracing import Tracer, get_tracer
from backend.db.repo import CompanyDirectory, PageStore
from backend.llm.base import LLMProvider
from backend.llm.chain import MeteredLLM, TracedLLM, UsageMeter
from backend.llm.factory import build_llm
from backend.llm.fake import FakeLLM
from backend.retrieval.models import get_embedder, get_reranker
from backend.retrieval.search import Retriever

STEP_LABELS = {
    "input_guard": "Checking the question",
    "understand": "Understanding",
    "plan": "Planning",
    "act": "Searching & querying",
    "grade_evidence": "Checking evidence",
    "rewrite_query": "Refining the search",
    "answer": "Drafting the answer",
    "verify": "Verifying numbers",
    "repair": "Repairing the answer",
    "finalize": "Done",
}


def step_events(node: str, update: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Translate one node's state update into UI timeline events."""
    update = update or {}
    label = STEP_LABELS.get(node, node)
    detail = ""
    if node == "understand" and update.get("entities"):
        e = update["entities"]
        parts = [", ".join(e.get("companies", [])), ", ".join(fy_label(y) for y in e.get("years", []))]
        parts.append(", ".join(metric_name(m) for m in e.get("metrics", [])))
        detail = " · ".join(p for p in parts if p) or update.get("question_type", "")
    elif node == "plan":
        n = len(update.get("sub_questions", []))
        detail = f"{n} sub-question{'s' if n != 1 else ''}"
    elif node == "act":
        calls = update.get("tool_calls", [])
        n_search = sum(1 for c in calls if c["name"] == "search_documents")
        n_sources = len(update.get("evidence", []))
        n_facts = len(update.get("facts", []))
        n_calc = len(update.get("calculations", []))
        events = [{"type": "step", "node": "search", "label": "Searching documents",
                   "detail": f"{n_search} searches · {n_sources} sources"}]  # fmt: skip
        if any(c["name"] == "query_financials" for c in calls):
            events.append(
                {"type": "step", "node": "sql", "label": "Querying financials", "detail": f"{n_facts} facts"}
            )
        if n_calc:
            events.append(
                {
                    "type": "step",
                    "node": "calculate",
                    "label": "Calculating",
                    "detail": f"{n_calc} calculations",
                }
            )
        return events
    elif node == "grade_evidence":
        missing = update.get("grade", {}).get("insufficient", [])
        detail = (
            "sufficient" if not missing else f"{len(missing)} gap{'s' if len(missing) != 1 else ''}, refining"
        )
    elif node == "verify" and update.get("verification"):
        v = update["verification"]
        detail = f"{v.get('numbers_verified', 0)}/{v.get('numbers_checked', 0)} numbers verified · {v.get('status')}"
    elif node == "finalize":
        return []
    return [{"type": "step", "node": node, "label": label, "detail": detail}]


class AgentRunner:
    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        directory: CompanyDirectory,
        pages: PageStore,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        corpora: tuple[str, ...] | None = None,
    ) -> None:
        self.settings = settings
        self.retriever = retriever
        self.directory = directory
        self.pages = pages
        self.checkpointer = checkpointer
        self.corpora = corpora if corpora is not None else settings.corpus_list
        self.financials = FinancialsTool(settings.effective_reader_url, settings.sql_statement_timeout_ms)
        self.tracer: Tracer = get_tracer(settings)

    @classmethod
    def from_settings(
        cls, settings: Settings, checkpointer: BaseCheckpointSaver[Any] | None = None,
        corpora: tuple[str, ...] | None = None,
    ) -> AgentRunner:  # fmt: skip
        corpora = corpora if corpora is not None else settings.corpus_list
        retriever = Retriever(settings, get_embedder(settings), get_reranker(settings))
        return cls(settings, retriever, CompanyDirectory(settings.database_url, corpora), PageStore(settings.database_url),
                   checkpointer, corpora)  # fmt: skip

    def stream(
        self,
        question: str,
        *,
        thread_id: str | None = None,
        filters: dict[str, Any] | None = None,
        llm: LLMProvider | None = None,
    ) -> Iterator[dict[str, Any]]:
        start = time.perf_counter()
        thread_id = thread_id or str(uuid.uuid4())
        meter = UsageMeter(self.settings.agent_token_budget)
        trace = self.tracer.request("ask", session_id=thread_id, input={"question": question, "filters": filters or {}},
                                    tags=[f"pipeline:{self.settings.pipeline_version}", f"llm:{self.settings.llm_provider}"])  # fmt: skip
        inner = llm or build_llm(self.settings)
        metered = MeteredLLM(TracedLLM(inner, trace) if self.tracer.enabled else inner, meter)
        deps = AgentDeps(self.settings, metered, self.retriever, self.financials, self.directory, self.pages,
                         self.corpora, trace=trace)  # fmt: skip
        graph = build_graph(deps, self.checkpointer)
        config: dict[str, Any] = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self.settings.agent_max_steps * 3,
        }
        response: dict[str, Any] | None = None
        try:
            for chunk in graph.stream(new_turn(question, filters), config, stream_mode="updates"):
                for node, update in chunk.items():
                    yield from step_events(node, update)
                    if node == "finalize" and update:
                        response = update.get("response")
        except GeneratorExit:  # the client went away mid-answer
            trace.end(metadata={"cancelled": True}, level="WARNING")
            raise
        except Exception as err:
            trace.end(metadata={"error": f"{type(err).__name__}: {err}"[:500]}, level="ERROR")
            raise
        if response is None:  # should not happen: finalize always runs
            response = {"answer": "Something went wrong.", "refusal": {"kind": "error"}}
        response["usage"] = meter.summary()
        response["latency_ms"] = round((time.perf_counter() - start) * 1000)
        response["model"] = ", ".join(meter.summary()["models"]) or metered.model
        response["thread_id"] = thread_id
        response["trace_id"] = trace.trace_id
        trace.end(
            output={"answer": response.get("answer"), "citations": [c.get("label") for c in response.get("citations", [])]},
            metadata={"verification": (response.get("verification") or {}).get("status"),
                      "refusal": (response.get("refusal") or {}).get("kind"), "usage": response["usage"],
                      "latency_ms": response["latency_ms"]},
        )  # fmt: skip
        yield {
            "type": "step",
            "node": "done",
            "label": "Done",
            "detail": f"{response['latency_ms'] / 1000:.1f}s",
        }
        yield {"type": "final", "response": response}

    def thread_history(self, thread_id: str) -> list[dict[str, Any]]:
        """Earlier turns stored for a conversation thread ([] for a new thread or without a checkpointer)."""
        if self.checkpointer is None:
            return []
        saved = self.checkpointer.get_tuple({"configurable": {"thread_id": thread_id}})
        if saved is None:
            return []
        history = saved.checkpoint.get("channel_values", {}).get("history", [])
        return list(history) if isinstance(history, list) else []

    def remember(self, thread_id: str, question: str, response: dict[str, Any]) -> None:
        """Record a turn answered without running the graph (a cache hit), so follow-ups keep their context."""
        if self.checkpointer is None:
            return
        e = Entities.model_validate(response.get("entities") or {})
        turn = Turn(
            question=question, tickers=e.tickers, years=e.years, metrics=e.metrics,
            question_type=response.get("question_type", "lookup"), answer_summary=str(response.get("answer", ""))[:300],
        )  # fmt: skip
        # No node runs here, so the LLM is never called.
        deps = AgentDeps(self.settings, FakeLLM(), self.retriever, self.financials, self.directory, self.pages,
                         self.corpora)  # fmt: skip
        graph = build_graph(deps, self.checkpointer)
        graph.update_state(
            {"configurable": {"thread_id": thread_id}}, {"history": [turn.model_dump()]}, as_node="finalize"
        )

    def ask(self, question: str, **kwargs: Any) -> dict[str, Any]:
        final: dict[str, Any] = {}
        for event in self.stream(question, **kwargs):
            if event["type"] == "final":
                final = event["response"]
        return final
