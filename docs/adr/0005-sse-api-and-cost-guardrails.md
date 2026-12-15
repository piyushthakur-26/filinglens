# 0005 — Streaming API (SSE) and cost guardrails

**Status:** accepted · 2026-12-16

## Context
An agent run takes several seconds (plan → search → SQL → calculate → answer → verify). A spinner hides that
work; showing it is both better UX and the product's main "trust" signal. The public demo also runs on free LLM
tiers, so a curious crowd (or a script) must not be able to burn the quota or produce a bill.

## Decision
- `POST /ask` streams **Server-Sent Events** (`meta`, `step`, `final`, `limit`, `error`) via `sse-starlette`.
  SSE over WebSockets: one-way is all we need, it works through Cloud Run and proxies, and `fetch` can read it.
  The LangGraph run is synchronous; it is iterated in a worker thread (`iterate_in_threadpool`) so the event loop
  stays free. If the client disconnects, no further nodes are pulled. `?stream=false` returns one JSON body.
- **Conversation memory** uses LangGraph's `PostgresSaver` (same database, own autocommit pool). Only a short
  `history` list (last 6 turns) is meaningful across turns; per-turn fields are reset by `new_turn`.
- **Answer cache** (`answer_cache` table) keyed by normalised question + filters + pipeline version + model.
  Only first turns are cached (follow-ups depend on context) and only verified / not-applicable answers and
  deterministic refusals; errors, partial and unverified answers are never cached. A cache hit is written into
  the thread's history (`AgentRunner.remember`) so a follow-up after a cached answer still works.
- **Guardrails, cheapest first:** body-size limit (413) → per-IP rate limit (slowapi, `RATE_LIMIT`, friendly 429)
  → deterministic input checks → cache → daily global caps (`DAILY_REQUEST_CAP`, `DAILY_BUDGET_USD` from
  `usage_daily`) → per-question token/step/time budget inside the agent. Over the daily cap the API sends
  "Demo limit reached — add your own free Gemini key or try tomorrow"; cached answers are still served.
- **Bring your own key:** an `X-Gemini-Key` header puts the user's key first in the provider chain and skips the
  daily cap. It is format-checked, never logged or stored, and its usage is recorded at zero cost.
- **Client IP** for rate limiting is the socket peer, or with `TRUSTED_PROXY_HOPS=N` the N-th entry from the right
  of `X-Forwarded-For` (Cloud Run: 1). Left-most entries are client-controlled and ignored.

## Consequences
- slowapi's limiter is in-memory per instance: good enough for a single small Cloud Run instance, and the daily
  caps (in Postgres) are global. A multi-instance deployment would move limits to Redis.
- The cache means repeated demo questions are instant and free, which matters on free tiers.
