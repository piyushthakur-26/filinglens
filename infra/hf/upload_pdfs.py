"""Mirror data/raw/*.pdf to a public Hugging Face dataset repo, which the API's PDF viewer links to (PDF_BASE_URL).

Usage: HF_TOKEN=... python infra/hf/upload_pdfs.py   (or after `set -a; . .env.production`)
Annual reports are public documents published by the companies themselves.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[2]
CARD = """---
license: other
pretty_name: FilingLens annual reports
tags: [finance, india, annual-reports]
---
Annual-report PDFs used by [FilingLens](https://github.com/piyushthakur-26/filinglens). Each report belongs to the
company that published it and is mirrored here only so the app can show the cited page.
"""


def main() -> None:
    api = HfApi(token=os.environ.get("HF_TOKEN") or None)
    owner = api.whoami()["name"]
    repo_id = f"{owner}/{os.environ.get('HF_PDF_DATASET', 'filinglens-reports')}"
    # Mirror data/raw/ exactly: the served corpus is the real reports, so PDFs no longer there (e.g. the old
    # fictional ACME/Globex fixtures) are removed from the dataset in the same commit.
    folder = ROOT / "data" / "raw"
    pdfs = sorted(folder.glob("*.pdf"))
    if not pdfs:
        sys.exit("No PDFs in data/raw/")
    api.create_repo(repo_id, repo_type="dataset", exist_ok=True, private=False)
    api.upload_file(
        path_or_fileobj=CARD.encode(), path_in_repo="README.md", repo_id=repo_id, repo_type="dataset"
    )
    api.upload_folder(repo_id=repo_id, repo_type="dataset", folder_path=folder, allow_patterns=["*.pdf"],
                      delete_patterns=["*.pdf"], commit_message="Sync annual reports from data/raw/")  # fmt: skip
    print(f"Uploaded {len(pdfs)} PDFs to https://huggingface.co/datasets/{repo_id}")


if __name__ == "__main__":
    main()
