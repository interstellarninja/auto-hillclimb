"""One axis per arm: a surface that opens components refuses an arm that changes two axes."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.adapters.targets.hermes.surface import COMPONENTS as HERMES
from auto_hillclimb.core.types import Arm, Component, FileChange, Manifest, Surface
from auto_hillclimb.engine.checks import changed_keys, check_arm
from auto_hillclimb.services.ledger import FileLedger
from tests.support import make_climb, run_climb

NOTE = Manifest(changes="what", provenance="where from")
CONFIG = """\
model: {default: claude-x, provider: anthropic}
platform_toolsets: {cli: [file]}
agent: {max_turns: 20, reasoning_effort: low}
"""
PARENT = {"SOUL.md": "Be careful.\n", "config.yaml": CONFIG}
HOME = Surface(
    kind="hermes_home",
    root="/h",
    include=("SOUL.md", "config.yaml"),
    max_files_changed=2,
    components=("soul", "agent", "toolsets"),
)


def arm(**files: str | None) -> Arm:
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=tuple(FileChange(path=p.replace("_", "."), content=c) for p, c in files.items()),
        manifest=NOTE,
        fingerprint="f",
    )


def check(changed: Arm, surface: Surface = HOME) -> str | None:
    opened = tuple(
        c for c in HERMES if c.name in surface.components or c.axis in surface.components
    )
    return check_arm(surface, changed, opened, PARENT.get)


class TestChangedKeys:
    def test_given_two_yaml_texts_when_compared_then_the_moved_leaves_are_named(self) -> None:
        after = CONFIG.replace("max_turns: 20", "max_turns: 30").replace("[file]", "[file, todo]")
        assert changed_keys("config.yaml", CONFIG, after) == (
            "agent.max_turns",
            "platform_toolsets.cli",
        )

    def test_given_json_and_a_removed_file_when_compared_then_every_old_leaf_moved(self) -> None:
        assert changed_keys("s.json", json.dumps({"a": {"b": 1}, "c": 2}), None) == ("a.b", "c")

    def test_given_text_that_does_not_parse_when_compared_then_nothing_is_said(self) -> None:
        assert changed_keys("config.yaml", CONFIG, "agent: [unclosed") is None


class TestOneAxisPerArm:
    def test_given_a_change_to_one_key_set_when_checked_then_it_may_be_built(self) -> None:
        assert check(arm(config_yaml=CONFIG.replace("max_turns: 20", "max_turns: 30"))) is None

    def test_given_turns_and_toolsets_in_one_file_when_checked_then_both_axes_are_named(
        self,
    ) -> None:
        after = CONFIG.replace("max_turns: 20", "max_turns: 30").replace("[file]", "[file, todo]")
        assert check(arm(config_yaml=after)) == (
            "the arm changes 2 axes, one axis per arm: config (agent: config.yaml "
            "agent.max_turns); tool_set (toolsets: config.yaml platform_toolsets.cli)"
        )

    def test_given_the_soul_and_a_setting_when_checked_then_both_axes_are_named(self) -> None:
        changed = arm(SOUL_md="Be bold.\n", config_yaml=CONFIG.replace("low", "high"))
        assert check(changed) == (
            "the arm changes 2 axes, one axis per arm: instruction (soul: SOUL.md); "
            "config (agent: config.yaml agent.reasoning_effort)"
        )

    def test_given_two_components_on_one_axis_when_checked_then_it_may_be_built(self) -> None:
        components = (
            Component(name="agents", axis="instruction", include=("AGENTS.md",)),
            Component(name="soul", axis="instruction", include=("SOUL.md",)),
        )
        surface = Surface(
            kind="h", root="/h", include=("*.md",), max_files_changed=2, components=("instruction",)
        )
        changed = Arm(
            id="e1-a1",
            kind="candidate",
            files=(
                FileChange(path="AGENTS.md", content="a"),
                FileChange(path="SOUL.md", content="b"),
            ),
            manifest=NOTE,
            fingerprint="f",
        )
        assert check_arm(surface, changed, components, lambda _p: None) is None

    def test_given_a_key_the_declaration_owns_when_checked_then_it_is_outside_with_its_owner(
        self,
    ) -> None:
        after = CONFIG.replace("claude-x", "claude-y")
        assert check(arm(config_yaml=after)) == (
            "outside the opened components: config.yaml model.default (owner: declaration)"
        )

    def test_given_a_component_the_surface_did_not_open_when_checked_then_it_is_outside(
        self,
    ) -> None:
        surface = HOME.model_copy(update={"components": ("agent",)})
        after = CONFIG.replace("[file]", "[file, todo]")
        assert check(arm(config_yaml=after), surface) == (
            "outside the opened components: config.yaml platform_toolsets.cli"
        )
        assert check(arm(SOUL_md="x"), surface) == "outside the opened components: SOUL.md"

    def test_given_a_file_that_does_not_parse_when_checked_then_the_target_is_left_to_refuse(
        self,
    ) -> None:
        assert check(arm(config_yaml="agent: [unclosed")) is None

    def test_given_a_surface_naming_no_component_when_checked_then_nothing_new_applies(
        self,
    ) -> None:
        after = CONFIG.replace("max_turns: 20", "max_turns: 30").replace("[file]", "[file, todo]")
        old = HOME.model_copy(update={"components": ()})
        assert check_arm(old, arm(SOUL_md="x", config_yaml=after)) is None


class _TwoAxes(FakeTarget):
    def components(self) -> tuple[Component, ...]:
        return (
            Component(name="prompt", axis="instruction", include=("prompt.txt",)),
            Component(name="notes", axis="memory_seed", include=("notes.txt",)),
        )


class TestOneAxisInAClimb:
    async def test_given_an_arm_on_two_axes_when_a_epoch_runs_then_it_is_refused_unbuilt(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1)
        root = Path(climb.surface.root)
        (root / "notes.txt").write_text("Note.\n", "utf-8")
        surface = climb.surface.model_copy(
            update={
                "include": ("prompt.txt", "notes.txt"),
                "max_files_changed": 2,
                "components": ("prompt", "notes"),
            }
        )
        climb = climb.model_copy(update={"surface": surface})
        both = ScriptedArm(
            append={"prompt.txt": "Always cite sources.", "notes.txt": "More."}, manifest=NOTE
        )
        one = ScriptedArm(append={"prompt.txt": "Always cite sources."}, manifest=NOTE)
        run = tmp_path / "run"
        await run_climb(climb, run, script=((both, one),), target=_TwoAxes(climb.surface))
        rows = {row.arm_id: row for row in FileLedger(run).rows()}
        assert (rows["e1-a1"].stage, rows["e1-a1"].status, rows["e1-a1"].reason) == (
            "check",
            "refused",
            "the arm changes 2 axes, one axis per arm: instruction (prompt: prompt.txt); "
            "memory_seed (notes: notes.txt)",
        )
        assert rows["e1-a2"].stage != "check"


class TestExamplesUnaffected:
    def test_given_every_example_declaration_when_read_then_none_opens_components(self) -> None:
        examples = Path(__file__).parents[2] / "examples"
        opened: list[str] = []
        read = 0
        for path in sorted(examples.rglob("*.yaml")):
            body = yaml.safe_load(path.read_text("utf-8"))
            if not isinstance(body, dict):
                continue
            for key in ("surface", "harness"):
                if isinstance(body.get(key), dict):
                    read += 1
                    if body[key].get("components"):
                        opened.append(path.relative_to(examples).as_posix())
        assert read >= 20
        assert opened == []
