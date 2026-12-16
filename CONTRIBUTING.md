# Contributing to FilingLens

Thanks for helping! FilingLens has one non-negotiable rule: **a wrong number is worse than no answer.** Changes are
judged first on whether they keep answers verifiable.

## Set up
```bash
make setup && make db && make ingest-fixtures   # works offline: FakeLLM + fixture reports, no API keys
make test                                         # unit + integration (real Postgres)
```
Use `env -u VIRTUAL_ENV uv run …` if your shell exports another virtualenv.

## Before you open a pull request
- `make lint` (ruff + mypy strict) and `make test` pass; coverage on `backend/` stays ≥ 80%.
- `make eval-smoke` passes. CI fails a PR that drops accuracy, citation precision, Hit@5, refusal accuracy or
  faithfulness by more than 5 points against `evals/results/baseline_smoke_agent_full.json`. If a drop is
  intended, explain why and update the baseline in the same PR (`--update-baseline`).
- Frontend: `npm run lint && npm run typecheck && npm run build` in `frontend/`, and `make e2e` for UI flows.
- If the answer format changes, bump `PIPELINE_VERSION` (it keys the answer cache).

## Conventions
- **Conventional commits**: `feat:`, `fix:`, `test:`, `docs:`, `chore:`, `refactor:`.
- **Prompts** live in `backend/agent/prompts/*.md` with versioned front-matter, never inline in code. Add a
  `FakeLLM` handler for any new prompt so tests stay deterministic.
- **LLM access** only through `backend/llm` (`LLMProvider`). The LLM never does arithmetic (calculator tool) and
  never writes SQL (allow-listed `query_financials`).
- **Design decisions** go in `docs/adr/NNNN-title.md`. **Problems you hit and fixed** go in `docs/lessons.md`.
- Type hints and docstrings on public functions; ruff line length 110.

## Data
Never commit report PDFs (`data/raw/`), `.env`, or anything from `references/`. Annual reports are downloaded by
hand from company/NSE websites. Don't add scrapers.
