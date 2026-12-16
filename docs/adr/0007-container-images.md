# 0007 — Container images: baked models, explicit migrations, separate ingest target

**Status:** accepted · 2026-12-16

## Context
The API runs on Cloud Run, which scales to zero: every cold start pays for image pull, Python import, model
load and DB connection. The free tier also limits image size and instance memory. Ingestion needs PDF parsing
(pdfplumber, optionally Docling with torch), which serving never does.

## Decision
- **One Dockerfile, three useful targets** (`infra/Dockerfile.api`): `serve` (default) has only the runtime
  dependency set (`uv sync --no-default-groups`), so no pdfplumber, Docling or torch; `ingest` adds the `ingest` group
  and runs `backend.ingestion.cli`; `models` is a build-only stage.
- **Models are baked in at build time** (bge-small embedder + MiniLM cross-encoder, ~150 MB ONNX) and the
  serve image sets `HF_HUB_OFFLINE=1`. A cold start never downloads, and a Hugging Face outage can't take the
  API down.
- **Migrations are explicit**: `entrypoint.sh` runs Alembic only when `RUN_MIGRATIONS=true` (compose, or a
  one-off Cloud Run job at deploy), never on every instance start, where concurrent instances would race.
- **Non-root** (uid 1000, as Hugging Face Spaces expects), one uvicorn worker per instance (scale by instances; models load per process),
  `--proxy-headers` because Cloud Run terminates TLS. Settings come only from the environment; `.env` never enters
  the build context (`.dockerignore`).
- The web image is Next.js `output: "standalone"` on `node:alpine`, also non-root. Vercel is the primary host;
  the image exists for compose and self-hosting.

## Consequences
- The serve image is ~0.6 GB (Python slim + ~260 MB venv + ~150 MB models), all of it needed at runtime.
- Changing the embedding model means rebuilding the image **and** re-ingesting; the `app_meta` embedder check
  fails fast if they disagree.
- Docker isn't available on the build machine. The image contents were verified by running the exact serve-only
  dependency set and entrypoint locally, and CI builds and runs both images on every push.
