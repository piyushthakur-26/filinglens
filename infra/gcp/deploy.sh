#!/usr/bin/env bash
# Build → migrate → deploy the API to Cloud Run → smoke test. Used by hand and by .github/workflows/deploy.yml.
#   export GCP_PROJECT_ID=... WEB_ORIGIN=https://your-app.vercel.app ; infra/gcp/deploy.sh
# Options (env): IMAGE=<already pushed image> skips the build (CI builds with Docker); without it the image is built
# remotely with Cloud Build (no local Docker needed). SEARCH_CORPORA (default "india,fixture"; use "india" once real
# reports are ingested). LLM_PROVIDER (default auto = Gemini, then Groq).
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
: "${WEB_ORIGIN:?set WEB_ORIGIN to the Vercel URL, e.g. https://filinglens.vercel.app}"
: "${SEARCH_CORPORA:=india,fixture}"
: "${LLM_PROVIDER:=auto}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
gcloud config set project "$GCP_PROJECT_ID" >/dev/null

if [ -z "${IMAGE:-}" ]; then
  IMAGE="${IMAGE_BASE}:${TAG}"
  say "Building $IMAGE with Cloud Build"
  gcloud builds submit --region="$GCP_REGION" --config=infra/gcp/cloudbuild.yaml \
    --substitutions="_IMAGE=${IMAGE}" .
fi

TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
# YAML env file: CORS_ORIGINS may contain commas, which --set-env-vars can't take.
cat > "$TMP/env.yaml" <<YAML
LLM_PROVIDER: "${LLM_PROVIDER}"
CORS_ORIGINS: "${WEB_ORIGIN}"
TRUSTED_PROXY_HOPS: "1"
SEARCH_CORPORA: "${SEARCH_CORPORA}"
PDF_BASE_URL: "https://storage.googleapis.com/${PDF_BUCKET}"
PIPELINE_VERSION: "${PIPELINE_VERSION:-$(python3 -c "import re;print(re.search(r'default=\"([^\"]+)\"', open('backend/app/settings.py').read().split('pipeline_version')[1]).group(1))")}"
LOG_LEVEL: "INFO"
YAML
secret_flags="DATABASE_URL=database-url:latest,READER_DATABASE_URL=reader-database-url:latest,GEMINI_API_KEY=gemini-api-key:latest"
for pair in GROQ_API_KEY=groq-api-key LANGFUSE_PUBLIC_KEY=langfuse-public-key LANGFUSE_SECRET_KEY=langfuse-secret-key; do
  # Optional secrets are mounted only if they have a value.
  if [ -n "$(gcloud secrets versions list "${pair#*=}" --filter=state=ENABLED --format='value(name)' --limit=1 2>/dev/null)" ]; then
    secret_flags="${secret_flags},${pair}:latest"
  fi
done

say "Migrating the database (Cloud Run job)"
gcloud run jobs deploy filinglens-migrate --image="$IMAGE" --region="$GCP_REGION" --service-account="$RUN_SA" \
  --args=migrate --max-retries=0 --task-timeout=300 --memory=1Gi \
  --set-secrets="DATABASE_URL=database-url:latest,READER_DB_PASSWORD=reader-db-password:latest" --quiet
gcloud run jobs execute filinglens-migrate --region="$GCP_REGION" --wait

say "Deploying $SERVICE"
gcloud run deploy "$SERVICE" --image="$IMAGE" --region="$GCP_REGION" --service-account="$RUN_SA" \
  --allow-unauthenticated --port=8080 --min-instances=0 --max-instances=2 --cpu=1 --memory=2Gi \
  --concurrency=8 --timeout=300 --cpu-boost --execution-environment=gen2 \
  --env-vars-file="$TMP/env.yaml" --set-secrets="$secret_flags" --labels=app=filinglens --quiet
URL=$(gcloud run services describe "$SERVICE" --region="$GCP_REGION" --format='value(status.url)')

say "Smoke test $URL"
for i in $(seq 1 30); do curl -fs "$URL/health" >/dev/null && break; sleep 3; done
curl -fs "$URL/health"; echo
python3 scripts/warm_cache.py --api "$URL" --pause 7
echo "API: $URL"
