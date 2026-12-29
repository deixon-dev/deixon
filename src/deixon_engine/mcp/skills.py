"""The agent skills, served by the MCP server itself.

The skills ship in the wheel (``deixon_engine/skills/*.md``), but an agent would see them only if the person
made that folder visible to it. Now every connected agent gets them three ways, so a client that shows only some
MCP features still reaches them:

- the server's ``instructions`` (sent at initialize; most clients put them in the agent's context): which skill to
  read first and the one rule every report keeps;
- a resource per skill, ``skill://deixon/<name>``, ``text/markdown``;
- a prompt per skill, ``skill-<name>`` (clients that show prompts list them as commands);
- the ``read_skill`` tool, for clients that show only tools.

All four read the same files, so none can drift from the wheel's copy.

Why the files stay shipped (skills-delivery ruling): a same-user local server cannot
withhold bytes from same-user agents — anything this process can read, the agent's
processes can read too. Embedding the text in code, encrypting it, or fetching it at
runtime would only move the same readable bytes (editable installs and repo checkouts
expose the sources regardless), while a network fetch would break offline and
air-gapped use and a separate user or remote server would break the local install.
MCP delivery is the supported path (the instructions say so); the files are its
source, and every channel serves identical bytes.
"""

from __future__ import annotations

import threading
from pathlib import Path

from ..errors import Refusal

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"
URI = "skill://deixon/{name}"

_served_bytes = 0
_served_lock = threading.Lock()


def note_served(n_bytes: int) -> int:
    """Add ``n_bytes`` served to the agent to the process counter; returns the new total.

    Callers are the serving points in ``mcp/server.py``: the skill resource/prompt handlers
    (the skill's UTF-8 bytes), ``read_skill`` (the skill's bytes, or the list payload's JSON
    bytes), and the server build (the startup instructions, once per server). Cost reporting
    reads the total; it never resets it outside tests."""
    global _served_bytes
    with _served_lock:
        _served_bytes += max(0, int(n_bytes))
        return _served_bytes


def served_bytes() -> int:
    """Skill text, skill lists and startup instructions served to agents so far (this process)."""
    with _served_lock:
        return _served_bytes


def reset_served() -> None:
    """Zero the served-bytes counter (tests)."""
    global _served_bytes
    with _served_lock:
        _served_bytes = 0

INSTRUCTIONS = (
    "deixon checks software with TLA+ and Alloy models. It ships agent skills: the rules for using its tools. "
    "Read a skill before the work it covers: call read_skill (or read the resource skill://deixon/<name>). "
    "Read skills only this way, never from the wheel's folder directly: copied files go stale, and only "
    "the served sha256 tells. "
    "Start with 'start' unless the person names a task: 'first-look' for a codebase, 'model-slice' for one "
    "property, 'review-diff' for a change, 'change-guard' for a golden store, 'refine-requirements' for prose "
    "requirements. A MUST in a skill is a must-do. Every report to the person MUST be readable by someone who "
    "never heard of formal specs: say what behaviour holds or breaks and what a user would see, in their "
    "domain's words; spec names and syntax are never the substance of a report."
)


class UnknownSkill(Refusal):
    """A skill name the wheel does not ship."""


def skill_names() -> list[str]:
    return sorted(p.stem for p in SKILLS_DIR.glob("*.md"))


def skill_text(name: str) -> str:
    p = SKILLS_DIR / f"{name}.md"
    if name not in skill_names():
        raise UnknownSkill(f"no skill named {name!r}; the skills are: {', '.join(skill_names())}")
    return p.read_text()


def skill_title(name: str) -> str:
    """The skill's heading, less its ``# Skill:`` prefix."""
    for line in skill_text(name).splitlines():
        if line.startswith("# "):
            return line[2:].removeprefix("Skill:").strip()
    return name


def skill_sha(name: str) -> str:
    """Hex sha256 of the skill's text: compare across upgrades to detect stale cached reads."""
    import hashlib
    return hashlib.sha256(skill_text(name).encode()).hexdigest()


def skill_list() -> list[dict]:
    return [{"name": n, "title": skill_title(n), "uri": URI.format(name=n), "sha256": skill_sha(n)}
            for n in skill_names()]
