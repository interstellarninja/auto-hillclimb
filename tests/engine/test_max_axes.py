"""`Climb.max_axes_per_arm`: one axis per arm by default on every climb, counted on the target's
own components when the surface opens none; a composed arm is exempt; a run directory declared
before the option keeps the rule it began under."""

from __future__ import annotations

import json
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.adapters.targets.hermes.surface import COMPONENTS as HERMES
from auto_hillclimb.core.climb import stored_climb
from auto_hillclimb.core.reward import get_reward
from auto_hillclimb.core.types import Arm, Climb, Component, FileChange, Manifest, Surface
from auto_hillclimb.engine.checks import check_arm, scorer_identity
from auto_hillclimb.services.ledger import FileLedger
from tests.support import CITES, cases_path, make_climb, run_climb

NOTE = Manifest(changes="what", provenance="where from")
CONFIG = """\
model: {default: claude-x, provider: anthropic}
platform_toolsets: {cli: [file]}
agent: {max_turns: 20, reasoning_effort: low}
"""
PARENT = {"SOUL.md": "Be careful.\n", "config.yaml": CONFIG}
HOME = Surface(
    kind="hermes_home", root="/h", include=("SOUL.md", "config.yaml", "x.txt"), max_files_changed=3
)
TURNS = CONFIG.replace("max_turns: 20", "max_turns: 30")
WIDER = TURNS.replace("[file]", "[file, todo]")


def arm(**files: str | None) -> Arm:
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=tuple(FileChange(path=p.replace("_", "."), content=c) for p, c in files.items()),
        manifest=NOTE,
        fingerprint="f",
    )


def check(changed: Arm, max_axes: int | None = 1) -> str | None:
    return check_arm(HOME, changed, (), PARENT.get, declared=HERMES, max_axes=max_axes)


class TestAxesOnTheTargetsComponents:
    def test_given_no_opened_component_when_an_arm_spans_two_axes_then_it_is_refused(
        self,
    ) -> None:
        assert check(arm(SOUL_md="Be bold.\n", config_yaml=TURNS)) == (
            "the arm changes 2 axes, one axis per arm: instruction (soul: SOUL.md); "
            "config (agent: config.yaml agent.max_turns)"
        )

    def test_given_a_limit_of_two_when_an_arm_spans_two_or_three_axes_then_only_three_refuse(
        self,
    ) -> None:
        assert check(arm(SOUL_md="Be bold.\n", config_yaml=TURNS), max_axes=2) is None
        assert check(arm(SOUL_md="Be bold.\n", config_yaml=WIDER), max_axes=2) == (
            "the arm changes 3 axes, at most 2 axes per arm: instruction (soul: SOUL.md); "
            "config (agent: config.yaml agent.max_turns); "
            "tool_set (toolsets: config.yaml platform_toolsets.cli)"
        )

    def test_given_a_file_no_component_holds_when_counted_then_it_is_on_the_code_axis(
        self,
    ) -> None:
        assert check(arm(SOUL_md="Be bold.\n", x_txt="x")) == (
            "the arm changes 2 axes, one axis per arm: instruction (soul: SOUL.md); "
            "code (surface: x.txt)"
        )

    def test_given_a_key_no_component_holds_when_counted_then_the_target_is_left_to_refuse(
        self,
    ) -> None:
        assert check(arm(config_yaml=TURNS.replace("claude-x", "claude-y"))) is None

    def test_given_no_limit_when_an_arm_spans_three_axes_then_it_may_be_built(self) -> None:
        assert check(arm(SOUL_md="Be bold.\n", config_yaml=WIDER), max_axes=None) is None


class TestDeclaredDefault:
    def test_given_a_new_declaration_without_the_option_when_read_then_it_is_one(
        self, tmp_path: Path
    ) -> None:
        assert make_climb(tmp_path).max_axes_per_arm == 1

    def test_given_a_climb_json_without_the_option_when_read_back_then_it_has_no_limit(
        self, tmp_path: Path
    ) -> None:
        body = make_climb(tmp_path).model_dump(mode="json")
        del body["max_axes_per_arm"]
        stored = stored_climb(json.dumps(body))
        assert stored.max_axes_per_arm is None
        assert stored.fingerprint() == make_climb(tmp_path).fingerprint()

    def test_given_a_limit_of_two_when_fingerprinted_then_the_hash_moves(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        two = climb.model_copy(update={"max_axes_per_arm": 2})
        assert two.fingerprint() != climb.fingerprint()
        assert stored_climb(two.model_dump_json()).max_axes_per_arm == 2


class _TwoAxes(FakeTarget):
    """The fake target with the prompt on ``instruction`` and a notes file on
    ``memory_seed``."""

    def components(self) -> tuple[Component, ...]:
        return (
            Component(name="prompt", axis="instruction", include=("prompt.txt",)),
            Component(name="notes", axis="memory_seed", include=("notes.txt",)),
        )


BOTH = ScriptedArm(
    append={"prompt.txt": "Always cite sources.", "notes.txt": "More."}, manifest=NOTE
)
NOTES = ScriptedArm(append={"notes.txt": "More."}, manifest=NOTE)


def _two_files(tmp: Path, **update: object) -> Climb:
    climb = make_climb(tmp, max_epochs=1)
    (Path(climb.surface.root) / "notes.txt").write_text("Note.\n", "utf-8")
    surface = climb.surface.model_copy(
        update={"include": ("prompt.txt", "notes.txt"), "max_files_changed": 2}
    )
    return climb.model_copy(update={"surface": surface, **update})


def _row(run: Path, arm_id: str) -> tuple[str, str, str]:
    row = next(r for r in FileLedger(run).rows() if r.arm_id == arm_id)
    return row.stage, row.status, row.reason


class TestOneAxisWithoutComponents:
    async def test_given_a_surface_naming_no_component_when_an_arm_spans_two_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path)
        run = tmp_path / "run"
        await run_climb(climb, run, script=((BOTH, CITES),), target=_TwoAxes(climb.surface))
        assert _row(run, "e1-a1") == (
            "check",
            "refused",
            "the arm changes 2 axes, one axis per arm: instruction (prompt: prompt.txt); "
            "memory_seed (notes: notes.txt)",
        )
        assert _row(run, "e1-a2")[0] != "check"

    async def test_given_a_limit_of_two_when_an_arm_spans_two_then_it_is_run(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path, max_axes_per_arm=2)
        run = tmp_path / "run"
        await run_climb(climb, run, script=((BOTH,),), target=_TwoAxes(climb.surface))
        assert _row(run, "e1-a1")[:2] == ("full", "scored")


class TestStoredClimbsKeepTheirRule:
    """A run directory whose ``climb.json`` was written before the option: no key."""

    @staticmethod
    def _declared_before(climb: Climb, run: Path) -> None:
        benchmark = FakeBenchmark(cases_path(climb))
        FileLedger(run).declare(
            climb,
            benchmark_hash=benchmark.content_hash(),
            scorer_hash=scorer_identity(benchmark, get_reward(climb.reward_id)),
        )
        path = run / "climb.json"
        body = json.loads(path.read_text("utf-8"))
        del body["max_axes_per_arm"]
        path.write_text(json.dumps(body, indent=1), "utf-8")

    async def test_given_an_old_run_directory_when_resumed_then_an_arm_on_two_axes_is_run(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path)
        run = tmp_path / "run"
        self._declared_before(climb, run)
        stored = FileLedger(run).load_climb()
        assert stored.max_axes_per_arm is None
        assert stored.fingerprint() == FileLedger(run).load_state().climb_fingerprint
        await run_climb(stored, run, script=((BOTH,),), target=_TwoAxes(climb.surface))
        assert _row(run, "e1-a1")[:2] == ("full", "scored")

    async def test_given_an_old_run_directory_when_its_declaration_is_run_again_then_it_resumes(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path)
        run = tmp_path / "run"
        self._declared_before(climb, run)
        await run_climb(climb, run, script=((BOTH,),), target=_TwoAxes(climb.surface))
        assert _row(run, "e1-a1")[:2] == ("full", "scored")
        assert FileLedger(run).load_climb().max_axes_per_arm is None

    async def test_given_an_old_run_directory_opening_components_when_resumed_then_one_axis_holds(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path)
        climb = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"components": ("prompt", "notes")})}
        )
        run = tmp_path / "run"
        self._declared_before(climb, run)
        stored = FileLedger(run).load_climb()
        await run_climb(stored, run, script=((BOTH,),), target=_TwoAxes(stored.surface))
        assert _row(run, "e1-a1") == (
            "check",
            "refused",
            "the arm changes 2 axes, one axis per arm: instruction (prompt: prompt.txt); "
            "memory_seed (notes: notes.txt)",
        )


class TestComposedArmIsExempt:
    async def test_given_parts_on_two_axes_when_composed_then_the_composed_arm_is_run_and_wins(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path, compose=True)
        climb = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"max_files_changed": 1})}
        )
        run = tmp_path / "run"
        composed = ScriptedArm(
            append={"prompt.txt": "Always cite sources.\nShow your steps.", "notes.txt": "More."},
            manifest=NOTE,
        )
        proposer = FakeProposer([[CITES, NOTES]], compositions=[composed])
        terminal = await run_climb(climb, run, proposer=proposer, target=_TwoAxes(climb.surface))
        assert terminal.winner_id == "e1-c1"
        assert _row(run, "e1-c1")[:2] == ("full", "scored")
        events = [e for e in FileLedger(run).events() if e["event"] == "composed_axes"]
        assert [(e["arm"], e["axes"]) for e in events] == [("e1-c1", "instruction, memory_seed")]

    async def test_given_a_composed_arm_changing_more_files_than_its_parts_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = _two_files(tmp_path, compose=True)
        climb = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"max_files_changed": 1})}
        )
        run = tmp_path / "run"
        proposer = FakeProposer([[CITES, CITES]], compositions=[BOTH])
        await run_climb(climb, run, proposer=proposer, target=_TwoAxes(climb.surface))
        assert _row(run, "e1-c1") == ("check", "refused", "2 files changed; the surface allows 1")
