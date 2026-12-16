"""Copy .env.production into GitHub Actions secrets without printing any value.

Also derives READER_DATABASE_URL (the read-only role) from DATABASE_URL + READER_DB_PASSWORD when left empty.
Usage: python scripts/push_secrets.py [--file .env.production] [--repo owner/name] [--check]
  --check: only report which keys are filled in (names only).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

REQUIRED = ["RENDER_API_KEY", "DATABASE_URL", "READER_DB_PASSWORD", "GEMINI_API_KEY"]


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip("'\"")
        if value:
            values[key.strip()] = value
    return values


def reader_url(database_url: str, password: str) -> str:
    """Same host/db/options as the owner URL, but as the filinglens_reader role."""
    parts = urlsplit(database_url)
    host = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit(parts._replace(netloc=f"filinglens_reader:{quote(password, safe='')}@{host}"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, default=Path(".env.production"))
    parser.add_argument("--repo", default="piyushthakur-26/filinglens")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    env = read_env(args.file)
    if "-pooler." in env.get("DATABASE_URL", ""):
        # Neon's direct endpoint is the pooled host without "-pooler" (no PgBouncer: safest for psycopg).
        env["DATABASE_URL"] = env["DATABASE_URL"].replace("-pooler.", ".", 1)
        print("note: using Neon's direct endpoint (removed '-pooler' from the host)")
    if env.get("DATABASE_URL") and env.get("READER_DB_PASSWORD") and not env.get("READER_DATABASE_URL"):
        env["READER_DATABASE_URL"] = reader_url(env["DATABASE_URL"], env["READER_DB_PASSWORD"])
    problems = [k for k in REQUIRED if k not in env]
    if env.get("DATABASE_URL") and not env["DATABASE_URL"].startswith(("postgresql://", "postgres://")):
        problems.append("DATABASE_URL (should start with postgresql://)")
    print("filled in:", ", ".join(sorted(env)) or "nothing yet")
    if problems:
        sys.exit("missing or wrong: " + ", ".join(problems))
    if args.check:
        print("OK: all required values present")
        return
    for key, value in env.items():
        subprocess.run(  # noqa: S603 - gh with fixed arguments; the value goes through stdin, not argv
            ["gh", "secret", "set", key, "--repo", args.repo],  # noqa: S607
            input=value,
            text=True,
            check=True,
            capture_output=True,
        )
        print(f"  set {key}")
    print(f"Done: {len(env)} secrets in https://github.com/{args.repo}/settings/secrets/actions")


if __name__ == "__main__":
    main()
