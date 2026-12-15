# Judge calibration

Two eval metrics use an LLM as the judge: **faithfulness** (are the answer's claims supported by the cited pages?)
and **explanation quality** (1–5 against a human reference). An LLM judge is only useful if it agrees with a
careful human, so before trusting those numbers we measure the agreement.

## Process (about 45 minutes)
1. Run a full eval with a real model, e.g. `python -m evals.run --suite india --pipeline agent`.
2. Sample 20 answers: `python -m evals.judge_agreement sample --run evals/results/<that run>.json --n 20`.
   This writes `evals/results/judge_grades.csv` with the judge's scores filled in.
3. Grade each row **without looking at the judge columns first** (cover them, or sort the sheet by id):
   - `human_faithful`: `1` if every claim in the answer is supported by its cited pages (open the PDF page from
     the UI or `GET /documents/{id}/pages/{n}`), else `0`.
   - `human_score` (explanation/text questions only), using the same rubric the judge sees
     (`backend/agent/prompts/judge_explanation.md`): 5 all key points, nothing wrong · 4 most key points, nothing
     wrong · 3 some key points or minor unsupported detail · 2 mostly misses or one factual error · 1 wrong/irrelevant.
4. Score: `python -m evals.judge_agreement score` writes `evals/results/judge_agreement.md`.

## Reading the result
- **Faithfulness agreement / Cohen's κ**: aim for agreement ≥ 0.85 and κ ≥ 0.6. Below that, look at the
  disagreements: if the judge accepts unsupported claims, tighten the prompt ("different year = not supported");
  if it rejects correct calculations, give it the calculator inputs (the runner already passes them).
- **Score within ±1 / weighted κ**: aim for within-1 ≥ 0.9 and weighted κ ≥ 0.6.
- Judge with a **different model family** than the one answering to reduce self-preference bias:
  `python -m evals.run --suite india --pipeline agent --judge-provider groq`.
- Re-calibrate whenever the judge prompt or judge model changes (bump the prompt's `version`).

## Why our own judge prompts instead of Ragas / DeepEval
Both libraries implement the same idea (split the answer into claims, check each against the context). We use
two small versioned prompts instead because: they run on the free Gemini/Groq tiers through our `LLMProvider`
abstraction (so they are cached, budgeted and testable offline with FakeLLM); they check claims against the **full
cited page**, not just retrieved chunks; and they add no heavy dependency tree to the eval image. Numeric claims
are additionally checked by the deterministic verifier, which needs no judge at all.
