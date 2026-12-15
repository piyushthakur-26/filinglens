# Retrieval ablation — `smoke` suite

2026-12-15 · 15 questions with gold pages · embedder `fastembed:BAAI/bge-small-en-v1.5` · reranker `cross-encoder:Xenova/ms-marco-MiniLM-L-6-v2` · page-level metrics

| Configuration | Hit@5 | MRR@10 | Hit@5 calculation | Hit@5 comparison | Hit@5 explanation | Hit@5 lookup |
|---|---|---|---|---|---|---|
| keyword (FTS) | 0.93 | 0.66 | 1.00 | 0.50 | 1.00 | 1.00 |
| vector | 0.93 | 0.80 | 1.00 | 1.00 | 1.00 | 0.86 |
| hybrid (RRF) | 0.93 | 0.81 | 1.00 | 1.00 | 1.00 | 0.86 |
| hybrid + rerank | 0.93 | 0.69 | 1.00 | 1.00 | 1.00 | 0.86 |
| hybrid + rerank + filters | 0.93 | 0.69 | 1.00 | 1.00 | 1.00 | 0.86 |

Queries are the raw question text. The last row adds the company/year filters the agent extracts.
Embedder and reranker here are the real ONNX models (bge-small, MS-MARCO MiniLM cross-encoder).
