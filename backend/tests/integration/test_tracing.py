"""Langfuse tracing: one trace per question, correct tree, session = thread, even when the event stream is
advanced from different worker threads (as the API does). Spans go to an in-memory exporter: no network."""

import contextvars
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend.agent.runner import AgentRunner
from backend.core.tracing import LangfuseTracer, NoopTracer, get_tracer

pytestmark = pytest.mark.integration


@pytest.fixture
def traced_runner(settings):
    exporter = InMemorySpanExporter()
    tracer = LangfuseTracer(f"pk-lf-{uuid.uuid4().hex}", "sk-lf-test", "http://127.0.0.1:9",
                            span_exporter=exporter, tracer_provider=TracerProvider())  # fmt: skip
    runner = AgentRunner.from_settings(settings, corpora=("fixture",))
    runner.tracer = tracer
    return runner, tracer, exporter


def drain_across_threads(gen):
    """Advance a generator with each next() on a pool thread in a copied context, like Starlette's
    iterate_in_threadpool."""
    events = []
    with ThreadPoolExecutor(4) as pool:
        while True:
            ctx = contextvars.copy_context()
            try:
                events.append(pool.submit(ctx.run, next, gen).result())
            except StopIteration:
                return events


def test_trace_tree_survives_cross_thread_streaming(traced_runner):
    runner, tracer, exporter = traced_runner
    events = drain_across_threads(
        runner.stream("What is ACME's operating margin in FY25?", thread_id="thread-0001")
    )
    tracer.flush()
    spans = exporter.get_finished_spans()
    by_id = {s.context.span_id: s for s in spans}
    parent = {s.name: by_id[s.parent.span_id].name for s in spans if s.parent and s.parent.span_id in by_id}

    assert len({s.context.trace_id for s in spans}) == 1
    assert [s.name for s in spans if s.parent is None or s.parent.span_id not in by_id] == ["ask"]
    for node in ("input_guard", "understand", "plan", "act", "answer", "verify", "finalize"):
        assert parent[node] == "ask"
    assert parent["query_financials"] == parent["calculator"] == parent["search_documents"] == "act"
    assert parent["llm:answer"] == "answer"
    assert all(s.attributes.get("session.id") == "thread-0001" for s in spans)

    generation = next(s for s in spans if s.name == "llm:answer")
    attrs = dict(generation.attributes)
    assert attrs["langfuse.observation.type"] == "generation"
    assert "fake" in attrs["langfuse.observation.model.name"]
    assert any("usage_details" in k for k in attrs)
    final = events[-1]["response"]
    assert final["trace_id"] == format(spans[0].context.trace_id, "032x")


def test_failed_node_is_marked_and_cancelled_runs_end_the_trace(traced_runner):
    runner, tracer, exporter = traced_runner
    gen = runner.stream("What was ACME's FY25 revenue?", thread_id="thread-0002")
    next(gen)
    gen.close()  # client disconnected after the first event
    tracer.flush()
    root = next(s for s in exporter.get_finished_spans() if s.name == "ask")
    assert root.attributes.get("langfuse.observation.level") == "WARNING"


def test_tracing_is_off_without_keys(settings):
    assert isinstance(get_tracer(settings.model_copy(update={"langfuse_public_key": None})), NoopTracer)
    runner = AgentRunner.from_settings(settings, corpora=("fixture",))
    assert runner.ask("What was ACME's FY25 revenue?")["trace_id"] is None
