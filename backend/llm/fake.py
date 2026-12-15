"""FakeLLM: a deterministic, offline stand-in for a real model.

It implements each prompt's *contract* with simple heuristics (registered per prompt id in
`backend/llm/fake_handlers.py`), so CI, the smoke eval and local demos exercise the whole agent graph without
network access or API keys. Unit tests can also script exact replies with `scripted=`.

It is intentionally not clever: smoke-eval numbers measure the pipeline (retrieval, SQL tool, calculator, verifier),
not language-model quality. Real-model results come from `make eval-full`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from backend.llm.base import LLMError, LLMResponse, LLMUsage, RenderedPrompt

Handler = Callable[[dict[str, Any]], Any]
_HANDLERS: dict[str, Handler] = {}


def register(prompt_id: str) -> Callable[[Handler], Handler]:
    """Decorator: register the heuristic implementation of a prompt."""

    def deco(fn: Handler) -> Handler:
        _HANDLERS[prompt_id] = fn
        return fn

    return deco


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class FakeLLM:
    name = "fake"
    model = "fake-heuristic-v1"

    def __init__(self, scripted: dict[str, list[Any]] | None = None) -> None:
        # Scripted replies are consumed in order per prompt id; after that, handlers take over.
        self.scripted = {k: list(v) for k, v in (scripted or {}).items()}
        self.calls: list[RenderedPrompt] = []

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        from backend.llm import fake_handlers  # noqa: F401  (registers handlers on import)

        self.calls.append(prompt)
        queue = self.scripted.get(prompt.prompt_id)
        if queue:
            result = queue.pop(0)
        elif prompt.prompt_id in _HANDLERS:
            result = _HANDLERS[prompt.prompt_id](prompt.variables)
        else:
            raise LLMError(f"FakeLLM has no handler for prompt {prompt.prompt_id!r}")
        if isinstance(result, Exception):
            raise result
        text = result if isinstance(result, str) else json.dumps(result)
        usage = LLMUsage(
            prompt_id=prompt.prompt_id,
            provider=self.name,
            model=self.model,
            input_tokens=_approx_tokens(prompt.system + prompt.user),
            output_tokens=_approx_tokens(text),
        )
        return LLMResponse(text=text, usage=usage)
