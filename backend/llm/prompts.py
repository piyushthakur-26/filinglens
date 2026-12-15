"""Versioned prompt files.

Prompts live in `backend/agent/prompts/<id>.md`:

    ---
    id: understand
    version: 2
    description: ...
    ---
    ## system
    You are ...
    ## user
    Question: {{ question }}

Keeping prompts as files (not inline strings) makes them reviewable in diffs, versioned, and loggable by id+version.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined

from backend.llm.base import RenderedPrompt

PROMPT_DIR = Path(__file__).resolve().parent.parent / "agent" / "prompts"
_ENV = Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=True, lstrip_blocks=True)  # noqa: S701


class PromptTemplate:
    def __init__(self, prompt_id: str, version: int, system: str, user: str, description: str = "") -> None:
        self.prompt_id = prompt_id
        self.version = version
        self.description = description
        self._system = _ENV.from_string(system)
        self._user = _ENV.from_string(user)

    def render(self, **variables: Any) -> RenderedPrompt:
        return RenderedPrompt(
            prompt_id=self.prompt_id,
            version=self.version,
            system=self._system.render(**variables).strip(),
            user=self._user.render(**variables).strip(),
            variables=variables,
        )


def _split_sections(body: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.splitlines():
        stripped = line.strip().lower()
        if stripped in ("## system", "## user"):
            current = stripped[3:]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


@lru_cache
def load_prompt(prompt_id: str) -> PromptTemplate:
    """Load and cache `backend/agent/prompts/<prompt_id>.md`."""
    path = PROMPT_DIR / f"{prompt_id}.md"
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"{path}: missing front-matter")
    _, front, body = raw.split("---", 2)
    meta = yaml.safe_load(front)
    if meta.get("id") != prompt_id:
        raise ValueError(f"{path}: front-matter id {meta.get('id')!r} != file name")
    sections = _split_sections(body)
    if "system" not in sections or "user" not in sections:
        raise ValueError(f"{path}: needs '## system' and '## user' sections")
    return PromptTemplate(
        prompt_id=prompt_id,
        version=int(meta["version"]),
        system=sections["system"],
        user=sections["user"],
        description=str(meta.get("description", "")),
    )


def render(prompt_id: str, **variables: Any) -> RenderedPrompt:
    return load_prompt(prompt_id).render(**variables)


def all_prompt_ids() -> list[str]:
    return sorted(p.stem for p in PROMPT_DIR.glob("*.md"))
