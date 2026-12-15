"""The provider-neutral LLM interface.

Every LLM call in FilingLens goes through `LLMProvider`. Concrete providers (Gemini, Groq, Fake) only translate a
`RenderedPrompt` into an API call and report token usage. Switching models is therefore a config change, and tests
never touch the network.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """A provider failed permanently (bad request, invalid output after repair, ...)."""


class TransientLLMError(LLMError):
    """A retryable failure: rate limit, timeout, 5xx. The fallback chain moves on after retries."""


class BudgetExceededError(LLMError):
    """The per-request token budget is exhausted."""


@dataclass(frozen=True)
class RenderedPrompt:
    """A prompt template filled with variables.

    `variables` is kept alongside the rendered text so the FakeLLM can implement the prompt's contract
    deterministically without parsing prose.
    """

    prompt_id: str
    version: int
    system: str
    user: str
    variables: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMUsage:
    prompt_id: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class LLMResponse:
    text: str
    usage: LLMUsage


@runtime_checkable
class LLMProvider(Protocol):
    """Minimal interface every provider implements."""

    name: str

    @property
    def model(self) -> str: ...

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        """Return the model's text. If `json_schema` is given, ask the model for JSON matching it."""
        ...


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def parse_json_object(text: str) -> Any:
    """Parse JSON from a model reply, tolerating ```json fences and leading/trailing prose."""
    cleaned = _FENCE.sub("", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def complete_structured(
    llm: LLMProvider, prompt: RenderedPrompt, schema: type[T], *, repair_attempts: int = 1
) -> tuple[T, list[LLMUsage]]:
    """Call `llm` and validate the reply against a Pydantic `schema`.

    On invalid JSON / schema errors the validation error is sent back once ("repair") before giving up.
    Returns the parsed object and the usage of every call made.
    """
    json_schema = schema.model_json_schema()
    usages: list[LLMUsage] = []
    current = prompt
    last_error: Exception | None = None
    for _ in range(repair_attempts + 1):
        response = llm.complete(current, json_schema=json_schema)
        usages.append(response.usage)
        try:
            return schema.model_validate(parse_json_object(response.text)), usages
        except (ValidationError, json.JSONDecodeError, ValueError) as err:
            last_error = err
            current = RenderedPrompt(
                prompt_id=prompt.prompt_id,
                version=prompt.version,
                system=prompt.system,
                user=(
                    f"{prompt.user}\n\nYour previous reply was invalid: {str(err)[:500]}\n"
                    "Reply again with ONLY a JSON object that matches the schema."
                ),
                variables=prompt.variables,
            )
    raise LLMError(f"{prompt.prompt_id}: invalid structured output after repair: {last_error}")
