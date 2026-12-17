# Changelog

All notable changes to this project. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [SemVer](https://semver.org/).

## [Unreleased]
### Added
- A one-minute video walkthrough of the live site (`make walkthrough`) and a mobile screenshot row in the README.
- `docs/adding-reports.md`: downloading, registering, ingesting and publishing a new annual report.
### Changed
- `make screenshots` records from a site serving the real corpus (default: the live demo) instead of fixtures.
- The MCP guide documents one client configuration that works across clients.

## [1.1.3] - 2026-12-17
### Fixed
- The verifier accepted a figure restated in another unit when only the digits matched: a cached example said
  "₹1,52,913 crore (₹152,913 million)" (152,913 crore is 1,529,130 million) and was marked verified. A number
  written with a different unit must now match after conversion, in claims and in the narrative.
- A comparison claim without numbers that cites only calculations ("Infosys's margin is higher than Maruti
  Suzuki's" [C1][C2]) was marked unsupported, because calculations have no page. It is now checked against the
  calculations' company and metric and their input facts' pages.
### Changed
- `pipeline_version` 2026.12.3: cached answers were produced by the looser verifier and are regenerated.
- README demo GIF and screenshots re-recorded on the real FY25 reports (they showed the fictional fixtures).

## [1.1.2] - 2026-12-17
### Fixed
- The first question after Neon suspended its idle compute failed with "Something went wrong": LangGraph's
  checkpointer pool handed out a connection Neon had killed. It now tests each connection on checkout, like the
  main pool (regression test kills every backend mid-run).
### Changed
- The live API is kept awake by a cron-job.org ping every 5 minutes; GitHub's scheduled workflow ran only twice
  in 13 hours and stays as a backup.

## [1.1.1] - 2026-12-17
### Fixed
- The API was OOM-killed on Render (512 MB) by the cross-encoder on full-length real chunks: ONNX Runtime's
  arena grew ~175 MB per padded batch. Reranking one pair at a time adds ~40 MB and is no slower.

## [1.1.0] - 2026-12-17
Real data: the public demo now runs on three real FY25 annual reports (Infosys, HDFC Bank, Maruti Suzuki)
instead of the fictional ACME/Globex fixtures.
### Added
- India golden set (`evals/datasets/india_golden.jsonl`, 25 hand-checked items: lookups, calculations,
  comparisons, text-only figures, explanations, refusals) and its first real-model scorecard.
- Statement-first extraction (ADR 0009): figures come from the primary statements, found by title, with scope
  and unit per statement; bank net interest income derived as interest earned − interest expended.
- `/livez` (no database) for Render's health check and a 10-minute keep-warm workflow, so Neon can still
  scale to zero.
- `scripts/remove_corpus.py` (dry run by default) to retire a corpus from a database.
- Data-aware example questions: they only ask for figures the corpus actually has.
### Changed
- Production serves only the `india` corpus; the Hugging Face PDF dataset mirrors `data/raw/` exactly.
- Side-by-side statements are chunked per statement column.
- `/companies` and the "companies I cover" refusal list only companies with ingested reports.
- Landing-page answer preview shows a real, verified answer.
### Fixed
- Catastrophic regex backtracking on long statement lines (minutes → under a second per report).
- Wrong figures from highlights pages, `'000` units (HDFC Bank), interleaved side-by-side pages, and cash-flow
  lines read as balance-sheet items.
- The verifier accepted a prior-year figure printed in the same row as the cited fact (e.g. Maruti PAT stated
  as ₹134,882 million, the FY24 column). Such numbers now fail with a hint the repair step can act on.
- Derived bank NII failed verification; combined raw values are now checked part by part, with signs.
- Pooled connections killed by Neon's auto-suspend broke long ingests (and could break the first request after
  a quiet spell): connections are checked on checkout.
- Fullwidth citation markers (`【F1】`) leaking into answers; the partial-verification warning said "0 statements".
- The ₹ sign extracted as a backtick; placeholder source URLs rendered as links.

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
