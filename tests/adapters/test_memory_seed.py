"""The ``memory_seed`` axis: a variant's ``memory/`` notes, appended to the instruction file each
target lays for a run, laid fresh every cell."""

from __future__ import annotations

from pathlib import Path

import pytest

import tests.adapters.test_hermes_target as hermes_tests
import tests.adapters.test_openclaw_target as openclaw_tests
import tests.adapters.test_pi_target as pi_tests
from auto_hillclimb.adapters.common.memory import (
    MAX_MEMORY_BYTES,
    load_memory,
    memory_include,
)
from auto_hillclimb.adapters.targets.hermes.surface import load_home as hermes_home
from auto_hillclimb.adapters.targets.pi.surface import load_home as pi_home
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Arm, Limits, Variant

NOTE = "The borrower reports leverage quarterly.\n"
SEEDED = "\n\n## Notes from earlier work\n\n### borrower.md\n\n" + NOTE


def seed(root: Path, name: str = "borrower.md", text: str = NOTE) -> None:
    (root / "memory").mkdir(exist_ok=True)
    (root / "memory" / name).write_text(text, "utf-8")


class TestMemoryCheck:
    def test_given_notes_when_read_then_they_become_one_include(self, tmp_path: Path) -> None:
        seed(tmp_path)
        assert load_memory(tmp_path) == (("borrower.md", NOTE),)
        assert memory_include(load_memory(tmp_path)) == SEEDED
        assert memory_include(()) == ""

    @pytest.mark.parametrize(
        ("name", "text", "reason"),
        [
            ("notes.txt", NOTE, "holds only .md notes, one level deep; not: notes.txt"),
            ("empty.md", "  \n", "memory/empty.md is empty"),
            ("big.md", "x" * (MAX_MEMORY_BYTES + 1), f"the most is {MAX_MEMORY_BYTES}"),
        ],
    )
    def test_given_a_note_that_breaks_a_rule_when_read_then_refused(
        self, tmp_path: Path, name: str, text: str, reason: str
    ) -> None:
        seed(tmp_path, name, text)
        with pytest.raises(TargetError, match=reason):
            load_memory(tmp_path)


class TestHermesMemory:
    def test_given_notes_when_laid_then_they_follow_the_soul_and_the_variant_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        world = hermes_tests.World(tmp_path)
        before = hermes_home(world.base).fingerprint
        seed(world.base)
        home = hermes_home(world.base)
        assert home.fingerprint != before
        root = tmp_path / "root"
        root.mkdir()
        target = world.target("ok")
        target._lay_out(root, Variant(arm_id="base", root=str(world.base)), home, "task")
        laid = (root / "home" / ".hermes" / "SOUL.md").read_text("utf-8")
        assert laid == hermes_tests.SOUL + SEEDED
        assert home.soul_text == hermes_tests.SOUL.strip() + SEEDED
        assert (world.base / "SOUL.md").read_text("utf-8") == hermes_tests.SOUL


class TestPiMemory:
    def test_given_notes_when_laid_then_they_follow_the_appended_prompt(
        self, tmp_path: Path
    ) -> None:
        world = pi_tests.World(tmp_path)
        seed(world.base)
        home = pi_home(world.base)
        root = tmp_path / "root"
        root.mkdir()
        world.target("ok")._lay_out(root, Variant(arm_id="base", root=str(world.base)), home)
        laid = (root / "home" / ".pi" / "agent" / "APPEND_SYSTEM.md").read_text("utf-8")
        assert laid == pi_tests.APPEND + SEEDED


class TestOpenclawMemory:
    async def test_given_notes_when_run_then_the_laid_agents_md_ends_with_them_and_is_taken_out(
        self, tmp_path: Path
    ) -> None:
        world = openclaw_tests.World(tmp_path)
        seed(world.base)
        await world.run_case("ok")
        assert world.seen()["agents_md"] == openclaw_tests.AGENTS + SEEDED
        assert "memory" not in world.seen()["workspace"]
        assert world.laid_left() == []

    async def test_given_a_second_cell_when_run_then_the_seed_is_laid_fresh(
        self, tmp_path: Path
    ) -> None:
        world = openclaw_tests.World(tmp_path)
        seed(world.base)
        target = world.target("ok")
        variant = await target.build(
            world.base, Arm(id="base", kind="base", fingerprint="f"), world.variant_dir
        )
        for _ in range(2):
            await target.run_case(variant, world.case(), Limits(timeout_s=60.0))
            assert world.seen()["agents_md"] == openclaw_tests.AGENTS + SEEDED
