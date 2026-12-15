"""In-process live metrics for `GET /metrics` (and the "live" block of `GET /evals/latest`).

Counters since process start plus a rolling window of recent answers. Per-instance and in memory: good enough
for one small Cloud Run instance; Langfuse holds the durable, per-trace view.
"""

from __future__ import annotations

import statistics
import threading
import time
from collections import Counter, deque
from typing import Any


class LiveMetrics:
    def __init__(self, window: int = 500) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.counters: Counter[str] = Counter()
        self.latencies: deque[float] = deque(maxlen=window)
        self.costs: deque[float] = deque(maxlen=window)
        self.verification: Counter[str] = Counter()
        self.refusals: Counter[str] = Counter()

    def record_answer(self, response: dict[str, Any], *, cached: bool) -> None:
        with self._lock:
            self.counters["answers"] += 1
            if cached:
                self.counters["cache_hits"] += 1
                return
            self.latencies.append(float(response.get("latency_ms") or 0))
            self.costs.append(float((response.get("usage") or {}).get("cost_usd", 0.0)))
            refusal = (response.get("refusal") or {}).get("kind")
            if refusal:
                self.refusals[refusal] += 1
            else:
                self.verification[(response.get("verification") or {}).get("status", "unknown")] += 1

    def record(self, event: str) -> None:
        with self._lock:
            self.counters[event] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            latencies = sorted(self.latencies)
            answered = sum(self.verification.values())

            def pct(q: float) -> float | None:
                if not latencies:
                    return None
                if len(latencies) == 1:
                    return latencies[0]
                return statistics.quantiles(latencies, n=100, method="inclusive")[int(q) - 1]

            return {
                "uptime_s": round(time.time() - self.started_at),
                "counters": dict(self.counters),
                "cache_hit_rate": round(self.counters["cache_hits"] / self.counters["answers"], 3)
                if self.counters["answers"]
                else None,
                "latency_ms": {"p50": pct(50), "p95": pct(95), "window": len(latencies)},
                "avg_cost_usd": round(sum(self.costs) / len(self.costs), 6) if self.costs else None,
                "verification": dict(self.verification),
                "verified_rate": round(self.verification["verified"] / answered, 3) if answered else None,
                "refusals": dict(self.refusals),
            }
