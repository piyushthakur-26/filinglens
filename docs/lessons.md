# What broke and how I fixed it

A running log of real problems hit while building FilingLens. The README summarises the best ones.

## 2026-12-16 — No Docker on the dev machine; Homebrew pgvector didn't match Postgres 17
- **Symptom:** `CREATE EXTENSION vector` failed: the Homebrew pgvector bottle only ships builds for Postgres 18/19,
  while the machine ran Postgres 17. Docker (the planned `pgvector/pgvector` image) wasn't installed.
- **Fix:** installed `postgresql@18` and run a *project-local* cluster (`.pgdata/`, port 5433, git-ignored) via
  `make db-local`. `make db` picks Docker when available, otherwise this cluster. The system Postgres is untouched.
- **Lesson:** make the dev DB reproducible from the Makefile, and don't assume Docker exists.
