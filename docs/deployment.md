# Deployment

**Production setup (no card needed):** Vercel (web) → **Hugging Face Docker Space** (API, free CPU: 2 vCPU,
16 GB RAM) → Neon (Postgres + pgvector, free). PDFs for the viewer live in a public Hugging Face dataset.
Cost: **₹0**. The Space sleeps after 48 h without visits; the next visit wakes it in a few minutes.

```
Browser ──► Vercel (Next.js) ──SSE──► HF Space: filinglens-api (Docker) ──► Neon Postgres
                                         │  secrets: Space secrets (copied from GitHub Actions secrets)
                                         └─ Gemini → Groq (free tiers) · PDFs: HF dataset · traces: Langfuse (optional)
```

**Never paste a secret into a chat or a tracked file.** Secrets go in `.env.production` (git-ignored, `chmod 600`).
`scripts/push_secrets.py` copies them into GitHub Actions secrets without printing them, and the deploy workflow
copies them into the Space.

## Option A: Hugging Face Space (used for the live demo)

1. **Accounts:** sign up at [huggingface.co](https://huggingface.co), [neon.tech](https://neon.tech) and
   [vercel.com](https://vercel.com) (GitHub sign-in works for all three). No card needed.
2. **Neon:** *New project* → Postgres 17 → region **AWS Asia Pacific (Singapore)**. The migration creates the
   `vector` extension itself.
3. **Fill in `.env.production`** (the template lists where each value comes from), then:
   ```bash
   python3 scripts/push_secrets.py --check   # names only: what's filled in
   python3 scripts/push_secrets.py           # → GitHub Actions secrets (READER_DATABASE_URL is derived)
   ```
4. **Data:** migrate, ingest locally against Neon (your laptop does the parsing), upload the PDFs:
   ```bash
   set -a; . ./.env.production; set +a
   env -u VIRTUAL_ENV uv run alembic -c backend/db/alembic.ini upgrade head
   EMBEDDER=fastembed RERANKER=fastembed make ingest            # PDFs in data/raw/ (TODO-HUMAN §2)
   EMBEDDER=fastembed RERANKER=fastembed make ingest-fixtures   # optional: the ACME/Globex demo companies
   env -u VIRTUAL_ENV uv run --with huggingface_hub python infra/hf/upload_pdfs.py
   ```
5. **Deploy the API:** `gh workflow run deploy-hf.yml`, then `gh run watch`. The workflow runs:
   1. CI;
   2. the Neon migration;
   3. `infra/hf/deploy.py`, which creates the Space, sets its secrets and variables, uploads the build
      context, waits for the build, smoke-tests `/health` and warms the answer cache.

   The API URL is `https://<hf-user>-filinglens-api.hf.space`.
6. **Frontend:** in Vercel, *Add New → Project → import `filinglens`*, set **Root Directory = `frontend`**, and set
   `NEXT_PUBLIC_API_URL` = the Space URL, `NEXT_PUBLIC_SITE_URL` = the Vercel URL,
   `NEXT_PUBLIC_GITHUB_URL` = `https://github.com/piyushthakur-26/filinglens`. Deploy.
7. **Lock CORS to the site**, then redeploy the API:
   `gh variable set WEB_ORIGIN --body https://<app>.vercel.app && gh workflow run deploy-hf.yml`
8. **Checks:** see section 6 below.

Later releases: `git tag v1.x.y && git push --tags` deploys the API; Vercel deploys the frontend on every push to `main`.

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
EMBEDDER=fastembed RERANKER=fastembed make ingest-fixtures   # optional: keep the ACME/Globex demo companies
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

## 6. Post-deploy checks (both options)
```bash
cd frontend && E2E_BASE_URL=https://<your-vercel-app>.vercel.app npm run test:live   # desktop + mobile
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
| | `npm run test:live` | |
| | Cold start time (first `/health`) | |
| | Cached example latency | |
| | Rate limit + demo-limit messages | |
| | Lighthouse (mobile) on the live URL | |

## Operations
- **Hugging Face Space:** logs at `https://huggingface.co/spaces/<hf-user>/filinglens-api?logs=container`. To roll
  back, re-run *Deploy (Hugging Face Space)* from an older tag (`gh workflow run deploy-hf.yml --ref v1.0.0`). To
  rotate a secret, edit `.env.production`, then run `python3 scripts/push_secrets.py` and redeploy.
- **Logs:** `gcloud run services logs read filinglens-api --region "$GCP_REGION" --limit 100` (JSON, with request IDs).
- **Rollback:** `gcloud run services update-traffic filinglens-api --region "$GCP_REGION" --to-revisions=<REVISION>=100`
  (`gcloud run revisions list --service filinglens-api --region "$GCP_REGION"`).
- **Rotate a secret:** `printf '%s' "$NEW" | gcloud secrets versions add gemini-api-key --data-file=-`, then redeploy.
  Better: run `infra/gcp/setup.sh` and paste at the prompt.
- **Cost guardrails:** `max-instances=2`; the API's daily request and cost caps; the per-IP rate limit; the answer
  cache; the GCP budget alert; Artifact Registry cleanup. Free tiers used: Cloud Run, Cloud Build
  (default machine), Secret Manager (6 active versions free, 7 used: a few cents a month at most), Neon free, Vercel Hobby, Gemini and Groq free tiers.
