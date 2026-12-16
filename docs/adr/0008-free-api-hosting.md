# 0008: Host the API on Render's free plan

**Status:** accepted · 2026-12-16 (supersedes the hosting choice in 0007's context; the image design stands)

## Context
The API image ([ADR 0007](0007-container-images.md)) needs a container host that costs nothing and asks for no card.
We tried three:

- **Google Cloud Run** (scale to zero, WIF deploys) needs a billing account, and the owner's card was declined.
- **Hugging Face Docker Spaces** (2 vCPU / 16 GB free) now answer `402 Payment Required`: Docker and Gradio
  Spaces on free CPU need PRO.
- **Render's free plan** has no payment step, runs a Dockerfile, offers Singapore (same region as Neon), and
  has a REST API. Its limits are 0.1 CPU and 512 MB RAM, a 15-minute idle spin-down with a cold start of about
  a minute, and 750 instance-hours a month.

## Decision
- Production API: one Render free web service built from `infra/Dockerfile.api`. It is created, configured and
  deployed by `infra/render/deploy.py` from `deploy-render.yml`, after CI and the Neon migration. Secrets flow
  from GitHub Actions secrets to the Render API and are never printed or committed.
- Fit in 512 MB without dropping the cross-encoder: `ONNX_THREADS=1` (new setting, passed to fastembed),
  `MALLOC_ARENA_MAX=2` and one uvicorn worker. The measured peak is ~335 MB RSS, against ~560 MB with default
  threads. With 0.1 CPU, extra threads would not help anyway.
- Cold starts are hidden as far as possible: the UI pings `/health` on page load, the example answers are cached
  in Postgres, and the deploy warms that cache.
- Cloud Run (`deploy.yml`, `infra/gcp/`) and HF Spaces (`deploy-hf.yml`, `infra/hf/deploy.py`) stay as manual,
  documented alternatives. `render.yaml` gives forks a one-click Blueprint.

## Consequences
- The first visit after idle waits about 60 s. That is acceptable for a portfolio demo, and the UI says so.
- 0.1 CPU makes uncached answers CPU-light but LLM-bound. Retrieval (embed + rerank of ~30 candidates) adds
  roughly 1–2 s on this plan.
- Rate limiting needs `TRUSTED_PROXY_HOPS=3` on Render. Requests pass through Cloudflare, then Render's proxy,
  so `X-Forwarded-For` ends with `…, <client>, <Cloudflare>, <Render internal 10.x>`. We measured this live from
  the limiter's log key: with 1 hop every visitor shared Render's internal IP (one global bucket), and with 2
  they shared a Cloudflare egress IP. With 3, the key is the caller's address, and spoofed entries to the left
  are ignored. Sending 12 requests, each with a different fake `X-Forwarded-For`, still hit 429 after 10.
