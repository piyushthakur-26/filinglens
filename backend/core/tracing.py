"""Tracing: one trace per question in Langfuse (every graph node, tool call and LLM generation), or nothing.

Langfuse is optional. With `LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY` set, `get_tracer()` returns a
`LangfuseTracer`; otherwise a `NoopTracer` whose spans cost nothing. Agent code only sees the small interfaces
below, so the backend can change without touching the agent, and tests capture spans in memory
(`LangfuseTracer(..., span_exporter=InMemorySpanExporter())`).

Trace shape (session = conversation thread, so a multi-turn chat groups in Langfuse):
    ask (agent)
    ├── input_guard (guardrail) · understand (chain) · plan (chain)
    ├── act (chain) ── query_financials (tool) · calculator (tool) · search_documents (retriever)
    ├── answer (chain) ── llm:answer (generation: model, tokens, cost)
    └── verify (guardrail) · finalize (chain)

Why a request-scoped trace instead of one `with` around the run: the agent's event stream is a generator that the
API advances from worker threads, and OpenTelemetry's "current span" lives in context variables that do not
survive across those `next()` calls. So the root span is created and ended explicitly, node spans are attached to
it explicitly, and only spans *inside* a node (tools, LLM calls: always synchronous) rely on the current context.
"""

from __future__ import annotations

import contextvars
import logging
from collections.abc import Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from functools import lru_cache
from typing import Any, Literal, Protocol

log = logging.getLogger(__name__)

SpanType = Literal["span", "agent", "chain", "tool", "retriever", "generation", "guardrail"]


class Span(Protocol):
    def update(self, **fields: Any) -> Any:
        """Attach output / metadata / usage_details / cost_details / model / level / status_message."""


class RequestTrace(Protocol):
    """The trace of one question."""

    trace_id: str | None

    def span(
        self, name: str, *, as_type: SpanType = "span", input: Any = None, metadata: Any = None
    ) -> AbstractContextManager[Span]: ...

    def end(self, *, output: Any = None, metadata: Any = None, level: str | None = None) -> None: ...


class Tracer(Protocol):
    enabled: bool

    def request(
        self, name: str, *, session_id: str | None = None, input: Any = None, tags: list[str] | None = None
    ) -> RequestTrace: ...

    def flush(self) -> None: ...

    def shutdown(self) -> None: ...


# ---- disabled -------------------------------------------------------------------------------------------------


class _NoopSpan:
    def update(self, **fields: Any) -> None:
        return None


_NOOP_SPAN = _NoopSpan()


class NoopRequestTrace:
    trace_id: str | None = None

    def span(
        self, name: str, *, as_type: SpanType = "span", input: Any = None, metadata: Any = None
    ) -> AbstractContextManager[Span]:
        return nullcontext(_NOOP_SPAN)

    def end(self, *, output: Any = None, metadata: Any = None, level: str | None = None) -> None:
        return None


NOOP_TRACE = NoopRequestTrace()


class NoopTracer:
    enabled = False

    def request(
        self, name: str, *, session_id: str | None = None, input: Any = None, tags: list[str] | None = None
    ) -> RequestTrace:
        return NOOP_TRACE

    def flush(self) -> None:
        return None

    def shutdown(self) -> None:
        return None


# ---- Langfuse -------------------------------------------------------------------------------------------------

# (request trace, innermost open span) for the code currently running inside a node.
_current: contextvars.ContextVar[tuple[object, Any] | None] = contextvars.ContextVar(
    "filinglens_span", default=None
)


class LangfuseRequestTrace:
    def __init__(
        self, client: Any, name: str, session_id: str | None, input: Any, tags: list[str] | None
    ) -> None:
        from langfuse import propagate_attributes

        self._attributes: dict[str, Any] = {"session_id": session_id, "tags": tags, "trace_name": name}
        with propagate_attributes(**self._attributes):
            self.root = client.start_observation(name=name, as_type="agent", input=input)
        self.trace_id: str | None = self.root.trace_id
        self._ended = False

    @contextmanager
    def span(
        self, name: str, *, as_type: SpanType = "span", input: Any = None, metadata: Any = None
    ) -> Iterator[Span]:
        from langfuse import propagate_attributes

        current = _current.get()
        parent = current[1] if current and current[0] is self else self.root
        with ExitStack() as stack:
            if parent is self.root:  # node-level span: re-apply session/tags in this (possibly new) context
                stack.enter_context(propagate_attributes(**self._attributes))
            span = stack.enter_context(
                parent.start_as_current_observation(
                    name=name, as_type=as_type, input=input, metadata=metadata
                )
            )
            token = _current.set((self, span))
            try:
                yield span
            except BaseException as err:
                span.update(level="ERROR", status_message=f"{type(err).__name__}: {err}"[:500])
                raise
            finally:
                _current.reset(token)

    def end(self, *, output: Any = None, metadata: Any = None, level: str | None = None) -> None:
        if self._ended:
            return
        self._ended = True
        try:
            fields: dict[str, Any] = {"output": output, "metadata": metadata}
            if level:
                fields["level"] = level
            self.root.update(**{k: v for k, v in fields.items() if v is not None})
            self.root.end()
        except Exception:  # pragma: no cover - tracing must never break a request
            log.warning("langfuse trace end failed", exc_info=True)


class LangfuseTracer:
    enabled = True

    def __init__(
        self,
        public_key: str,
        secret_key: str,
        host: str,
        *,
        release: str | None = None,
        environment: str | None = None,
        span_exporter: Any = None,
        tracer_provider: Any = None,
    ) -> None:
        from langfuse import Langfuse

        self.client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=host,
            release=release,
            environment=environment,
            span_exporter=span_exporter,
            tracer_provider=tracer_provider,
        )

    def request(
        self, name: str, *, session_id: str | None = None, input: Any = None, tags: list[str] | None = None
    ) -> RequestTrace:
        try:
            return LangfuseRequestTrace(self.client, name, session_id, input, tags)
        except Exception:  # pragma: no cover
            log.warning("langfuse trace start failed; continuing untraced", exc_info=True)
            return NOOP_TRACE

    def flush(self) -> None:
        try:
            self.client.flush()
        except Exception:  # pragma: no cover
            log.warning("langfuse flush failed", exc_info=True)

    def shutdown(self) -> None:
        try:
            self.client.shutdown()
        except Exception:  # pragma: no cover
            log.warning("langfuse shutdown failed", exc_info=True)


@lru_cache
def _cached_tracer(public_key: str, secret_key: str, host: str, release: str) -> Tracer:
    try:
        return LangfuseTracer(public_key, secret_key, host, release=release)
    except Exception:
        log.warning("Langfuse unavailable; tracing disabled", exc_info=True)
        return NoopTracer()


def get_tracer(settings: Any) -> Tracer:
    """Langfuse when both keys are configured, otherwise a no-op tracer."""
    secret = settings.langfuse_secret_key.get_secret_value() if settings.langfuse_secret_key else ""
    if not settings.langfuse_public_key or not secret:
        return NoopTracer()
    return _cached_tracer(
        settings.langfuse_public_key, secret, settings.langfuse_host, settings.pipeline_version
    )
