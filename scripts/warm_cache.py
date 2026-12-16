"""Warm the answer cache after a deploy: ask every example question once so the demo starts instant and free.

Usage: python scripts/warm_cache.py [--api https://api.example.run.app] [--extra "question" ...]
Only first-turn, non-refused answers are cached by the API, so guardrail examples simply pass through.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from typing import Any


def _call(url: str, payload: dict[str, Any] | None = None, timeout: float = 120) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(  # noqa: S310 - URL comes from the operator's CLI flag
        url, data=data, headers={"content-type": "application/json"}, method="POST" if data else "GET"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read())


def warm(api: str, extra: list[str], pause: float) -> int:
    """Ask each example (plus extras); return the number of failures."""
    api = api.rstrip("/")
    questions = [e["question"] for e in _call(f"{api}/examples")] + extra
    failures = 0
    for q in questions:
        start = time.perf_counter()
        try:
            out = _call(f"{api}/ask?stream=false", {"question": q})
            status = (
                "cached"
                if out.get("cached")
                else (out.get("refusal") or {}).get("kind") or out["verification"]["status"]
            )
            print(f"{time.perf_counter() - start:5.1f}s  {status:<14} {q}")
        except Exception as exc:  # report and keep going: one bad question shouldn't stop the warm-up
            failures += 1
            print(f"  FAIL  {q}: {exc}", file=sys.stderr)
        time.sleep(pause)
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--extra", action="append", default=[], help="Additional question (repeatable)")
    parser.add_argument("--pause", type=float, default=7.0, help="Seconds between questions (rate limit)")
    args = parser.parse_args()
    sys.exit(1 if warm(args.api, args.extra, args.pause) else 0)


if __name__ == "__main__":
    main()
