# FilingLens developer commands. Run `make help` for the list.
SHELL := /bin/bash
UV := env -u VIRTUAL_ENV uv
PY := $(UV) run python
PG_BIN ?= $(shell brew --prefix postgresql@18 2>/dev/null)/bin
PGDATA_DIR := .pgdata/data
SITE ?= https://filinglens-gamma.vercel.app
HAS_DOCKER := $(shell command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 && echo yes)

.DEFAULT_GOAL := help
.PHONY: help setup db db-local db-stop migrate fixtures ingest ingest-fixtures test test-unit cov lint fmt typecheck \
        eval-smoke eval-full ablation golden review dev api web e2e screenshots walkthrough mcp docker-build clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

setup: ## Install Python + frontend dependencies and git hooks
	$(UV) sync
	@[ -f .env ] || cp .env.example .env
	-$(UV) run pre-commit install
	@if [ -d frontend ] && [ -f frontend/package.json ]; then cd frontend && npm install; fi

db: ## Start Postgres+pgvector (docker compose, or a project-local cluster if Docker is missing) and migrate
ifeq ($(HAS_DOCKER),yes)
	docker compose up -d db
	@until docker compose exec -T db pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
else
	@echo "Docker not available -> using project-local Postgres cluster (see docs/lessons.md)"
	$(MAKE) db-local
endif
	$(MAKE) migrate

db-local: ## Start a project-local Postgres 18 + pgvector cluster on port 5433 (no Docker)
	@[ -d $(PGDATA_DIR) ] || $(PG_BIN)/initdb -D $(PGDATA_DIR) -U postgres --auth=trust -E UTF8 >/dev/null
	@$(PG_BIN)/pg_ctl -D $(PGDATA_DIR) status >/dev/null 2>&1 || \
		$(PG_BIN)/pg_ctl -D $(PGDATA_DIR) -o "-p 5433 -k /tmp" -l .pgdata/pg.log start
	@sleep 1; $(PG_BIN)/psql -h localhost -p 5433 -U postgres -tc "select 1 from pg_database where datname='filinglens'" | grep -q 1 || \
		$(PG_BIN)/createdb -h localhost -p 5433 -U postgres filinglens

db-stop: ## Stop the project-local Postgres cluster
	-$(PG_BIN)/pg_ctl -D $(PGDATA_DIR) stop

migrate: ## Apply Alembic migrations to DATABASE_URL
	$(UV) run alembic -c backend/db/alembic.ini upgrade head

fixtures: ## Generate the fake ACME/Globex annual-report PDFs used by tests and the smoke eval
	$(PY) scripts/make_fixture_pdfs.py --out data/fixtures

ingest-fixtures: fixtures ## Ingest the fixture PDFs (works offline with EMBEDDER=hash)
	$(PY) -m backend.ingestion.cli --manifest data/fixtures/manifest.yaml --pdf-dir data/fixtures

ingest: ## Ingest real PDFs listed in data/manifest.yaml that exist in data/raw/ (falls back to fixtures)
	@if ls data/raw/*.pdf >/dev/null 2>&1; then \
		$(PY) -m backend.ingestion.cli --manifest data/manifest.yaml --pdf-dir data/raw; \
	else echo "No PDFs in data/raw/ yet -> ingesting fixtures"; $(MAKE) ingest-fixtures; fi

test: ## Run all tests (integration tests need `make db`)
	$(UV) run pytest

test-unit: ## Run unit tests only (no database)
	$(UV) run pytest backend/tests/unit

cov: ## Tests with coverage report
	$(UV) run pytest --cov=backend --cov-report=term-missing

lint: ## Ruff lint + format check + mypy
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy

fmt: ## Auto-format
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

typecheck: ## mypy (strict) on backend/
	$(UV) run mypy

eval-smoke: ## Smoke eval on fixtures with the offline FakeLLM (what CI runs; fails on >5-pt regressions)
	$(PY) -m evals.run --suite smoke --pipeline agent --gate

eval-full: ## Full India + FinanceBench evals (needs API keys + ingested real reports)
	$(PY) -m evals.run --suite india --pipeline agent --judge-provider groq --sleep 2
	$(PY) -m evals.run --suite india --pipeline baseline --judge-provider groq --sleep 2
	$(PY) -m evals.financebench && $(PY) -m evals.run --suite financebench --pipeline agent --sleep 2

ablation: ## Retrieval ablation + pipeline ablation (naive RAG -> full agent), clean and with injected hallucinations
	$(PY) -m evals.retrieval_ablation --suite smoke
	$(PY) -m evals.run --suite smoke --ablation --quiet
	$(PY) -m evals.run --suite smoke --ablation --hallucinate 0.4 --quiet

golden: ## Draft candidate golden questions from the India corpus (then: make review)
	$(PY) -m evals.build_golden --corpus india

review: ## Accept / edit / reject candidate golden questions
	$(PY) -m evals.review --show-page

api: ## Run the FastAPI backend with reload
	$(UV) run uvicorn backend.app.main:app --reload --port $${PORT:-8000}

web: ## Run the Next.js frontend
	cd frontend && npm run dev

dev: ## Full local stack (docker compose if available, else api + web as local processes)
ifeq ($(HAS_DOCKER),yes)
	docker compose up --build
else
	$(MAKE) db
	@trap 'kill 0' EXIT; $(MAKE) api & $(MAKE) web & wait
endif

e2e: ## Playwright e2e (starts API + production web build itself; needs `make ingest-fixtures`)
	scripts/e2e.sh --project=desktop

screenshots: ## Regenerate docs/screenshots/*.png + demo.gif from a site serving the real corpus (SITE=…)
	cd frontend && E2E_BASE_URL=$(SITE) npx playwright test --project=screenshots screenshots demo
	$(PY) scripts/make_demo_gif.py

walkthrough: ## Record docs/screenshots/filinglens-walkthrough.mp4 from a site serving the real corpus (SITE=…)
	cd frontend && E2E_BASE_URL=$(SITE) npx playwright test --project=screenshots walkthrough
	$(UV) run --with imageio-ffmpeg python scripts/make_walkthrough_video.py

mcp: ## Run the MCP server over stdio
	$(PY) -m backend.mcp_server

docker-build: ## Build the serve and web images
	docker build -f infra/Dockerfile.api --target serve -t filinglens-api .
	docker build -f frontend/Dockerfile -t filinglens-web frontend

clean: ## Remove caches
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage
