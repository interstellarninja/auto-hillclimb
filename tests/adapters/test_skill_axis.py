"""The ``skill`` axis: a variant's ``skills/`` folder, checked the same way for every target,
loaded by hermes, pi and openclaw from the run's copy of it and from nowhere else."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

import tests.adapters.test_hermes_target as hermes_tests
import tests.adapters.test_openclaw_target as openclaw_tests
import tests.adapters.test_pi_target as pi_tests
from auto_hillclimb.adapters.common.skills import (
    MAX_SKILL_BYTES,
    Skill,
    load_skills,
    skills_fingerprint,
)
from auto_hillclimb.adapters.targets.hermes.surface import load_home as hermes_home
from auto_hillclimb.adapters.targets.openclaw.surface import load_home as openclaw_home
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.types import Arm, FileChange

REPORT = """\
---
name: covenant-check
description: Check each covenant ratio against its limit. Use when a memo compares ratios.
---
Read `references/limits.md`, then compare each ratio with its limit and say which fail.
"""
LIMITS = "Leverage at most 4.0x.\n"


def lay(root: Path, name: str = "covenant-check", text: str = REPORT, **more: str) -> None:
    folder = root / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, "utf-8")
    for path, body in {"references/limits.md": LIMITS, **more}.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(body, "utf-8")


class TestSkillCheck:
    def test_given_a_skill_with_its_helper_when_read_then_it_is_named_with_its_trigger(
        self, tmp_path: Path
    ) -> None:
        lay(tmp_path)
        assert load_skills(tmp_path) == (
            Skill(
                name="covenant-check",
                description="Check each covenant ratio against its limit. Use when a memo "
                "compares ratios.",
                files=(("SKILL.md", REPORT), ("references/limits.md", LIMITS)),
            ),
        )

    def test_given_no_skills_folder_when_read_then_there_are_none_and_no_hash(
        self, tmp_path: Path
    ) -> None:
        assert load_skills(tmp_path) == ()
        assert skills_fingerprint(()) == ""

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            (REPORT.replace("name: covenant-check", "name: other"), "the front matter's name"),
            (REPORT.replace("description: Check", "description: |\n  Check\n  more"), "one line"),
            (REPORT.replace("description:", "tags: [x]\ndescription:"), "exactly name and"),
            (REPORT.split("Read")[0], "has no body"),
            ("Read the limits.\n", "must open with a --- front matter"),
            (REPORT.replace("references/limits.md", "scripts/run.sh"), "does not ship: scripts"),
            (REPORT + "x" * MAX_SKILL_BYTES, f"over {MAX_SKILL_BYTES} bytes"),
        ],
    )
    def test_given_a_skill_that_breaks_a_rule_when_read_then_it_is_refused_with_why(
        self, tmp_path: Path, text: str, reason: str
    ) -> None:
        lay(tmp_path, text=text)
        with pytest.raises(TargetError, match=reason):
            load_skills(tmp_path)

    def test_given_a_badly_named_folder_or_a_stray_file_when_read_then_refused(
        self, tmp_path: Path
    ) -> None:
        lay(
            tmp_path, name="Covenant_Check", text=REPORT.replace("covenant-check", "Covenant_Check")
        )
        with pytest.raises(TargetError, match="lowercase letters and digits joined"):
            load_skills(tmp_path)
        stray = tmp_path / "stray"
        (stray / "skills").mkdir(parents=True)
        (stray / "skills" / "notes.md").write_text("x", "utf-8")
        with pytest.raises(TargetError, match="one folder per skill and nothing else; not: notes"):
            load_skills(stray)


class TestHermesSkills:
    async def test_given_a_home_with_skills_when_run_then_they_and_the_toolset_are_laid(
        self, tmp_path: Path
    ) -> None:
        world = hermes_tests.World(tmp_path)
        lay(world.base)
        await world.run_case("ok")
        seen = world.seen()
        assert seen["home_files"] == [
            "SOUL.md",
            "config.yaml",
            "skills/covenant-check/SKILL.md",
            "skills/covenant-check/references/limits.md",
        ]
        assert yaml.safe_load(seen["config"])["platform_toolsets"] == {"cli": ["file", "skills"]}

    async def test_given_a_home_without_skills_when_run_then_no_skills_toolset_is_on(
        self, tmp_path: Path
    ) -> None:
        world = hermes_tests.World(tmp_path)
        await world.run_case("ok")
        assert "skills" not in world.seen()["config"]

    async def test_given_an_arm_that_turns_the_toolset_on_itself_when_built_then_refused(
        self, tmp_path: Path
    ) -> None:
        world = hermes_tests.World(tmp_path)
        config = (world.base / "config.yaml").read_text("utf-8")
        arm = Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            fingerprint="f",
            files=(
                FileChange(path="config.yaml", content=config.replace("[file]", "[file, skills]")),
            ),
        )
        with pytest.raises(ArmRefused, match="refused: skills"):
            await world.target("ok").build(world.base, arm, world.variant_dir)

    def test_given_skills_in_a_container_run_when_read_then_refused(self, tmp_path: Path) -> None:
        world = hermes_tests.World(tmp_path)
        lay(world.base)
        with pytest.raises(TargetError, match="does not lay them yet"):
            hermes_home(world.base, container=True)
        assert hermes_home(world.base).skills == ("covenant-check",)

    def test_given_skills_when_fingerprinted_then_only_a_home_with_them_moves(
        self, tmp_path: Path
    ) -> None:
        world = hermes_tests.World(tmp_path)
        before = hermes_home(world.base).fingerprint
        lay(world.base)
        assert hermes_home(world.base).fingerprint != before
        (world.base / "skills" / "covenant-check" / "SKILL.md").unlink()
        (world.base / "skills" / "covenant-check" / "references" / "limits.md").unlink()
        (world.base / "skills" / "covenant-check" / "references").rmdir()
        (world.base / "skills" / "covenant-check").rmdir()
        (world.base / "skills").rmdir()
        assert hermes_home(world.base).fingerprint == before


class TestPiSkills:
    async def test_given_a_folder_with_skills_when_run_then_only_they_are_named_to_pi(
        self, tmp_path: Path
    ) -> None:
        world = pi_tests.World(tmp_path)
        lay(world.base)
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["home"]).parent
        assert "--no-skills" in seen["flags"]
        at = seen["flags"].index("--skill")
        assert seen["flags"][at : at + 2] == ["--skill", str(root / "skills" / "covenant-check")]
        assert seen["flags"].count("--skill") == 1
        assert not any(name.startswith("skills/") for name in seen["agent_files"])

    async def test_given_an_arm_with_a_broken_skill_when_built_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        world = pi_tests.World(tmp_path)
        arm = Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            fingerprint="f",
            files=(FileChange(path="skills/covenant-check/SKILL.md", content=REPORT),),
        )
        with pytest.raises(ArmRefused, match=r"does not ship: references/limits\.md"):
            await world.target("ok").build(world.base, arm, world.variant_dir)


class TestOpenclawSkills:
    async def test_given_a_home_with_skills_when_run_then_the_overlay_names_the_runs_copy(
        self, tmp_path: Path
    ) -> None:
        world = openclaw_tests.World(tmp_path)
        lay(world.base)
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["args"]["--state-dir"]).parent
        assert seen["overlay"]["skills"] == {
            "allowBundled": [],
            "load": {"watch": False, "extraDirs": [str(root / "skills")]},
        }
        assert "skills" not in seen["workspace"]

    async def test_given_a_case_folder_with_skills_when_run_then_refused_before_it_starts(
        self, tmp_path: Path
    ) -> None:
        world = openclaw_tests.World(tmp_path)
        (world.workdir / ".agents" / "skills").mkdir(parents=True)
        with pytest.raises(TargetError, match=r"already holds \.agents/skills"):
            await world.run_case("ok")
        assert not world.report.exists()

    def test_given_a_home_without_skills_when_read_then_the_overlay_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        world = openclaw_tests.World(tmp_path)
        home = openclaw_home(world.base)
        assert home.overlay_for(tmp_path / "skills") == home.overlay
        assert json.loads(home.overlay)["skills"] == {"allowBundled": [], "load": {"watch": False}}
