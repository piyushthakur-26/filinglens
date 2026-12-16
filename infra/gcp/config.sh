# Shared settings for the GCP scripts. Override any of these in your shell before running a script.
# Nothing secret lives here.
: "${GCP_PROJECT_ID:?set GCP_PROJECT_ID (e.g. export GCP_PROJECT_ID=filinglens-123456)}"
: "${GCP_REGION:=asia-south1}"                      # Mumbai; pick the region closest to your Neon database
: "${GITHUB_REPO:=}"                                 # owner/filinglens (needed for Workload Identity Federation)
: "${SERVICE:=filinglens-api}"
: "${AR_REPO:=filinglens}"
: "${PDF_BUCKET:=${GCP_PROJECT_ID}-filinglens-reports}"
: "${RUN_SA_NAME:=filinglens-run}"
: "${DEPLOY_SA_NAME:=filinglens-deploy}"
RUN_SA="${RUN_SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
DEPLOY_SA="${DEPLOY_SA_NAME}@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
IMAGE_BASE="${GCP_REGION}-docker.pkg.dev/${GCP_PROJECT_ID}/${AR_REPO}/api"
# Secret Manager secret names (values are added interactively by setup.sh, never passed on the command line).
SECRETS=(database-url reader-database-url reader-db-password gemini-api-key groq-api-key langfuse-public-key langfuse-secret-key)
export GCP_PROJECT_ID GCP_REGION GITHUB_REPO SERVICE AR_REPO PDF_BUCKET RUN_SA DEPLOY_SA IMAGE_BASE
