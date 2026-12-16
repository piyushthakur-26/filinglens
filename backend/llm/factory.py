"""Build the configured LLM (single provider, fallback chain, or FakeLLM)."""

from __future__ import annotations

from backend.app.settings import Settings
from backend.llm.base import LLMError, LLMProvider
from backend.llm.chain import FallbackLLM
from backend.llm.fake import FakeLLM
from backend.llm.providers import GeminiProvider, GroqProvider


def _providers(name: str, settings: Settings, gemini_key: str | None) -> list[LLMProvider]:
    """Providers for one name. Gemini yields one provider per model in GEMINI_MODEL (a fallback list)."""
    if name == "gemini":
        key = gemini_key or (settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else None)
        if not key:
            return []
        models = [m.strip() for m in settings.gemini_model.split(",") if m.strip()]
        return [GeminiProvider(key, m, settings.llm_timeout_s) for m in models]
    if name == "groq":
        if not settings.groq_api_key:
            return []
        return [
            GroqProvider(
                settings.groq_api_key.get_secret_value(), settings.groq_model, settings.llm_timeout_s
            )
        ]
    if name == "fake":
        return [FakeLLM()]
    raise LLMError(f"unknown LLM provider {name!r}")


def build_llm(settings: Settings, *, user_gemini_key: str | None = None) -> LLMProvider:
    """Return the LLM for a request.

    - `fake`: offline deterministic mode.
    - `gemini` / `groq`: that provider only (with retries).
    - `auto`: `LLM_FALLBACK_ORDER` providers that have keys, e.g. Gemini then Groq.
    A user-supplied Gemini key ("bring your own key") is placed first in the chain.
    """
    if settings.llm_provider == "fake" and not user_gemini_key:
        return FakeLLM()
    if settings.llm_provider == "auto" or user_gemini_key:
        order = [n.strip() for n in settings.llm_fallback_order.split(",") if n.strip()]
        if user_gemini_key and "gemini" not in order:
            order.insert(0, "gemini")
    else:
        order = [settings.llm_provider]
    providers = [p for n in order for p in _providers(n, settings, user_gemini_key)]
    if not providers:
        raise LLMError(f"No LLM provider has an API key (order={order}). Set keys or LLM_PROVIDER=fake.")
    return FallbackLLM(providers, retries=settings.llm_max_retries)
