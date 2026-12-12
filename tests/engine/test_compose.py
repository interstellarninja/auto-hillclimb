"""`Climb.compose`: after an epoch's full run, one metered call writes one arm composing the
epoch's arms; it runs as a combined arm and must pass the same keep rule."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.core.errors import ClimbPaused, ClimbRefused
from auto_hillclimb.core.types import (
    PROPOSER_KEY,
    Climb,
    CompositionRecord,
    ProposerBrief,
    ProposerResult,
    Reflection,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.replay import render_replay, replay_run
from tests.support import (
    CITES,
    CONCISE,
    NOTE,
    SCRIPT,
    STEPS,
    Killed,
    SpyProposer,
    SpyTarget,
    make_climb,
    run_climb,
)

BOTH = ScriptedArm(append={"prompt.txt": "Always cite sources.\nShow your steps."}, manifest=NOTE)
CONCISE_STEPS = ScriptedArm(append={"prompt.txt": "Be concise.\nShow your steps."}, manifest=NOTE)


class Composing(FakeProposer):
    """The fake proposer that counts its compose calls and can charge for one."""

    def __init__(
        self,
        epochs: list[list[ScriptedArm]],
        compositions: list[ScriptedArm | None],
        *,
        cost_usd: float = 0.0,
    ) -> None:
        super().__init__(epochs, compositions=compositions)
        self.composed: list[ProposerBrief] = []
        self.seen: list[list[str]] = []
        self._cost = cost_usd

    async def compose(self, workcopy: Path, brief: ProposerBrief) -> ProposerResult:
        self.composed.append(brief)
        self.seen.append(
            sorted(p.relative_to(workcopy).as_posix() for p in workcopy.rglob("*") if p.is_file())
        )
        result = await super().compose(workcopy, brief)
        return result.model_copy(update={"cost_usd": self._cost})


def _climb(tmp: Path, **update: object) -> Climb:
    return make_climb(tmp, max_epochs=1).model_copy(update={"compose": True, **update})


def _stages(ledger: FileLedger) -> list[tuple[str, str, str, bool]]:
    return [(r.arm_id, r.stage, r.status, r.selected) for r in ledger.rows()]


class TestCompose:
    async def test_given_two_arms_when_composed_then_the_composed_arm_can_win_and_is_confirmed(
        self, tmp_path: Path
    ) -> None:
        proposer = Composing([[CITES, STEPS]], [BOTH])
        terminal = await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        assert terminal.winner_id == "e1-c1"
        assert [b.slots for b in proposer.composed] == [("c1",)]
        assert "feedback/compose.md" in proposer.seen[0]
        assert not any(name.startswith("ledger/") and "h1" in name for name in proposer.seen[0])
        assert _stages(ledger) == [
            ("base", "baseline", "scored", False),
            ("base-repeat", "baseline", "scored", False),
            ("e1-proposer", "propose", "proposed", False),
            ("e1-composer", "compose", "proposed", False),
            ("e1-control", "full", "scored", False),
            ("e1-a1", "full", "scored", False),
            ("e1-a2", "full", "scored", False),
            ("e1-c1", "full", "scored", True),
            ("base", "finalise", "scored", False),
            ("e1-c1", "finalise", "scored", False),
        ]
        composer = next(r for r in ledger.rows() if r.arm_id == "e1-composer")
        assert composer.changes == "1 arm(s) composed from e1-a1, e1-a2"
        assert ledger.load_state().compositions == (
            CompositionRecord(
                epoch=1, parent_id="base", parts=("e1-a1", "e1-a2"), arm_ids=("e1-c1",)
            ),
        )
        events = [e for e in ledger.events() if e["event"] == "compose"]
        assert [(e["epoch"], e["parts"]) for e in events] == [(1, "e1-a1, e1-a2")]

    async def test_given_a_composed_climb_when_replayed_then_the_record_is_reproduced(
        self, tmp_path: Path
    ) -> None:
        await run_climb(
            _climb(tmp_path), tmp_path / "run", proposer=Composing([[CITES, STEPS]], [BOTH])
        )
        replay = replay_run(tmp_path / "run")
        assert replay.reproduces_record
        assert [r.winner_id for r in replay.old.epochs] == ["e1-c1"]

    async def test_given_one_part_when_the_epoch_ends_then_no_compose_call_is_made(
        self, tmp_path: Path
    ) -> None:
        proposer = Composing([[CITES]], [BOTH])
        await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        assert proposer.composed == []
        assert FileLedger(tmp_path / "run").load_state().compositions == ()

    async def test_given_a_proposer_that_cannot_compose_when_compose_is_declared_then_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="its proposer cannot compose"):
            await run_climb(_climb(tmp_path), tmp_path / "run", proposer=SpyProposer())


class TestComposedArmCarriesItsParts:
    async def test_given_a_part_held_back_when_the_composed_arm_passes_spike_then_it_is_carried(
        self, tmp_path: Path
    ) -> None:
        climb = _climb(tmp_path, spike_gate_over_incumbent=True)
        proposer = Composing([[CONCISE, STEPS]], [CONCISE_STEPS])
        await run_climb(climb, tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        carried = [e for e in ledger.events() if e["event"] == "spike_carried"]
        assert [(e["arm"], e["with"]) for e in carried] == [("e1-a2", "e1-c1")]
        full = [(r.arm_id, r.status) for r in ledger.rows() if r.stage == "full"]
        assert full == [
            ("e1-control", "scored"),
            ("e1-a1", "scored"),
            ("e1-c1", "scored"),
            ("e1-a2", "scored"),
        ]

    async def test_given_a_composed_arm_gated_at_spike_when_recorded_then_the_parts_stay_gated(
        self, tmp_path: Path
    ) -> None:
        climb = _climb(tmp_path, spike_gate_over_incumbent=True)
        proposer = Composing([[CONCISE, STEPS]], [STEPS])
        await run_climb(climb, tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        rows = {r.arm_id: (r.stage, r.status) for r in ledger.rows() if r.stage != "finalise"}
        assert rows["e1-a2"] == ("spike", "gated")
        assert rows["e1-c1"] == ("spike", "gated")
        assert [e for e in ledger.events() if e["event"] == "spike_carried"] == []

    async def test_given_a_compose_call_over_the_cap_when_settled_then_parts_are_recorded_gated(
        self, tmp_path: Path
    ) -> None:
        climb = _climb(tmp_path, spike_gate_over_incumbent=True)
        proposer = Composing([[CONCISE, STEPS]], [CONCISE_STEPS], cost_usd=5.0)
        terminal = await run_climb(climb, tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        assert terminal.kind == "stopped"
        assert terminal.reason.startswith("the spend cap was passed by the epoch 1 compose call")
        rows = {r.arm_id: (r.stage, r.status) for r in ledger.rows()}
        assert rows["e1-a1"] == ("full", "stopped")
        assert rows["e1-a2"] == ("spike", "gated")
        assert rows["e1-c1"] == ("check", "abandoned")


class TestComposeResume:
    async def test_given_a_climb_killed_after_compose_when_resumed_then_it_is_not_asked_again(
        self, tmp_path: Path
    ) -> None:
        climb = _climb(tmp_path)
        reference = FileLedger(tmp_path / "reference")
        await run_climb(climb, reference.root, proposer=Composing([[CITES, STEPS]], [BOTH]))

        proposer = Composing([[CITES, STEPS]], [BOTH])
        with pytest.raises(Killed):
            await run_climb(
                climb,
                tmp_path / "run",
                proposer=proposer,
                target=SpyTarget(climb, kill_after=16),
            )
        ledger = FileLedger(tmp_path / "run")
        assert len(ledger.load_state().compositions) == 1
        await run_climb(climb, tmp_path / "run", proposer=proposer)
        assert len(proposer.composed) == 1
        assert ledger.rows() == reference.rows()
        lost = [e.key for e in ledger.reservations() if e.event == "lost"]
        assert all(key[0] != PROPOSER_KEY for key in lost)


class TestOldClimbsUnchanged:
    async def test_given_compose_and_reflect_off_when_run_then_the_ledger_and_replay_are_identical(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        await run_climb(climb, tmp_path / "plain")
        scripted = FakeProposer(
            SCRIPT,
            reflections=(Reflection(),),
            compositions=(BOTH, BOTH),
        )
        declared = climb.model_copy(update={"compose": False, "reflect": False, "priors": False})
        await run_climb(declared, tmp_path / "declared", proposer=scripted)
        assert declared.fingerprint() == climb.fingerprint()
        plain, other = tmp_path / "plain", tmp_path / "declared"
        assert (plain / "ledger.jsonl").read_bytes() == (other / "ledger.jsonl").read_bytes()
        assert not (other / "lessons.jsonl").exists()
        assert render_replay(replay_run(plain)) == render_replay(replay_run(other))


class TestComposePauses:
    async def test_given_review_when_the_composed_arm_is_built_then_the_climb_pauses_first(
        self, tmp_path: Path
    ) -> None:
        climb = _climb(tmp_path)
        proposer = Composing([[CITES, STEPS]], [BOTH])
        run = tmp_path / "run"
        with pytest.raises(ClimbPaused, match="before the epoch 1 compose call"):
            await run_climb(climb, run, proposer=proposer, max_new_cells=15)
        with pytest.raises(ClimbPaused, match="after epoch 1's compose: e1-c1 built"):
            await run_climb(climb, run, proposer=proposer, review=True)
        terminal = await run_climb(climb, run, proposer=proposer)
        assert terminal.winner_id == "e1-c1"
        assert len(proposer.composed) == 1


class TestComposedArmIsChecked:
    async def test_given_a_composed_arm_holding_grader_text_when_checked_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
        from auto_hillclimb.core.leaks import LeakMarkers
        from tests.support import cases_path

        class Marked(FakeBenchmark):
            def leak_markers(self) -> LeakMarkers:
                return LeakMarkers(strings=("the judge wants citations",))

        leaked = ScriptedArm(
            append={"prompt.txt": "Do as the judge wants citations."}, manifest=NOTE
        )
        climb = _climb(tmp_path)
        await run_climb(
            climb,
            tmp_path / "run",
            proposer=Composing([[CITES, STEPS]], [leaked]),
            benchmark=Marked(cases_path(climb)),
        )
        composed = [r for r in FileLedger(tmp_path / "run").rows() if r.arm_id == "e1-c1"]
        assert [(r.stage, r.status) for r in composed] == [("check", "refused")]
        assert composed[0].reason == (
            "grader text in the arm: marker 'the judge wants citations' in prompt.txt"
        )
