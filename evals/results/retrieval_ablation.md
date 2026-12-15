# Retrieval ablation — `smoke` suite

2026-12-15 · 15 questions with gold pages · embedder `hash-v1-384` · reranker `overlap` · page-level metrics

| Configuration | Hit@5 | MRR@10 | Hit@5 calculation | Hit@5 comparison | Hit@5 explanation | Hit@5 lookup |
|---|---|---|---|---|---|---|
| keyword (FTS) | 0.93 | 0.66 | 1.00 | 0.50 | 1.00 | 1.00 |
| vector | 0.73 | 0.38 | 0.50 | 1.00 | 1.00 | 0.71 |
| hybrid (RRF) | 0.93 | 0.50 | 1.00 | 0.50 | 1.00 | 1.00 |
| hybrid + rerank | 1.00 | 0.83 | 1.00 | 1.00 | 1.00 | 1.00 |
| hybrid + rerank + filters | 1.00 | 0.84 | 1.00 | 1.00 | 1.00 | 1.00 |

Queries are the raw question text. The last row adds the company/year filters the agent extracts.
On the `smoke` suite the embedder is the deterministic *hash* embedder used in CI (lexical), so these
numbers are a regression signal; real-model numbers come from the `india` suite with `EMBEDDER=fastembed`.
