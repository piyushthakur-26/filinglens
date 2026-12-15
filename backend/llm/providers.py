"""Concrete LLM providers: Google Gemini (primary) and Groq (fallback, OpenAI-compatible API)."""

from __future__ import annotations

import time
from typing import Any

from backend.llm.base import LLMError, LLMResponse, LLMUsage, RenderedPrompt, TransientLLMError

_TRANSIENT_STATUS = {408, 429, 500, 502, 503, 504}


class GeminiProvider:
    """Gemini via the official `google-genai` SDK. Structured output uses `response_json_schema`."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_s: float = 45.0) -> None:
        from google import genai
        from google.genai import types

        self._types = types
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000))
        )
        self.model = model

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        from google.genai import errors

        types = self._types
        config = types.GenerateContentConfig(
            system_instruction=prompt.system,
            temperature=0.0,
            response_mime_type="application/json" if json_schema else None,
            response_json_schema=json_schema,
        )
        start = time.perf_counter()
        try:
            resp = self._client.models.generate_content(model=self.model, contents=prompt.user, config=config)
        except errors.APIError as err:
            if err.code in _TRANSIENT_STATUS:
                raise TransientLLMError(f"gemini {err.code}: {err.message}") from err
            raise LLMError(f"gemini {err.code}: {err.message}") from err
        except (TimeoutError, OSError) as err:
            raise TransientLLMError(f"gemini network error: {err}") from err
        meta = resp.usage_metadata
        usage = LLMUsage(
            prompt_id=prompt.prompt_id,
            provider=self.name,
            model=self.model,
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=((meta.candidates_token_count or 0) + (meta.thoughts_token_count or 0))
            if meta
            else 0,
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        if not resp.text:
            raise TransientLLMError("gemini returned an empty response")
        return LLMResponse(text=resp.text, usage=usage)


class GroqProvider:
    """Groq through its OpenAI-compatible endpoint. JSON mode + schema-in-prompt for structured output."""

    name = "groq"
    BASE_URL = "https://api.groq.com/openai/v1"

    def __init__(self, api_key: str, model: str, timeout_s: float = 45.0) -> None:
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, base_url=self.BASE_URL, timeout=timeout_s, max_retries=0)
        self.model = model

    def complete(self, prompt: RenderedPrompt, *, json_schema: dict[str, Any] | None = None) -> LLMResponse:
        import json

        import openai

        system = prompt.system
        kwargs: dict[str, Any] = {}
        if json_schema:
            system += "\n\nReply with ONLY a JSON object matching this JSON Schema:\n" + json.dumps(
                json_schema
            )
            kwargs["response_format"] = {"type": "json_object"}
        start = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                temperature=0.0,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt.user}],
                **kwargs,
            )
        except (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError) as err:
            raise TransientLLMError(f"groq: {err}") from err
        except openai.APIStatusError as err:
            if err.status_code in _TRANSIENT_STATUS:
                raise TransientLLMError(f"groq {err.status_code}") from err
            raise LLMError(f"groq {err.status_code}: {err}") from err
        text = resp.choices[0].message.content or ""
        usage = LLMUsage(
            prompt_id=prompt.prompt_id,
            provider=self.name,
            model=self.model,
            input_tokens=resp.usage.prompt_tokens if resp.usage else 0,
            output_tokens=resp.usage.completion_tokens if resp.usage else 0,
            latency_ms=(time.perf_counter() - start) * 1000,
        )
        return LLMResponse(text=text, usage=usage)
