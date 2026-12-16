"""Upload data/raw/*.pdf to a public Hugging Face dataset repo, which the API's PDF viewer links to (PDF_BASE_URL).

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
    # Real reports from data/raw/ plus the generated fixture reports (fictional ACME/Globex demo companies).
    folders = [ROOT / "data" / "raw", ROOT / "data" / "fixtures"]
    pdfs = sorted(p for folder in folders for p in folder.glob("*.pdf"))
    if not pdfs:
        sys.exit("No PDFs in data/raw/ or data/fixtures/")
    api.create_repo(repo_id, repo_type="dataset", exist_ok=True, private=False)
    api.upload_file(
        path_or_fileobj=CARD.encode(), path_in_repo="README.md", repo_id=repo_id, repo_type="dataset"
    )
    for folder in folders:
        if any(folder.glob("*.pdf")):
            api.upload_folder(repo_id=repo_id, repo_type="dataset", folder_path=folder, allow_patterns=["*.pdf"],
                              commit_message=f"Upload reports from {folder.name}/")  # fmt: skip
    print(f"Uploaded {len(pdfs)} PDFs to https://huggingface.co/datasets/{repo_id}")


if __name__ == "__main__":
    main()
