#!/usr/bin/env bash
# Billing budget with e-mail alerts at 50/90/100% (alerts go to the billing account's admins).
#   export GCP_PROJECT_ID=... ; infra/gcp/budget.sh [amount, default 500] [currency, default INR]
# The currency must match the billing account's currency. A budget alerts; it does not cap spending.
set -euo pipefail
cd "$(dirname "$0")/../.."
source infra/gcp/config.sh
AMOUNT="${1:-500}"; CURRENCY="${2:-INR}"
BILLING=$(gcloud billing projects describe "$GCP_PROJECT_ID" --format='value(billingAccountName)' | sed 's#billingAccounts/##')
[ -n "$BILLING" ] || { echo "Project has no billing account linked." >&2; exit 1; }
if gcloud billing budgets list --billing-account="$BILLING" --format='value(displayName)' | grep -qx "filinglens"; then
  echo "Budget 'filinglens' already exists."; exit 0
fi
gcloud billing budgets create --billing-account="$BILLING" --display-name="filinglens" \
  --budget-amount="${AMOUNT}${CURRENCY}" --filter-projects="projects/${GCP_PROJECT_ID}" \
  --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
echo "Budget created: ${AMOUNT} ${CURRENCY}/month with alerts at 50%, 90%, 100%."
