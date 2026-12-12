"""A variant's skills: named procedures, each a trigger line and a body the agent loads when a
task calls for it. Read and checked here the same way for every target that has a skill axis.

    skills/<name>/SKILL.md        required: a front matter of exactly ``name`` (the folder's
                                  name) and ``description`` (one line: what it does and when
                                  it applies), then a body
    skills/<name>/<path>          optional files the body names (``references/...``,
                                  ``assets/...``, ``scripts/...``)

The check refuses a skill whose name is not the folder's or not lowercase words joined by
hyphens, a missing or multi-line trigger, an empty body, a ``SKILL.md`` over `MAX_SKILL_BYTES`
or a folder over `MAX_SKILLS_BYTES`, a stray file at the top of ``skills/``, and a body that
names a helper file the skill does not ship. Each target loads skills only from the variant's
own copy of this folder: never from the person's home, a bundled set or a parent folder.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import yaml

from auto_hillclimb.core.errors import TargetError

__all__ = [
    "MAX_SKILLS_BYTES",
    "MAX_SKILL_BYTES",
    "SKILLS_DIR",
    "SKILL_FILE",
    "Skill",
    "load_skills",
    "skills_fingerprint",
]

SKILLS_DIR: Final = "skills"
SKILL_FILE: Final = "SKILL.md"
#: The most one ``SKILL.md`` may hold: its body is put in the context whole when loaded.
MAX_SKILL_BYTES: Final = 16_000
#: The most the whole ``skills/`` folder may hold.
MAX_SKILLS_BYTES: Final = 64_000
_NAME: Final = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_MAX_NAME: Final = 64
_MAX_TRIGGER: Final = 1024
_HELPER: Final = re.compile(r"(?<![\w./-])((?:scripts|references|assets)/[\w./-]*[\w-])")


@dataclass(frozen=True)
class Skill:
    """One checked skill: its name, its trigger line, and its files by path under its folder."""

    name: str
    description: str
    files: tuple[tuple[str, str], ...]


def _front_matter(name: str, text: str) -> tuple[dict[str, object], str]:
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise TargetError(f"skill {name}: {SKILL_FILE} must open with a --- front matter")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise TargetError(f"skill {name}: {SKILL_FILE}'s front matter is not closed") from None
    try:
        head = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise TargetError(f"skill {name}: the front matter is not valid YAML: {exc}") from exc
    if not isinstance(head, dict):
        raise TargetError(f"skill {name}: the front matter must be a mapping")
    return head, "\n".join(lines[end + 1 :])


def _skill(folder: Path) -> Skill:
    name = folder.name
    if not _NAME.fullmatch(name) or len(name) > _MAX_NAME:
        raise TargetError(
            f"skill folder {name}: a name is lowercase letters and digits joined by single "
            f"hyphens, at most {_MAX_NAME} characters"
        )
    files: list[tuple[str, str]] = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder).as_posix()
        if path.is_symlink():
            raise TargetError(f"skill {name}: {relative} is a symlink")
        if path.is_file():
            try:
                files.append((relative, path.read_text("utf-8")))
            except UnicodeDecodeError:
                raise TargetError(f"skill {name}: {relative} is not text") from None
    texts = dict(files)
    if SKILL_FILE not in texts:
        raise TargetError(f"skill {name}: no {SKILL_FILE}")
    text = texts[SKILL_FILE]
    if len(text.encode("utf-8")) > MAX_SKILL_BYTES:
        raise TargetError(f"skill {name}: {SKILL_FILE} is over {MAX_SKILL_BYTES} bytes")
    head, body = _front_matter(name, text)
    if set(head) != {"name", "description"}:
        raise TargetError(
            f"skill {name}: the front matter holds exactly name and description; it holds "
            + ", ".join(sorted(str(k) for k in head))
        )
    if head["name"] != name:
        raise TargetError(f"skill {name}: the front matter's name is {head['name']!r}")
    description = head["description"]
    if (
        not isinstance(description, str)
        or not description.strip()
        or "\n" in description.strip()
        or len(description) > _MAX_TRIGGER
    ):
        raise TargetError(
            f"skill {name}: description is its trigger line: one line, at most "
            f"{_MAX_TRIGGER} characters, saying what it does and when it applies"
        )
    if not body.strip():
        raise TargetError(f"skill {name}: {SKILL_FILE} has no body after its front matter")
    missing = sorted({m for m in _HELPER.findall(body) if m not in texts})
    if missing:
        raise TargetError(
            f"skill {name}: the body names files the skill does not ship: {', '.join(missing)}"
        )
    return Skill(name=name, description=description.strip(), files=tuple(files))


def load_skills(root: Path) -> tuple[Skill, ...]:
    """The skills under ``root/skills``, checked; none when the folder is absent. A
    `TargetError` names the first thing a variant's skills may not be."""
    folder = root / SKILLS_DIR
    if not folder.exists():
        return ()
    if folder.is_symlink() or not folder.is_dir():
        raise TargetError(f"{SKILLS_DIR} must be a folder")
    strays = sorted(p.name for p in folder.iterdir() if not p.is_dir() or p.is_symlink())
    if strays:
        raise TargetError(
            f"{SKILLS_DIR} holds one folder per skill and nothing else; not: {', '.join(strays)}"
        )
    skills = tuple(_skill(path) for path in sorted(folder.iterdir()))
    total = sum(len(text.encode("utf-8")) for skill in skills for _, text in skill.files)
    if total > MAX_SKILLS_BYTES:
        raise TargetError(f"{SKILLS_DIR} holds {total} bytes; the most is {MAX_SKILLS_BYTES}")
    return skills


def skills_fingerprint(skills: tuple[Skill, ...]) -> str:
    """A hash over every skill's files; empty when there are none, so a home without skills
    keeps the fingerprint it had before skills existed."""
    if not skills:
        return ""
    body = [[s.name, [list(f) for f in s.files]] for s in skills]
    return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()
