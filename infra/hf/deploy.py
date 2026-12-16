"""Deploy the API to a Hugging Face Docker Space (free CPU, no card). Used by .github/workflows/deploy-hf.yml.

Reads everything from the environment (CI passes GitHub secrets/variables; locally: `set -a; . .env.production`):
  HF_TOKEN (write access)        required
  DATABASE_URL, READER_DATABASE_URL, GEMINI_API_KEY        required secrets → Space secrets
  GROQ_API_KEY, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY   optional secrets → Space secrets
  WEB_ORIGIN (the Vercel URL, for CORS), SEARCH_CORPORA, LLM_PROVIDER, HF_SPACE (default filinglens-api)
Steps: create the Space → set secrets/variables → upload the build context → wait for RUNNING → smoke test → warm cache.
Values are never printed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[2]
REQUIRED_SECRETS = ["DATABASE_URL", "READER_DATABASE_URL", "GEMINI_API_KEY"]
OPTIONAL_SECRETS = ["GROQ_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"]
SPACE_README = """---
title: FilingLens API
emoji: 🔎
colorFrom: green
colorTo: gray
sdk: docker
app_port: 8080
pinned: false
license: mit
short_description: Cited, verified answers from Indian annual reports (API)
---

Backend API for [FilingLens]({github}): an agentic research analyst for Indian annual reports.
Every number is verified against the page it cites. Health: `/health`; docs: `/docs`.
This Space is deployed automatically from GitHub; don't edit it here.
"""


def stage_build_context(dest: Path) -> None:
    """Copy exactly what infra/Dockerfile.api needs (no tests, data, docs or binaries)."""
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", ".DS_Store")
    shutil.copytree(ROOT / "backend", dest / "backend", ignore=ignore)
    shutil.copytree(ROOT / "evals" / "results", dest / "evals" / "results", ignore=ignore)
    (dest / "infra").mkdir()
    for f in ["entrypoint.sh", "download_models.py", "Dockerfile.api"]:
        shutil.copy2(ROOT / "infra" / f, dest / "infra" / f)
    shutil.copy2(ROOT / "infra" / "Dockerfile.api", dest / "Dockerfile")
    (dest / "data").mkdir()
    shutil.copy2(ROOT / "data" / "manifest.yaml", dest / "data" / "manifest.yaml")
    for f in ["pyproject.toml", "uv.lock", ".dockerignore"]:
        shutil.copy2(ROOT / f, dest / f)
    github = os.environ.get("GITHUB_URL", "https://github.com/piyushthakur-26/filinglens")
    (dest / "README.md").write_text(SPACE_README.format(github=github), encoding="utf-8")


def wait_until_running(api: HfApi, repo_id: str, timeout_s: int = 1800) -> None:
    """Wait for the rebuild triggered by the upload to finish and the app to start."""
    time.sleep(20)  # let the new build register
    start, last = time.monotonic(), ""
    while time.monotonic() - start < timeout_s:
        stage = str(api.get_space_runtime(repo_id).stage)
        if stage != last:
            print(f"  space: {stage} ({time.monotonic() - start:.0f}s)", flush=True)
            last = stage
        if stage in ("BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE"):
            sys.exit(
                f"Space failed: {stage}. See the logs at https://huggingface.co/spaces/{repo_id}?logs=container"
            )
        if stage == "RUNNING":
            return
        time.sleep(15)
    sys.exit("Timed out waiting for the Space to start.")


def health(url: str, attempts: int = 40) -> str:
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=20) as r:  # noqa: S310 - fixed https URL
                return r.read().decode()
        except Exception:  # cold start: retry
            time.sleep(10)
    sys.exit(f"{url}/health never answered")


def main() -> None:
    token = os.environ.get("HF_TOKEN") or sys.exit("HF_TOKEN is not set")
    missing = [k for k in REQUIRED_SECRETS if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing required secrets: {', '.join(missing)}")
    api = HfApi(token=token)
    owner = api.whoami()["name"]
    repo_id = f"{owner}/{os.environ.get('HF_SPACE', 'filinglens-api')}"
    print(f"Deploying to https://huggingface.co/spaces/{repo_id}")
    api.create_repo(repo_id, repo_type="space", space_sdk="docker", exist_ok=True, private=False)

    for key in REQUIRED_SECRETS + OPTIONAL_SECRETS:
        if os.environ.get(key):
            api.add_space_secret(repo_id, key, os.environ[key])
    pdf_dataset = f"{owner}/{os.environ.get('HF_PDF_DATASET', 'filinglens-reports')}"
    variables = {
        "LLM_PROVIDER": os.environ.get("LLM_PROVIDER") or "auto",
        "CORS_ORIGINS": os.environ.get("WEB_ORIGIN") or "http://localhost:3000",
        "SEARCH_CORPORA": os.environ.get("SEARCH_CORPORA") or "india,fixture",
        "TRUSTED_PROXY_HOPS": os.environ.get("TRUSTED_PROXY_HOPS") or "1",
        "PDF_BASE_URL": f"https://huggingface.co/datasets/{pdf_dataset}/resolve/main",
        "LOG_LEVEL": "INFO",
        # Free Gemini tiers get overloaded: try fast models first and give up on a slow one after 30 s.
        "GEMINI_MODEL": os.environ.get("GEMINI_MODEL")
        or "gemini-3.5-flash-lite,gemini-3.6-flash,gemini-3.5-flash",
        "LLM_TIMEOUT_S": os.environ.get("LLM_TIMEOUT_S") or "30",
    }
    for key, value in variables.items():
        api.add_space_variable(repo_id, key, value)
    print("  secrets and variables set:", ", ".join(k for k in REQUIRED_SECRETS + OPTIONAL_SECRETS
                                                     if os.environ.get(k)), "|", ", ".join(variables))  # fmt: skip

    sha = (
        os.environ.get("GITHUB_SHA")
        or subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607 - git from PATH, fixed arguments
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        ).stdout.strip()
    )
    with tempfile.TemporaryDirectory() as tmp:
        stage_build_context(Path(tmp))
        api.upload_folder(
            repo_id=repo_id,
            repo_type="space",
            folder_path=tmp,
            commit_message=f"Deploy {sha[:7]}",
            delete_patterns=["backend/**", "evals/**", "infra/**", "data/**"],
        )
    wait_until_running(api, repo_id)

    host = getattr(api.space_info(repo_id), "host", None) or (
        "https://" + repo_id.lower().replace("/", "-").replace("_", "-").replace(".", "-") + ".hf.space"
    )
    print(f"  health: {health(host)}")
    warm = [sys.executable, str(ROOT / "scripts" / "warm_cache.py"), "--api", host, "--pause", "7"]
    subprocess.run(warm, check=False)  # noqa: S603 - our own script, URL from the HF API
    print(f"API: {host}")
    if gh_out := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"api_url={host}\n")


if __name__ == "__main__":
    main()
