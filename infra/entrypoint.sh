#!/bin/sh
# Serve entrypoint. Migrations run only when RUN_MIGRATIONS=true (a one-off job or local compose),
# never implicitly on every instance start.
set -eu
# `migrate`: apply migrations and exit (Cloud Run job `filinglens-migrate`, run by the deploy workflow).
if [ "${1:-}" = "migrate" ]; then
  exec python -m alembic -c backend/db/alembic.ini upgrade head
fi
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  python -m alembic -c backend/db/alembic.ini upgrade head
fi
# The host (Render / Cloud Run) terminates TLS in front of us: trust its X-Forwarded-* headers. One worker per small instance;
# scale with instances, not processes (the models are loaded per process).
exec uvicorn backend.app.main:app --host 0.0.0.0 --port "${PORT:-8080}" \
  --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 20 --no-server-header
