#!/usr/bin/env bash
# One-time Google Cloud setup for FilingLens. Idempotent: safe to re-run.
#   export GCP_PROJECT_ID=... GITHUB_REPO=owner/filinglens [GCP_REGION=asia-south1] [WEB_ORIGIN=https://x.vercel.app]
#   infra/gcp/setup.sh
# Prompts for secret values on your terminal (input hidden); they go straight to Secret Manager.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
: "${WEB_ORIGIN:=*}"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
exists() { "$@" >/dev/null 2>&1; }

gcloud config set project "$GCP_PROJECT_ID" >/dev/null
PROJECT_NUMBER=$(gcloud projects describe "$GCP_PROJECT_ID" --format='value(projectNumber)')

say "Enabling APIs"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com storage.googleapis.com \
  billingbudgets.googleapis.com cloudresourcemanager.googleapis.com

say "Artifact Registry: $AR_REPO ($GCP_REGION)"
exists gcloud artifacts repositories describe "$AR_REPO" --location="$GCP_REGION" ||
  gcloud artifacts repositories create "$AR_REPO" --repository-format=docker --location="$GCP_REGION" \
    --description="FilingLens images"
# Keep storage (and cost) small: delete untagged images older than 14 days, keep the 5 newest.
cat > $TMP/ar-cleanup.json <<'JSON'
[{"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 5}},
 {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"olderThan": "1209600s"}}]
JSON
gcloud artifacts repositories set-cleanup-policies "$AR_REPO" --location="$GCP_REGION" \
  --policy=$TMP/ar-cleanup.json --no-dry-run >/dev/null

say "Service accounts"
exists gcloud iam service-accounts describe "$RUN_SA" ||
  gcloud iam service-accounts create "${RUN_SA%%@*}" --display-name="FilingLens Cloud Run runtime"
exists gcloud iam service-accounts describe "$DEPLOY_SA" ||
  gcloud iam service-accounts create "${DEPLOY_SA%%@*}" --display-name="FilingLens GitHub deployer"
# secretmanager.viewer = secret *metadata* only (deploy.sh checks which optional secrets are set); no payload access.
for role in roles/run.admin roles/artifactregistry.writer roles/secretmanager.viewer; do
  gcloud projects add-iam-policy-binding "$GCP_PROJECT_ID" --member="serviceAccount:$DEPLOY_SA" \
    --role="$role" --condition=None >/dev/null
done
# The deployer may deploy services that run as the runtime account (and nothing else).
gcloud iam service-accounts add-iam-policy-binding "$RUN_SA" --member="serviceAccount:$DEPLOY_SA" \
  --role=roles/iam.serviceAccountUser >/dev/null

say "Secrets (input is hidden; press Enter to keep an existing value)"
for name in "${SECRETS[@]}"; do
  exists gcloud secrets describe "$name" || gcloud secrets create "$name" --replication-policy=automatic >/dev/null
  gcloud secrets add-iam-policy-binding "$name" --member="serviceAccount:$RUN_SA" \
    --role=roles/secretmanager.secretAccessor >/dev/null
  has_version=$(gcloud secrets versions list "$name" --filter=state=ENABLED --format='value(name)' --limit=1)
  prompt="  $name"; [ -n "$has_version" ] && prompt="$prompt (already set)"
  read -rsp "$prompt: " value; echo
  if [ -n "$value" ]; then printf '%s' "$value" | gcloud secrets versions add "$name" --data-file=- >/dev/null; fi
  unset value
  if [ -z "$has_version" ] && [ -z "$(gcloud secrets versions list "$name" --format='value(name)' --limit=1)" ]; then
    echo "    (empty for now: optional for groq/langfuse; required for database-url and gemini-api-key)"
  fi
done

say "PDF bucket gs://$PDF_BUCKET (public read: annual reports are public documents)"
exists gcloud storage buckets describe "gs://$PDF_BUCKET" ||
  gcloud storage buckets create "gs://$PDF_BUCKET" --location="$GCP_REGION" --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding "gs://$PDF_BUCKET" --member=allUsers \
  --role=roles/storage.objectViewer >/dev/null
printf '[{"origin": ["%s"], "method": ["GET", "HEAD"], "responseHeader": ["Content-Type", "Range"], "maxAgeSeconds": 3600}]' \
  "$WEB_ORIGIN" > $TMP/cors.json
gcloud storage buckets update "gs://$PDF_BUCKET" --cors-file=$TMP/cors.json >/dev/null

if [ -n "$GITHUB_REPO" ]; then
  say "Workload Identity Federation for GitHub Actions ($GITHUB_REPO), no JSON keys"
  exists gcloud iam workload-identity-pools describe github --location=global ||
    gcloud iam workload-identity-pools create github --location=global --display-name="GitHub Actions"
  exists gcloud iam workload-identity-pools providers describe filinglens --location=global --workload-identity-pool=github ||
    gcloud iam workload-identity-pools providers create-oidc filinglens --location=global \
      --workload-identity-pool=github --display-name="FilingLens repo" \
      --issuer-uri="https://token.actions.githubusercontent.com" \
      --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
      --attribute-condition="assertion.repository == '${GITHUB_REPO}'"
  gcloud iam service-accounts add-iam-policy-binding "$DEPLOY_SA" --role=roles/iam.workloadIdentityUser \
    --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}" >/dev/null
  WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/providers/filinglens"
  if command -v gh >/dev/null; then
    say "GitHub repository variables (not secrets: nothing here is sensitive)"
    gh variable set GCP_PROJECT_ID --repo "$GITHUB_REPO" --body "$GCP_PROJECT_ID"
    gh variable set GCP_REGION --repo "$GITHUB_REPO" --body "$GCP_REGION"
    gh variable set GCP_WIF_PROVIDER --repo "$GITHUB_REPO" --body "$WIF_PROVIDER"
    gh variable set GCP_DEPLOY_SA --repo "$GITHUB_REPO" --body "$DEPLOY_SA"
    gh variable set PDF_BUCKET --repo "$GITHUB_REPO" --body "$PDF_BUCKET"
    [ "$WEB_ORIGIN" != "*" ] && gh variable set WEB_ORIGIN --repo "$GITHUB_REPO" --body "$WEB_ORIGIN"
  else
    echo "Set these GitHub repo variables: GCP_PROJECT_ID=$GCP_PROJECT_ID GCP_REGION=$GCP_REGION"
    echo "  GCP_WIF_PROVIDER=$WIF_PROVIDER GCP_DEPLOY_SA=$DEPLOY_SA PDF_BUCKET=$PDF_BUCKET"
  fi
else
  echo "GITHUB_REPO not set: skipping Workload Identity Federation (re-run with GITHUB_REPO=owner/filinglens)."
fi

say "Done. Next: infra/gcp/budget.sh (billing alert), then infra/gcp/deploy.sh"
