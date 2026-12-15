# What broke and how I fixed it

A running log of real problems hit while building FilingLens. The README summarises the best ones.

## 2026-12-16 — No Docker on the dev machine; Homebrew pgvector didn't match Postgres 17
- **Symptom:** `CREATE EXTENSION vector` failed: the Homebrew pgvector bottle only ships builds for Postgres 18/19,
  while the machine ran Postgres 17. Docker (the planned `pgvector/pgvector` image) wasn't installed.
- **Fix:** installed `postgresql@18` and run a *project-local* cluster (`.pgdata/`, port 5433, git-ignored) via
  `make db-local`. `make db` picks Docker when available, otherwise this cluster. The system Postgres is untouched.
- **Lesson:** make the dev DB reproducible from the Makefile, and don't assume Docker exists.

## 2026-12-16 — Financials extractor assigned numbers to the wrong years on a real 10-K
- **Symptom:** on fixtures every value was right, but on AMD's 2022 10-K the extractor produced rows for 2016/2019
  with share counts labelled as EPS. pdfplumber's table cells were the problem: year headers sat *outside* the
  detected table, `$` signs became their own cells and shifted columns, and my fallback "infer the column years"
  silently guessed wrong. A bare `Basic` label matched the weighted-average *share count* row.
- **Fix:** switched the rules extractor to **line-based parsing of page text** (label + trailing numbers, aligned
  to the nearest year-header line above, note references dropped). Pages with no year header are skipped —
  *no guessing*. Removed the bare `Basic` label pattern. AMD now yields the correct 2022 revenue (23,601),
  net income (1,320), operating income (1,264), total assets (67,580), cash (4,835).
- **Lesson:** fixtures you design yourself are too clean. Test the extractor on one messy real document early;
  for financial data, a missing value (agent falls back to document search) is far better than a wrong one.

## 2026-12-16 — The cross-encoder reranker made retrieval *worse* on financial tables
- **Symptom:** retrieval ablation on the fixture corpus with real models: hybrid RRF MRR 0.81, hybrid + MS-MARCO
  MiniLM cross-encoder MRR 0.69. The reranker prefers prose that *talks about* revenue (chairman's letter) over the
  markdown P&L table that *contains* it.
- **Fix / decision:** keep the reranker pluggable (`RERANKER=fastembed|overlap|none`) and decide with data: the
  ablation runs on the real India golden set before choosing the production default. Table chunks are prefixed
  with their heading + unit line, which helps both rankers.
- **Lesson:** "add a reranker" is not automatically an improvement — measure it on your own document types.
