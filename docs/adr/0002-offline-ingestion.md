# 2. Offline ingestion, separate from the serving API

- **Status:** accepted · 2026-12-16

## Context
PDF parsing (Docling pulls in torch and layout models, ~2 GB) is heavy and slow, while the API must cold-start fast
on Cloud Run (scale-to-zero) and fit in a small container.

## Decision
Ingestion is a CLI (`python -m backend.ingestion.cli`) that runs on a laptop or a manual GitHub Action and writes to
Postgres (local or Neon). Dependencies are split with uv dependency groups: the project's runtime dependencies are the
*serve* set (no PDF parsing); `ingest` adds pdfplumber; `docling` is optional. The serve Docker image installs only
the runtime set, plus the ONNX embedding + reranker models baked in at build time.

Ingestion is idempotent (documents keyed by SHA-256 of the PDF, chunk rows keyed by content hash) and resumable
(each document is written in one transaction and marked `done`; failures are retried from scratch).
The embedder identity is recorded in `app_meta`, and both ingestion and serving refuse to run with a different one.

## Consequences
- + Small, fast serving image; parsing problems never affect the live demo.
- + Real data can be ingested into Neon from a laptop with the same command.
- − Two environments to keep in sync (same embedder): enforced by the `app_meta` check.
