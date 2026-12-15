# 4. One LLM interface, multiple providers, and a deterministic FakeLLM

- **Status:** accepted · 2026-12-16

## Context
Free tiers change (models are deprecated, quotas shrink), CI must run without keys, and the public demo must survive
a provider outage.

## Decision
- `LLMProvider.complete(prompt, json_schema=None)` is the only LLM call site. Providers: Gemini (`google-genai`,
  native JSON-schema output), Groq (OpenAI-compatible, JSON mode + schema in the prompt), `FakeLLM`.
- `FallbackLLM` retries transient errors (429/5xx/timeouts) with exponential backoff, then falls back to the next
  provider; permanent errors skip straight to the next one. `MeteredLLM` records tokens and enforces a per-request
  token budget. A user-supplied Gemini key ("bring your own key") goes first in the chain.
- Structured output is validated with Pydantic; one "repair" re-ask with the validation error, then fail.
- Prompts are versioned files (`backend/agent/prompts/*.md`) rendered with Jinja2. `RenderedPrompt` carries the
  template variables, so `FakeLLM` implements each prompt's *contract* deterministically from structured inputs.
- Every LLM-dependent node degrades gracefully: understanding falls back to the deterministic pre-pass, planning to
  the raw question, grading to "sufficient"; a dead answer step returns a friendly error.

## Consequences
- + Model choice is configuration (`LLM_PROVIDER`, `GEMINI_MODEL`, `GROQ_MODEL`); CI and the smoke eval need no keys.
- − FakeLLM smoke scores measure the pipeline (tools, verifier, routing), not language quality: the README says so.
