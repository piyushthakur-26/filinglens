# Deployment

**Production setup (no card needed):** Vercel (web) → **Render free web service** (API, Docker, Singapore;
0.1 CPU / 512 MB) → Neon (Postgres + pgvector, free, Singapore). The viewer's PDFs live in a public Hugging Face
dataset. Cost: **₹0**. Render spins the API down after 15 minutes idle. The next visit wakes it in about a
minute: the UI pings `/health` on page load and shows a "waking up" note.

**Keeping it awake:** a free [cron-job.org](https://cron-job.org) job (owner's account) requests
`https://filinglens-api-3qxn.onrender.com/livez` every 5 minutes. `/livez` never touches Postgres, so Neon still
scales to zero. One always-on service uses ~744 of Render's 750 free instance-hours a month. The first run after a
sleep shows "Failed (output too large)": that is Render's wake-up page, and the runs after it return 200. The
GitHub `keep-warm.yml` schedule is only a backup: GitHub delays and drops scheduled runs.

```
Browser ──► Vercel (Next.js) ──SSE──► Render: filinglens-api (Docker) ──► Neon Postgres
                                         │  env: set through the Render API (copied from GitHub Actions secrets)
                                         └─ Gemini → Groq (free tiers) · PDFs: HF dataset · traces: Langfuse (optional)
```

**Never paste a secret into a chat or a tracked file.** Secrets go in `.env.production` (git-ignored, `chmod 600`).
`scripts/push_secrets.py` copies them into GitHub Actions secrets without printing them. The deploy workflow
then copies them into the Render service's environment.

**Fitting in 512 MB.** The serve image runs one uvicorn worker with `ONNX_THREADS=1` and `MALLOC_ARENA_MAX=2`.
The bge-small embedder and the MiniLM cross-encoder then peak at about **335 MB RSS** under load. With the
default thread count it is about 560 MB. Both figures were measured with the serve venv against Neon, 4 questions;
see `docs/lessons.md`.

## Option A: Render (used for the live demo)

1. **Accounts:** sign up at [render.com](https://render.com), [neon.tech](https://neon.tech),
   [vercel.com](https://vercel.com) and [huggingface.co](https://huggingface.co), using GitHub sign-in. No card needed.
2. **Neon:** *New project* → region **AWS Asia Pacific (Singapore)**. The migration creates the `vector` extension.
3. **Render API key:** *Account settings → API Keys → Create API Key*. Paste it into `.env.production`
   (`RENDER_API_KEY=`).
4. **Fill in `.env.production`** (the template lists where each value comes from), then:
   ```bash
   python3 scripts/push_secrets.py --check   # names only: what's filled in
   python3 scripts/push_secrets.py           # → GitHub Actions secrets (READER_DATABASE_URL is derived)
   ```
5. **Data:** migrate, ingest locally against Neon (your laptop does the parsing), then upload the PDFs:
   ```bash
   set -a; . ./.env.production; set +a
   env -u VIRTUAL_ENV uv run alembic -c backend/db/alembic.ini upgrade head
   EMBEDDER=fastembed RERANKER=fastembed make ingest            # PDFs in data/raw/ (TODO-HUMAN §2)
   env -u VIRTUAL_ENV uv run --with huggingface_hub python infra/hf/upload_pdfs.py
   ```
6. **Deploy the API:** `gh workflow run deploy-render.yml`, then `gh run watch`. The workflow runs:
   1. CI;
   2. the Neon migration;
   3. `infra/render/deploy.py`, which:
      - finds or creates the `filinglens-api` web service (free plan, Singapore, built from
        `infra/Dockerfile.api`);
      - replaces its environment;
      - deploys the tested commit and waits until it is live;
      - smoke-tests `/health` and warms the answer cache.

   The API URL is `https://filinglens-api.onrender.com`, or with a suffix if that name is taken; the workflow
   summary prints it.
7. **Frontend:** in Vercel, *Add New → Project → import `filinglens`* and set **Root Directory = `frontend`**.
   Set these variables, then deploy:
   - `NEXT_PUBLIC_API_URL` = the Render URL;
   - `NEXT_PUBLIC_SITE_URL` = the Vercel URL;
   - `NEXT_PUBLIC_GITHUB_URL` = `https://github.com/piyushthakur-26/filinglens`.
8. **Lock CORS to the site**, then redeploy the API:
   `gh variable set WEB_ORIGIN --body https://<app>.vercel.app && gh workflow run deploy-render.yml`
9. **Checks:** see section 6 below.

Later releases: `git tag v1.x.y && git push --tags` deploys the API, and Vercel deploys the frontend on every push to
`main`. The service's environment is replaced on every deploy, so change settings in `infra/render/deploy.py` or
GitHub secrets/variables, not in the Render dashboard.

**Forks** can skip the API key: *Render → New → Blueprint* reads `render.yaml` and asks for the secrets.

### Option C: Hugging Face Docker Space (needs PRO)
`infra/hf/deploy.py` and `deploy-hf.yml` (manual) deploy the same image to a Docker Space (2 vCPU / 16 GB, sleeps
after 48 h idle). Since 2026, Docker and Gradio Spaces on free CPU need a PRO subscription: the API answers
`402 Payment Required`. The PDF dataset (`infra/hf/upload_pdfs.py`) is free and is used by every option.

## Option B: Google Cloud Run (needs a billing account)
Same app, with scale-to-zero instances, Secret Manager and Workload Identity Federation. Use this if a GCP
billing account is available. The workflow is `deploy.yml` (manual).

### 1. GitHub
```bash
gh repo create "$GITHUB_REPO" --public --source=. --remote=origin \
  --description "Agentic research analyst for Indian annual reports: cited, verified answers (LangGraph, pgvector, evals in CI)"
git push -u origin main --tags
gh repo edit "$GITHUB_REPO" --enable-auto-merge=false --delete-branch-on-merge \
  --add-topic ai-agents,rag,langgraph,llm,evals,fastapi,nextjs,mcp,fintech,india
# Require CI before merging to main
gh api -X PUT "repos/$GITHUB_REPO/branches/main/protection" --input - <<'JSON'
{"required_status_checks": {"strict": true, "contexts": [
   "Backend (lint, types, tests)", "Frontend (lint, types, build)", "E2E (API + web + Playwright)",
   "Docker (build + run the serve image)", "Smoke eval gate (offline)"]},
 "enforce_admins": false, "required_pull_request_reviews": null, "restrictions": null}
JSON
```
Then, in **Settings → Code security**, turn on *Private vulnerability reporting* (SECURITY.md points to it) and
*Secret scanning*. Optional secrets for the full eval workflow (`evals.yml`): `gh secret set GEMINI_API_KEY` and
`gh secret set GROQ_API_KEY` (each prompts for the value).

### 2. Database (Neon)
1. Neon console → **New project** → Postgres 17, region **AWS Asia Pacific (Singapore)** or the closest one to
   `GCP_REGION`. The free plan gives 0.5 GB per project.
2. **SQL Editor** → `CREATE EXTENSION IF NOT EXISTS vector;`
3. **Connect** → choose the **direct** (not pooled) connection string. It looks like
   `postgresql://neondb_owner:…@ep-….ap-southeast-1.aws.neon.tech/neondb?sslmode=require`. Keep it in your
   password manager.
4. Make a strong password for the read-only role the SQL tool uses (Neon requires a strong one):
   `openssl rand -base64 24 | tr -d '/+='`. The *reader* URL is the same as the direct URL, with
   `filinglens_reader:<that password>` as the user and password.

**Does the data fit?** Measured on the real AMD 10-K: about **27 KB per page** across pages, chunks
(384-d vectors + HNSW) and financials. A 300-page annual report is about 8 MB, so 30 reports come to about 250 MB,
plus a few MB of conversation checkpoints. That's well within 0.5 GB.

### 3. Google Cloud (one-time)
```bash
gcloud projects create "$GCP_PROJECT_ID"            # or reuse a project
gcloud billing projects link "$GCP_PROJECT_ID" --billing-account=<ACCOUNT_ID>   # gcloud billing accounts list
WEB_ORIGIN='*' infra/gcp/setup.sh                    # re-run with the Vercel URL in step 5 to tighten bucket CORS
infra/gcp/budget.sh 500 INR                          # e-mail alerts at 50/90/100% of ₹500/month
```
`setup.sh` enables the APIs and creates:
- the Artifact Registry repo, with a cleanup policy;
- two service accounts: a runtime one that can read the secrets, and a deployer one that can deploy;
- the PDF bucket;
- **Workload Identity Federation**, so GitHub Actions can deploy with no JSON keys;
- the repo variables the deploy workflow reads.

When prompted, paste:

| Secret | Value |
|---|---|
| `database-url` | Neon direct URL (owner) |
| `reader-database-url` | Neon URL with `filinglens_reader:<reader password>` |
| `reader-db-password` | the reader password (the migration creates the role with it) |
| `gemini-api-key` | from [aistudio.google.com](https://aistudio.google.com/apikey) |
| `groq-api-key` | optional, from [console.groq.com](https://console.groq.com/keys) |
| `langfuse-public-key` / `langfuse-secret-key` | optional, from [cloud.langfuse.com](https://cloud.langfuse.com) |

### 4. Data
Ingest locally against Neon. Your laptop does the heavy parsing; Cloud Run never needs PDF libraries.
```bash
export DATABASE_URL='<Neon direct URL>' READER_DB_PASSWORD='<reader password>'   # this shell only
env -u VIRTUAL_ENV uv run alembic -c backend/db/alembic.ini upgrade head
EMBEDDER=fastembed RERANKER=fastembed make ingest      # PDFs from data/raw/ (see TODO-HUMAN.md §2)
infra/gcp/upload_pdfs.sh                               # PDFs → bucket, for the in-app viewer
unset DATABASE_URL READER_DB_PASSWORD
```
The serving image uses `EMBEDDER=fastembed`. Data ingested with the hash embedder is rejected at startup (the
embedder identity is stored in `app_meta`), so always ingest with `EMBEDDER=fastembed`.

### 5. Deploy
```bash
# First deploy, by hand (builds with Cloud Build; no local Docker needed):
WEB_ORIGIN=https://<your-vercel-app>.vercel.app infra/gcp/deploy.sh
```
`deploy.sh` does the following:
1. builds the image;
2. runs the migration as a Cloud Run **job** (`filinglens-migrate`);
3. deploys `filinglens-api` (min 0 / max 2 instances, 1 vCPU, 2 GiB, 300 s timeout for streaming, CPU boost
   for cold starts, secrets from Secret Manager, CORS restricted to `WEB_ORIGIN`);
4. smoke-tests `/health`;
5. **warms the answer cache** with the example questions.

**Frontend (Vercel):** *Add New → Project → import the repo*, set **Root Directory = `frontend`**, and add these
environment variables (Production):

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | the Cloud Run URL printed by `deploy.sh` |
| `NEXT_PUBLIC_SITE_URL` | `https://<your-vercel-app>.vercel.app` |
| `NEXT_PUBLIC_GITHUB_URL` | `https://github.com/piyushthakur-26/filinglens` |

Deploy. Then re-run `WEB_ORIGIN=https://<your-vercel-app>.vercel.app infra/gcp/setup.sh` (press Enter at each
secret prompt to keep the values) to restrict bucket CORS and set the `WEB_ORIGIN` repo variable. Vercel
redeploys the frontend on every push to `main`.

**Later deploys (CD):** `git tag v1.0.0 && git push --tags` (or *Actions → Deploy → Run workflow*). This runs the
full CI, then builds and pushes the image and runs `deploy.sh`, all through Workload Identity Federation.

## 6. Post-deploy checks (all options)
```bash
cd frontend && E2E_BASE_URL=https://filinglens-gamma.vercel.app npm run test:live   # desktop + mobile
```
By hand, check:
- the first question after idle shows the "waking up the server" note;
- example questions answer instantly (cached);
- asking quickly 11 times in a minute shows the friendly rate-limit message;
- the OG image renders (paste the URL into a social card validator);
- the page/PDF viewer opens cited pages.

Record the results below.

| Date | Check | Result |
|---|---|---|
| 2026-12-17 | `npm run test:live` (desktop + Pixel 7) against https://filinglens-gamma.vercel.app | 6/6 passed (14.5 s), with CORS locked to the site |
| 2026-12-17 | Deploy-time warm-up, real LLM (Gemini → Groq) on Render free | 6/6 examples verified or correctly refused; 16–78 s uncached |
| 2026-12-17 | Cached example latency | 0.16 s (`/ask`); `/health` 0.5 s warm |
| 2026-12-17 | Rate limit | 429 after 10/min per visitor. A spoofed `X-Forwarded-For` doesn't bypass it (`TRUSTED_PROXY_HOPS=3`, ADR 0008) |
| 2026-12-17 | Security headers | Site: CSP, HSTS (preload), nosniff, DENY framing, Permissions-Policy. API: nosniff, DENY, no-referrer, HSTS |
| 2026-12-17 | Memory on the 512 MB instance | No OOM/restart events after warm-up; ~335 MB peak measured locally (ONNX_THREADS=1) |

## Operations
- **Render:** see logs in the dashboard (*filinglens-api → Logs*; JSON, with request IDs). To roll back,
  re-run the deploy from an older tag (`gh workflow run deploy-render.yml --ref v1.0.0`) or use *Rollback* in the
  dashboard. To rotate a secret, edit `.env.production`, run `python3 scripts/push_secrets.py`, then redeploy.
  Free-plan limits: 750 instance-hours a month (one always-on service fits), and the service spins down
  after 15 minutes idle. Bandwidth overage suspends the service for the rest of the month; nothing is billed.
- **Google Cloud Run (Option B):**
  - **Logs:** `gcloud run services logs read filinglens-api --region "$GCP_REGION" --limit 100` (JSON, with request IDs).
  - **Rollback:** `gcloud run services update-traffic filinglens-api --region "$GCP_REGION" --to-revisions=<REVISION>=100`
    (`gcloud run revisions list --service filinglens-api --region "$GCP_REGION"`).
  - **Rotate a secret:** `printf '%s' "$NEW" | gcloud secrets versions add gemini-api-key --data-file=-`, then redeploy.
    Better: run `infra/gcp/setup.sh` and paste at the prompt.
  - **Cost guardrails:** `max-instances=2`; the API's daily request and cost caps; the per-IP rate limit; the answer
    cache; the GCP budget alert; Artifact Registry cleanup. Free tiers used: Cloud Run, Cloud Build
    (default machine), Secret Manager (6 active versions free, 7 used: a few cents a month at most), Neon free, Vercel Hobby, Gemini and Groq free tiers.
