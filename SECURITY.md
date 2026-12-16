# Security policy

## Reporting a vulnerability
Please **don't open a public issue**. Use GitHub's private vulnerability reporting
(**Security → Report a vulnerability** on this repository). You'll get an acknowledgement within 72 hours and a fix
or mitigation plan within 14 days for confirmed issues.

In scope: the API (`backend/`), the MCP server, the web app, and the deployment configuration in this repo.
Especially interesting: ways to make the agent state an unverified number as fact, prompt injection through
report text, bypassing the read-only SQL role, rate-limit/budget bypass, and secret exposure.

## How FilingLens is hardened
- **No secrets in git**: `.env` is ignored, a gitleaks pre-commit hook scans every commit, and production secrets
  live in Google Secret Manager. CI deploys with Workload Identity Federation (no JSON keys).
- **SQL**: the agent's `query_financials` tool uses parameterised, allow-listed queries on a separate
  read-only Postgres role (`default_transaction_read_only`, 3 s `statement_timeout`, SELECT on three tables).
- **Prompt injection**: retrieved report text is treated as data. Instruction-like sentences are stripped before the
  model sees them, and numbers are verified against the *sanitised* page.
- **Abuse and cost**: input length and request-body limits, per-IP rate limits, a daily request and cost budget
  with a friendly limit message, and an answer cache. A user's own Gemini key is sent per request and never stored
  server-side.
- **Web**: strict security headers and CSP, no third-party scripts, and PDF paths resolved against an allow-list
  of directories (no path traversal).
- **Containers**: non-root users, and no ingestion dependencies in the serving image.
