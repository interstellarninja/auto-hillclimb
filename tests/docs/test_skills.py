"""The operator skills under ``.claude/skills/``, held to the code.

Each skill's frontmatter parses and names its folder, each ``uv run auto-hillclimb`` line in it
parses against the command line, each relative link resolves, no renamed name is left in it,
and AGENTS.md, ``llms.txt`` and the docs index point at every skill.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.api.cli import build_parser
from auto_hillclimb.core import legacy
from tests.docs.test_docs import (
    _FENCE,
    _LINK,
    _anchors,
    _blocks,
    _cli_lines,
    _prose,
    _rel,
    _stale,
)

ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = ROOT / ".claude" / "skills"
SKILLS = sorted(SKILLS_DIR.glob("*/SKILL.md"))
#: Every Markdown page a skill ships: its SKILL.md and its references.
SKILL_PAGES = sorted(p for p in SKILLS_DIR.rglob("*.md"))
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_INLINE = re.compile(r"`uv run auto-hillclimb ([^`]+)`")


def _name(skill: Path) -> str:
    return skill.parent.name


def _frontmatter(skill: Path) -> dict[str, object]:
    match = _FRONTMATTER.match(skill.read_text("utf-8"))
    assert match is not None, f"{_rel(skill)} has no frontmatter"
    loaded = yaml.safe_load(match.group(1))
    assert isinstance(loaded, dict)
    return loaded


def _commands(page: Path) -> list[list[str]]:
    """Every ``uv run auto-hillclimb`` command a page shows: each line of a shell block, and
    each inline code span."""
    found = [
        argv
        for info, body in _blocks(page)
        if info.split(" ")[0] in {"bash", "sh", "shell", "console"}
        for argv, _ in _cli_lines(body)
    ]
    for span in _INLINE.findall(_FENCE.sub("", page.read_text("utf-8"))):
        found.extend(argv for argv, _ in _cli_lines("auto-hillclimb " + " ".join(span.split())))
    return found


class TestSkillFrontmatter:
    def test_given_the_skills_folder_when_listed_then_it_holds_the_operator_skills(
        self,
    ) -> None:
        assert {_name(s) for s in SKILLS} >= {
            "climb",
            "author-climb",
            "operator-propose",
            "fix-the-loop",
            "upstream-pr",
        }

    @pytest.mark.parametrize("skill", SKILLS, ids=_name)
    def test_given_a_skill_when_its_frontmatter_is_read_then_it_names_its_folder_and_says_when(
        self, skill: Path
    ) -> None:
        meta = _frontmatter(skill)
        description = meta.get("description")
        assert meta.get("name") == _name(skill)
        assert isinstance(description, str)
        assert 0 < len(description) <= 1024
        assert "Use " in description or "use " in description


class TestSkillCommands:
    @pytest.mark.parametrize("page", SKILL_PAGES, ids=_rel)
    def test_given_a_skill_page_when_its_commands_are_parsed_then_each_exists(
        self, page: Path
    ) -> None:
        parser = build_parser()
        unparsed: list[str] = []
        for argv in _commands(page):
            try:
                parser.parse_args(argv)
            except SystemExit:
                unparsed.append(" ".join(argv))
        assert unparsed == []

    def test_given_the_skills_when_read_then_each_shows_at_least_one_command(self) -> None:
        assert [_rel(s) for s in SKILLS if not _commands(s)] == []


class TestSkillLinks:
    @pytest.mark.parametrize("page", SKILL_PAGES, ids=_rel)
    def test_given_a_skill_page_when_its_relative_links_are_followed_then_each_exists(
        self, page: Path
    ) -> None:
        broken: list[str] = []
        for target in _LINK.findall(_prose(page)):
            if re.match(r"^[a-z]+:", target):
                continue
            path, _, anchor = target.partition("#")
            dest = (page.parent / path).resolve() if path else page
            if not dest.exists() or (
                anchor and dest.suffix == ".md" and anchor not in _anchors(dest)
            ):
                broken.append(target)
        assert broken == []

    def test_given_the_skills_when_listed_then_agents_md_llms_txt_and_the_index_name_each(
        self,
    ) -> None:
        agents = (ROOT / "AGENTS.md").read_text("utf-8")
        llms = (ROOT / "llms.txt").read_text("utf-8")
        index = (ROOT / "docs" / "index.md").read_text("utf-8")
        missing = [
            (_rel(s), where)
            for s in SKILLS
            for where, text, link in (
                ("AGENTS.md", agents, _rel(s)),
                ("llms.txt", llms, _rel(s)),
                ("docs/index.md", index, f"../{_rel(s)}"),
            )
            if f"({link})" not in text
        ]
        assert missing == []


class TestRootClaudeMd:
    def test_given_the_root_claude_md_when_read_then_it_imports_agents_md_and_names_each_skill(
        self,
    ) -> None:
        text = (ROOT / "CLAUDE.md").read_text("utf-8")
        assert re.search(r"^@AGENTS\.md$", text, re.M) is not None
        assert [_rel(s) for s in SKILLS if f"({_rel(s)})" not in text] == []


class TestSkillNames:
    @pytest.mark.parametrize("page", SKILL_PAGES, ids=_rel)
    def test_given_a_skill_page_when_read_then_no_renamed_name_is_left(self, page: Path) -> None:
        found = sorted(
            f"{n}: {r.old} (now {r.new})"
            for n, line in enumerate(page.read_text("utf-8").splitlines(), 1)
            for r in {(r.old, r.kind): r for r in legacy.RENAMED}.values()
            if any(re.search(form, line) for form in _stale(r.old, r.kind))
        )
        assert found == []
