"""Download the FinanceBench open-source sample (150 questions) and the PDFs it references.

    python scripts/download_financebench.py                 # all 84 referenced docs (~300 MB)
    python scripts/download_financebench.py --limit-docs 5  # a small subset for a quick run
    python scripts/download_financebench.py --from-local references/financebench   # copy from a local clone

Writes to data/financebench/ (git-ignored): questions.jsonl, documents.jsonl, pdfs/, manifest.yaml.
FinanceBench (https://github.com/patronus-ai/financebench) is licensed CC-BY-NC-4.0: non-commercial use, credit
Patronus AI. We do not redistribute it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import Counter
from pathlib import Path

import httpx
import yaml

RAW = "https://raw.githubusercontent.com/patronus-ai/financebench/main"
OUT = Path("data/financebench")


def _fetch(client: httpx.Client, url: str, dest: Path) -> None:
    with client.stream("GET", url, follow_redirects=True) as resp:
        resp.raise_for_status()
        with dest.open("wb") as fh:
            for block in resp.iter_bytes():
                fh.write(block)


def ticker_for(company: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "", company.upper())[:16] or "UNKNOWN"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--limit-docs", type=int, default=0, help="Only the N docs with the most questions")
    parser.add_argument("--from-local", type=Path, help="Path to a local clone of the financebench repo")
    args = parser.parse_args()

    (OUT / "pdfs").mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120) as client:
        for name, dest in (("financebench_open_source.jsonl", "questions.jsonl"),
                           ("financebench_document_information.jsonl", "documents.jsonl")):  # fmt: skip
            if args.from_local:
                shutil.copy(args.from_local / "data" / name, OUT / dest)
            else:
                _fetch(client, f"{RAW}/data/{name}", OUT / dest)

        questions = [json.loads(line) for line in (OUT / "questions.jsonl").read_text().splitlines() if line]
        docs = {d["doc_name"]: d for d in map(json.loads, (OUT / "documents.jsonl").read_text().splitlines())}
        counts = Counter(q["doc_name"] for q in questions)
        wanted = [name for name, _ in counts.most_common(args.limit_docs or None)]

        reports, companies = [], {}
        for i, doc_name in enumerate(wanted, start=1):
            dest = OUT / "pdfs" / f"{doc_name}.pdf"
            if not dest.exists():
                if args.from_local:
                    shutil.copy(args.from_local / "pdfs" / f"{doc_name}.pdf", dest)
                else:
                    _fetch(client, f"{RAW}/pdfs/{doc_name}.pdf", dest)
            info = docs.get(doc_name, {})
            company = info.get("company") or doc_name.split("_")[0]
            ticker = ticker_for(company)
            companies[ticker] = {
                "ticker": ticker,
                "name": company,
                "aliases": [company],
                "sector": info.get("gics_sector"),
            }
            reports.append(
                {"company": company, "ticker": ticker, "fiscal_year": int(info.get("doc_period") or 0),
                 "doc_type": str(info.get("doc_type", "10k")).lower(), "file": f"{doc_name}.pdf",
                 "source_url": info.get("doc_link"), "title": doc_name}
            )  # fmt: skip
            print(f"[{i}/{len(wanted)}] {doc_name}")

    manifest = {"corpus": "financebench", "companies": list(companies.values()), "reports": reports}
    (OUT / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    covered = sum(counts[d] for d in wanted)
    print(f"{len(wanted)} docs, covering {covered}/{len(questions)} questions -> {OUT}/manifest.yaml")


if __name__ == "__main__":
    main()
