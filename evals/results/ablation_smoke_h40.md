# Ablation — smoke

_2026-12-16 · LLM: fake-heuristic-v1+hallucinate40% · embedder: hash-v1-384 · 17 questions_

| Run | n | Accuracy | Numeric ±1% | Confidently wrong ↓ | Refusal acc. | Citation prec. | Hit@5 | MRR | Faithfulness | Expl. (1–5) | p50 / p95 latency | Cost / query |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Naive RAG (vector top-6, one LLM call) | 17 | 11.8% | 15.4% | 80.0% | 82.3% | 28.6% | 73.3% | 0.35 | 93.8% | 1.00 | 0.0s / 0.0s | $0.0000 |
| + hybrid search (vector + FTS, RRF) | 17 | 11.8% | 15.4% | 80.0% | 82.3% | 28.6% | 93.3% | 0.50 | 100.0% | 1.00 | 0.0s / 0.0s | $0.0000 |
| + reranker | 17 | 29.4% | 30.8% | 66.7% | 88.2% | 78.6% | 100.0% | 0.83 | 80.0% | 1.00 | 0.0s / 0.0s | $0.0000 |
| + agent loop (plan, filters, grade, rewrite) | 17 | 47.1% | 30.8% | 53.3% | 94.1% | 78.6% | 100.0% | 0.97 | 71.4% | 5.00 | 0.0s / 0.0s | $0.0000 |
| + SQL tool + calculator | 17 | 88.2% | 84.6% | 13.3% | 100.0% | 100.0% | 100.0% | 1.00 | 86.7% | 5.00 | 0.0s / 0.0s | $0.0000 |
| + verifier & repair (FilingLens) | 17 | 88.2% | 84.6% | 0.0% | 88.2% | 100.0% | 100.0% | 1.00 | 100.0% | 5.00 | 0.0s / 0.0s | $0.0000 |
