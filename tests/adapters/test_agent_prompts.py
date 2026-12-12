"""Every prompt a model-calling agent of the loop sends, byte for byte: for fixed inputs, what the
AI user, the model owner, the model driver and the LAB judge send is the text the golden files
hold, which was written on the code from before the prompts moved into Markdown templates
(`tests/adapters/prompt_cases.py`). And the template loader (`adapters/common/prompts.py`)."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from string import Formatter
from typing import Any

import pytest

from auto_hillclimb.adapters.common.prompts import PROMPTS_DIR, Prompts
from tests.adapters import prompt_cases

AGENTS: dict[str, Callable[[], Awaitable[list[dict[str, Any]]]]] = {
    "user": prompt_cases.user_calls,
    "owner": prompt_cases.owner_calls,
    "driver": prompt_cases.driver_calls,
    "judge": prompt_cases.judge_calls,
}


class TestGoldenPrompts:
    @pytest.mark.parametrize("agent", sorted(AGENTS))
    async def test_given_fixed_inputs_when_the_agent_calls_its_model_then_it_sends_the_golden_text(
        self, agent: str
    ) -> None:
        golden = json.loads((prompt_cases.GOLDEN / f"{agent}.json").read_text("utf-8"))
        assert await AGENTS[agent]() == golden


ADAPTERS = Path(__file__).resolve().parents[2] / "src" / "auto_hillclimb" / "adapters"
FOLDERS = sorted(ADAPTERS.rglob(PROMPTS_DIR))
_ROW = re.compile(r"^\| `([a-z_]+\.md)` \|.*\| ([^|]*) \|$", re.MULTILINE)


def _written_blanks(template: Path) -> set[str]:
    """The blanks a template has: ``$name``, or upstream's ``{name}`` in the LAB judge's."""
    text = template.read_text("utf-8")
    dollar = set(Prompts(template.parent).blanks(template.name))
    braces = {field for _, field, _, _ in Formatter().parse(text) if field}
    return dollar if dollar else braces


class TestPromptFolders:
    def test_given_the_adapters_when_searched_then_every_agent_that_calls_a_model_has_one(
        self,
    ) -> None:
        assert [f.relative_to(ADAPTERS).as_posix() for f in FOLDERS] == [
            "benchmarks/lab/prompts",
            "drivers/prompts",
            "owners/prompts",
            "proposers/prompts",
            "users/prompts",
        ]

    @pytest.mark.parametrize("folder", FOLDERS, ids=lambda f: f.parent.name)
    def test_given_a_prompts_folder_when_its_readme_is_read_then_it_lists_templates_and_blanks(
        self, folder: Path
    ) -> None:
        readme = (folder / "README.md").read_text("utf-8")
        for heading in ("**Role.**", "**Shown.**", "**Must answer.**", "**Cannot see.**"):
            assert heading in readme
        rows = {name: blanks for name, blanks in _ROW.findall(readme)}
        templates = sorted(p.name for p in folder.glob("*.md") if p.name != "README.md")
        assert sorted(rows) == templates
        for name in templates:
            listed = set(re.findall(r"`\$([a-z_]+)`|`\{([a-z_]+)\}`", rows[name]))
            names = {dollar or brace for dollar, brace in listed}
            assert names == _written_blanks(folder / name), name


class TestPrompts:
    def _folder(self, tmp: Path, text: str) -> Prompts:
        (tmp / "prompts").mkdir()
        (tmp / "prompts" / "t.md").write_text(text, "utf-8")
        return Prompts(tmp / "agent.py")

    def test_given_a_template_when_rendered_then_blanks_fill_once_and_the_last_newline_drops(
        self, tmp_path: Path
    ) -> None:
        prompts = self._folder(tmp_path, "Hi $name, $$5 {x}.\n\n")
        assert prompts.blanks("t.md") == {"name"}
        assert prompts.render("t.md", name="$other ${x}") == "Hi $other ${x}, $5 {x}.\n"

    def test_given_a_blank_not_given_or_one_extra_when_rendered_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        prompts = self._folder(tmp_path, "Hi $name.\n")
        missing = r"blanks not given: \$name; given but not in it: none"
        with pytest.raises(ValueError, match=missing):
            prompts.render("t.md")
        with pytest.raises(ValueError, match=r"blanks not given: none; given but not in it: \$x"):
            prompts.render("t.md", name="a", x="b")
