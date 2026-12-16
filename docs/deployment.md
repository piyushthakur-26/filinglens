# Deployment

**Target:** Vercel (web) → Cloud Run (API) → Neon (Postgres + pgvector), on free tiers. Expected cost: **₹0/month**
at demo traffic. A billing budget alert is set anyway.

```
Browser ──► Vercel (Next.js) ──SSE──► Cloud Run: filinglens-api (min 0, max 2) ──► Neon Postgres
                                         │   secrets: Secret Manager          PDFs: public GCS bucket
                                         └── Gemini → Groq (free tiers)      traces: Langfuse (optional)
```

Everything below is copy-paste. **Never paste a secret into a chat or a file in this repo.** The scripts ask
for secret values on your terminal (hidden input) and send them straight to Secret Manager.

Before you start: `gh auth login`; install the gcloud CLI (`brew install --cask google-cloud-sdk`) and run
`gcloud auth login`; create accounts on [Neon](https://neon.tech) and [Vercel](https://vercel.com) (GitHub
sign-in is fine). Set these for the session:

```bash
export GITHUB_REPO=piyushthakur-26/filinglens
export GCP_PROJECT_ID=filinglens-<something-unique>
export GCP_REGION=asia-south1          # Mumbai
```

## 1. GitHub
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

## 2. Database (Neon)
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

## 3. Google Cloud (one-time)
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

## 4. Data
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

## 5. Deploy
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

## 6. Post-deploy checks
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
- **Logs:** `gcloud run services logs read filinglens-api --region "$GCP_REGION" --limit 100` (JSON, with request IDs).
- **Rollback:** `gcloud run services update-traffic filinglens-api --region "$GCP_REGION" --to-revisions=<REVISION>=100`
  (`gcloud run revisions list --service filinglens-api --region "$GCP_REGION"`).
- **Rotate a secret:** `printf '%s' "$NEW" | gcloud secrets versions add gemini-api-key --data-file=-`, then redeploy.
  Better: run `infra/gcp/setup.sh` and paste at the prompt.
- **Cost guardrails:** `max-instances=2`; the API's daily request and cost caps; the per-IP rate limit; the answer
  cache; the GCP budget alert; Artifact Registry cleanup. Free tiers used: Cloud Run, Cloud Build
  (default machine), Secret Manager (6 active versions free, 7 used: a few cents a month at most), Neon free, Vercel Hobby, Gemini and Groq free tiers.
