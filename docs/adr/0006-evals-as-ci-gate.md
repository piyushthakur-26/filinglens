# 0006 — Evals as a CI gate, scored mostly by code

**Status:** accepted · 2026-12-16

## Context
A RAG system can silently get worse when a prompt, chunker or retrieval weight changes. "It looked fine in the demo"
is not evidence. The evals must run on every PR, without API keys, and still catch real regressions.

## Decision
- **Three suites, one schema** (`evals/datasets/schema.md`): `smoke` (17 questions over generated fixture reports,
  CI), `india` (human-reviewed questions over real Indian annual reports), `financebench` (converted from the public
  FinanceBench sample for the 10-Ks we ingest; CC-BY-NC, never committed).
- **Code-scored first**: numeric accuracy (±1%, unit-normalised), citation precision, retrieval Hit@5/MRR, refusal
  accuracy, "confidently wrong" rate, latency p50/p95, cost/query. These are deterministic and cannot be gamed by a
  persuasive answer. **LLM-as-judge** only where code cannot judge: faithfulness of text claims to the cited pages,
  and explanation quality (1–5 rubric). Judge prompts are versioned files; a calibration process
  (`evals/judge_calibration.md`) measures judge-vs-human agreement; a different model family can judge
  (`--judge-provider groq`).
- **Golden data is human-verified**: `build_golden.py` drafts candidates (lookups/calculations/comparisons from the
  `financials` table, explanations from random pages via the LLM, refusal templates); `review.py` is the only way into
  the golden file.
- **Ablation built in**: `--ablation` runs naive RAG → + hybrid → + reranker → + agent loop → + SQL tool → + verifier
  with identical questions. `--hallucinate R` injects wrong numbers so the verifier's contribution is measurable
  offline.
- **CI gate**: `evals.yml` runs the smoke suite with FakeLLM on every PR and fails if any gated metric drops more than
  5 points below the committed baseline (`evals/results/baseline_smoke_agent_full.json`). Full suites run by
  `workflow_dispatch` with repository secrets; LLM responses are cached on disk so re-runs are free and reproducible.

## Consequences
- Smoke scores measure the *pipeline* (retrieval, SQL tool, calculator, verifier, guardrails), not LLM quality; the
  scorecard says so. Real-model numbers come from the India/FinanceBench runs.
- Updating the baseline is an explicit, reviewable commit (`--update-baseline`), so "make the gate pass" cannot
  happen silently.
- Faithfulness via our own two prompts rather than Ragas/DeepEval: same claim-decomposition idea, but it runs through
  our provider abstraction (free tiers, cache, FakeLLM in tests) and checks claims against the full cited page.
