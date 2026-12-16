"""Reliability wrappers: retries with backoff, provider fallback, and per-request token metering."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from backend.core.tracing import RequestTrace
from backend.llm.base import (
    BudgetExceededError,
    LLMError,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    RenderedPrompt,
    TransientLLMError,
)

log = logging.getLogger(__name__)

# Rough list prices (USD per 1M tokens: input, output) used to *estimate* cost per query in evals and the UI.
# The free tiers cost $0; these numbers show what the same traffic would cost on a paid tier.
PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "gemini": (0.30, 2.50),
    "groq": (0.15, 0.60),
    "fake": (0.0, 0.0),
}


def estimate_cost_usd(usage: LLMUsage) -> float:
    price_in, price_out = PRICE_PER_MTOK.get(usage.provider, (0.0, 0.0))
    return (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000


class FallbackLLM:
    """Try each provider in order.

    A transient error (overload, timeout, rate limit) moves straight on to the next provider: a fast fallback beats
    waiting on a busy model. Only the last provider is retried with exponential backoff.
    """

    name = "fallback"

    def __init__(self, providers: list[LLMProvider], retries: int = 2, base_delay_s: float = 1.0) -> None:
        if not providers:
            raise ValueError("FallbackLLM needs at least one provider")
        self.providers = providers
        self.retries = retries
        self.base_delay_s = base_delay_s

    @property
    def model(self) -> str:
        return self.providers[0].model

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        errors: list[str] = []
        for i, provider in enumerate(self.providers):
            attempts = self.retries + 1 if i == len(self.providers) - 1 else 1
            for attempt in range(attempts):
                try:
                    return provider.complete(prompt, json_schema=json_schema)
                except TransientLLMError as err:
                    errors.append(f"{provider.name}#{attempt}: {err}")
                    if attempt < attempts - 1:
                        time.sleep(self.base_delay_s * (2**attempt))
                except LLMError as err:
                    errors.append(f"{provider.name}: {err}")
                    break  # permanent error: go straight to the next provider
            log.warning(
                "llm provider failed, falling back",
                extra={"provider": provider.name, "error": errors[-1][:200] if errors else ""},
            )
        raise LLMError("all LLM providers failed: " + " | ".join(errors))


@dataclass
class UsageMeter:
    """Collects usage for one request and enforces its token budget. Thread-safe."""

    token_budget: int
    calls: list[LLMUsage] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, usage: LLMUsage) -> None:
        with self._lock:
            self.calls.append(usage)

    @property
    def total_tokens(self) -> int:
        return sum(u.total_tokens for u in self.calls)

    @property
    def cost_usd(self) -> float:
        return round(sum(estimate_cost_usd(u) for u in self.calls), 6)

    def check(self) -> None:
        if self.total_tokens >= self.token_budget:
            raise BudgetExceededError(f"token budget {self.token_budget} exhausted ({self.total_tokens})")

    def summary(self) -> dict[str, Any]:
        models = sorted({f"{u.provider}:{u.model}" for u in self.calls})
        return {
            "llm_calls": len(self.calls),
            "input_tokens": sum(u.input_tokens for u in self.calls),
            "output_tokens": sum(u.output_tokens for u in self.calls),
            "cost_usd": self.cost_usd,
            "models": models,
        }


class MeteredLLM:
    """Wraps a provider: checks the budget before each call and records usage after it."""

    def __init__(self, inner: LLMProvider, meter: UsageMeter) -> None:
        self.inner = inner
        self.meter = meter
        self.name = inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        self.meter.check()
        response = self.inner.complete(prompt, json_schema=json_schema)
        self.meter.record(response.usage)
        return response


class TracedLLM:
    """Wraps a provider: records each call as a Langfuse generation (prompt, output, model, tokens, cost)."""

    def __init__(self, inner: LLMProvider, trace: RequestTrace) -> None:
        self.inner = inner
        self.trace = trace
        self.name = inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        with self.trace.span(
            f"llm:{prompt.prompt_id}",
            as_type="generation",
            input={"system": prompt.system[:4000], "user": prompt.user[:12000]},
            metadata={"prompt_id": prompt.prompt_id, "prompt_version": prompt.version},
        ) as span:
            response = self.inner.complete(prompt, json_schema=json_schema)
            usage = response.usage
            span.update(
                output=response.text[:12000],
                model=f"{usage.provider}:{usage.model}",
                usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                cost_details={"total": estimate_cost_usd(usage)},
            )
            return response
