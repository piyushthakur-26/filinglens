# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [SemVer](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-17
First public release: live on free tiers (Vercel + Render + Neon), no card required.
### Added
- Production API on Render's free plan: `infra/render/deploy.py` + `deploy-render.yml` (tag → CI → Neon
  migration → Render API deploy → smoke test → cache warm-up), `render.yaml` Blueprint for forks, ADR 0008.
- `ONNX_THREADS` setting (default 1 in the serve image) + `MALLOC_ARENA_MAX=2`: peak RSS ~335 MB (was ~560 MB).
- Gemini model fallback list with fast failover, Groq as the last resort; `LLM_TIMEOUT_S`.
- PDFs for the viewer served from a public Hugging Face dataset (`PDF_BASE_URL` redirect).
- `scripts/push_secrets.py` (GitHub secrets from a git-ignored file, values never printed), Dependabot,
  least-privilege workflow tokens, branch protection, secret scanning + push protection.
- `docs/demo-script.md` (2-minute interview demo).
- Next.js research UI: live step timeline, verified-number badge, citation chips, page/PDF viewer with highlighted
  figures, charts, follow-ups, history, filters, bring-your-own Gemini key; evals and about pages.
- `/examples` endpoint; per-citation `highlights`; readable document titles.
- Playwright e2e + desktop/mobile screenshots (`scripts/e2e.sh`), cache warm-up script.
- Docker images: API (`serve`/`ingest` targets, ONNX models baked in, non-root) and web (Next.js standalone);
  CI builds and runs them.
- README (with demo GIF), LICENSE, CONTRIBUTING, SECURITY, issue/PR templates, ADR 0007.
- Lighthouse 98–100 on all pages, mobile and desktop.
- Deployment kit: `docs/deployment.md`, `infra/gcp/{setup,budget,deploy,upload_pdfs}.sh`, Cloud Build config,
  `deploy.yml` (tag → CI → build → migrate job → Cloud Run → smoke test, via Workload Identity Federation),
  `PDF_BASE_URL` redirect for bucket-hosted PDFs, data-agnostic live Playwright suite (`npm run test:live`).
### Changed
- The corpus list retries while a sleeping API wakes up; longer client timeouts for cold starts.
- Python ≥ 3.12 (drops the vulnerable soupsieve 2.x fork from the lockfile).
- Hugging Face Space and Cloud Run deploys are manual alternatives (HF Docker Spaces now need PRO; GCP needs billing).
- `PIPELINE_VERSION` → `2026.12.1` (invalidates cached answers without highlights).
- "I couldn't find this" answers are shown as a not-found notice, matching how the evals score them.
- `/research` is server-rendered (no Suspense bailout); a finished answer scrolls to its start.
### Fixed
- Hydration mismatch from the theme toggle; mobile header overflow; "1 steps"; inline links distinguishable
  without colour; tab panels wired to their tabs; heading order; 24 px minimum touch targets.

## [0.1.0] - 2026-12-16
MVP on fixture data, no API keys needed.
### Added
- Offline ingestion: page-aware PDF parsing, table-preserving chunking, line-based financials extraction with
  page provenance, embedder identity check.
- Hybrid retrieval: pgvector HNSW + Postgres FTS fused with RRF in one SQL statement, optional cross-encoder
  rerank, metadata filters; retrieval ablation.
- LangGraph agent: guard → understand → plan → act → grade → rewrite → answer → verify → repair → finalize;
  read-only SQL tool, AST calculator, deterministic page-level verifier, multi-turn memory.
- Guardrails: advice refusal, prompt-injection sanitising, input limits.
- FastAPI: SSE streaming, answer cache, rate limits, daily budget, feedback, health, metrics.
- After 0.1.0 (same day): eval harness + CI gate (Phase 6), Langfuse tracing (Phase 7), MCP server (Phase 8).
