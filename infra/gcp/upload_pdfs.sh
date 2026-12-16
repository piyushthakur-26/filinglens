#!/usr/bin/env bash
# Upload the report PDFs for the in-app viewer: data/raw/*.pdf → gs://$PDF_BUCKET (served via PDF_BASE_URL).
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
shopt -s nullglob
files=(data/raw/*.pdf)
[ ${#files[@]} -gt 0 ] || { echo "No PDFs in data/raw/"; exit 1; }
gcloud storage cp --content-type=application/pdf --cache-control="public, max-age=86400" "${files[@]}" "gs://$PDF_BUCKET/"
echo "Uploaded ${#files[@]} PDFs to gs://$PDF_BUCKET"
