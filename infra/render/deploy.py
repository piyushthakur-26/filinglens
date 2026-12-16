"""Deploy the API to a free Render web service (no card). Used by .github/workflows/deploy-render.yml.

Reads everything from the environment (CI passes GitHub secrets/variables; locally: source .env.production):
  RENDER_API_KEY                                           required (Render → Account settings → API keys)
  DATABASE_URL, READER_DATABASE_URL, GEMINI_API_KEY        required → Render environment variables
  GROQ_API_KEY, LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY   optional → Render environment variables
  WEB_ORIGIN (the Vercel URL, for CORS), SEARCH_CORPORA, LLM_PROVIDER, RENDER_SERVICE (default filinglens-api)
Steps: find or create the service → replace its environment → deploy this commit → wait until live →
smoke test → warm the answer cache. Render builds infra/Dockerfile.api from the public GitHub repo.
Values are never printed. The environment is replaced on every deploy: manage it here, not in the dashboard.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
API = "https://api.render.com/v1"
REQUIRED = ["DATABASE_URL", "READER_DATABASE_URL", "GEMINI_API_KEY"]
OPTIONAL = ["GROQ_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"]
FAILED = {"build_failed", "update_failed", "canceled", "pre_deploy_failed", "deactivated"}


def call(method: str, path: str, body: Any = None) -> Any:
    """Call the Render REST API; exits with Render's message (never our values) on an error."""
    req = urllib.request.Request(  # noqa: S310 - fixed https base URL
        f"{API}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['RENDER_API_KEY']}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "filinglens-deploy",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            raw = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        if e.code == 402:
            sys.exit(f"Render says a payment method is needed for this request (402): {detail}")
        sys.exit(f"Render API {method} {path} failed: HTTP {e.code} {detail}")
    return json.loads(raw) if raw else None


def environment() -> list[dict[str, str]]:
    """The service's full environment: secrets from our env plus fixed production settings."""
    pdf_dataset = os.environ.get("HF_PDF_DATASET") or "pyushhx/filinglens-reports"
    settings = {
        "LLM_PROVIDER": os.environ.get("LLM_PROVIDER") or "auto",
        "CORS_ORIGINS": os.environ.get("WEB_ORIGIN") or "http://localhost:3000",
        "SEARCH_CORPORA": os.environ.get("SEARCH_CORPORA") or "india",
        # Render's chain is Cloudflare → Render proxy → app, and X-Forwarded-For arrives as
        # "<client-supplied…>, <real client>, <Cloudflare>, <Render internal>". The real client is 3rd from the
        # right; entries further left are spoofable and ignored. Verified live from the rate limiter's log
        # key: 1 = Render internal IP, 2 = Cloudflare IP, 3 = the caller.
        "TRUSTED_PROXY_HOPS": os.environ.get("TRUSTED_PROXY_HOPS") or "3",
        "PDF_BASE_URL": f"https://huggingface.co/datasets/{pdf_dataset}/resolve/main",
        "LOG_LEVEL": "INFO",
        # Free Gemini tiers get overloaded: try fast models first and give up on a slow one after 30 s.
        "GEMINI_MODEL": os.environ.get("GEMINI_MODEL")
        or "gemini-3.5-flash-lite,gemini-3.6-flash,gemini-3.5-flash",
        "LLM_TIMEOUT_S": os.environ.get("LLM_TIMEOUT_S") or "30",
        # 512 MB instance: one ONNX thread keeps the embedder + cross-encoder at ~335 MB peak (vs ~560 MB).
        "ONNX_THREADS": "1",
        "MALLOC_ARENA_MAX": "2",
        "WEB_CONCURRENCY": "1",
        "RUN_MIGRATIONS": "false",  # the workflow migrates Neon before deploying
    }
    secrets = {k: os.environ[k] for k in REQUIRED + OPTIONAL if os.environ.get(k)}
    return [{"key": k, "value": v} for k, v in {**settings, **secrets}.items()]


def find_service(owner_id: str, name: str) -> dict[str, Any] | None:
    query = urllib.parse.urlencode({"name": name, "ownerId": owner_id, "limit": 100})
    for item in call("GET", f"/services?{query}") or []:
        if item["service"]["name"] == name:
            return dict(item["service"])
    return None


def wait_for_deploy(service_id: str, deploy_id: str, timeout_s: int = 2700) -> None:
    start, last = time.monotonic(), ""
    while time.monotonic() - start < timeout_s:
        status = call("GET", f"/services/{service_id}/deploys/{deploy_id}")["status"]
        if status != last:
            print(f"  deploy: {status} ({time.monotonic() - start:.0f}s)", flush=True)
            last = status
        if status == "live":
            return
        if status in FAILED:
            sys.exit(f"Deploy {deploy_id} ended as {status}; see the logs in the Render dashboard.")
        time.sleep(20)
    sys.exit("Timed out waiting for the deploy.")


def health(url: str, attempts: int = 30) -> str:
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=60) as r:  # noqa: S310 - Render's https URL
                return r.read().decode()
        except Exception:  # cold start: retry
            time.sleep(10)
    sys.exit(f"{url}/health never answered")


def main() -> None:
    if not os.environ.get("RENDER_API_KEY"):
        sys.exit("RENDER_API_KEY is not set")
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing required secrets: {', '.join(missing)}")
    name = os.environ.get("RENDER_SERVICE") or "filinglens-api"
    repo = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY') or 'piyushthakur-26/filinglens'}"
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

    owners = call("GET", "/owners?limit=20") or []
    if not owners:
        sys.exit("This API key can't see any Render workspace.")
    owner_id = os.environ.get("RENDER_OWNER_ID") or owners[0]["owner"]["id"]
    env = environment()
    print(f"Deploying {repo}@{sha[:7]} to Render service {name!r}; env: {', '.join(e['key'] for e in env)}")

    service = find_service(owner_id, name)
    if service is None:
        created = call(
            "POST",
            "/services",
            {
                "type": "web_service",
                "name": name,
                "ownerId": owner_id,
                "repo": repo,
                "branch": "main",
                "autoDeployTrigger": "off",  # deploys come from this workflow, after CI passes
                "envVars": env,
                "serviceDetails": {
                    "runtime": "docker",
                    "plan": "free",
                    "region": os.environ.get("RENDER_REGION") or "singapore",  # next to Neon (Singapore)
                    "healthCheckPath": "/livez",  # no DB query: Neon can still scale to zero
                    "envSpecificDetails": {"dockerfilePath": "./infra/Dockerfile.api", "dockerContext": "."},
                },
            },
        )
        service, deploy_id = created["service"], created["deployId"]
        print(f"  created service {service['id']}")
    else:
        call("PUT", f"/services/{service['id']}/env-vars", env)
        call("PATCH", f"/services/{service['id']}", {"serviceDetails": {"healthCheckPath": "/livez"}})
        deploy = call(
            "POST", f"/services/{service['id']}/deploys", {"commitId": sha, "clearCache": "do_not_clear"}
        )
        if not deploy:  # 202: another deploy is running; wait for the newest one
            deploy = call("GET", f"/services/{service['id']}/deploys?limit=1")[0]["deploy"]
        deploy_id = deploy["id"]
    wait_for_deploy(service["id"], deploy_id)

    url = service["serviceDetails"]["url"].rstrip("/")
    print(f"  health: {health(url)}")
    warm = [sys.executable, str(ROOT / "scripts" / "warm_cache.py"), "--api", url, "--pause", "7"]
    subprocess.run(warm, check=False)  # noqa: S603 - our own script, URL from the Render API
    print(f"API: {url}")
    if gh_out := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"api_url={url}\n")


if __name__ == "__main__":
    main()
