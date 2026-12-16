#!/usr/bin/env bash
# End-to-end check of the real stack: FastAPI (FakeLLM) + the production Next.js build + Playwright.
# Assumes DATABASE_URL points at a migrated database with the fixture reports ingested (`make ingest-fixtures`).
# Starts its own servers on API_PORT/WEB_PORT and stops them on exit. Extra args go to `playwright test`.
set -euo pipefail

API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UV=(env -u VIRTUAL_ENV uv)
pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; }
trap cleanup EXIT

wait_for() {  # url, name
  for _ in $(seq 1 60); do curl -fs -o /dev/null "$1" && return 0; sleep 1; done
  echo "$2 did not start at $1" >&2; return 1
}

cd "$ROOT"
# The e2e suite asks many questions from one IP in a few seconds: lift the per-IP limit for this run only.
# A per-run PIPELINE_VERSION keys the answer cache, so runs are hermetic (no answers cached by an older build).
LLM_PROVIDER=fake RATE_LIMIT="1000/minute" CORS_ORIGINS="http://localhost:${WEB_PORT}" \
  PIPELINE_VERSION="e2e-$(date +%s)" \
  "${UV[@]}" run uvicorn backend.app.main:app --port "$API_PORT" --log-level warning &
pids+=($!)
wait_for "http://localhost:${API_PORT}/health" "API"

cd frontend
if [ "${SKIP_BUILD:-0}" != "1" ]; then
  NEXT_PUBLIC_API_URL="http://localhost:${API_PORT}" NEXT_TELEMETRY_DISABLED=1 npm run build >/dev/null
fi
NEXT_TELEMETRY_DISABLED=1 npx next start -p "$WEB_PORT" >/dev/null &
pids+=($!)
wait_for "http://localhost:${WEB_PORT}/" "web"

E2E_BASE_URL="http://localhost:${WEB_PORT}" npx playwright test "$@"
