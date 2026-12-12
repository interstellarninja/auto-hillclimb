"""Whole climbs on fakes under each topology: a terminal, a replay that reproduces it, a resume
that writes the same ledger, the noise bar and the held-out check."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeFault
from auto_hillclimb.core.types import Climb, Terminal, Topology
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.replay import replay_run
from tests.support import CITES, CONCISE, STEPS, Killed, SpyTarget, appends, make_climb, run_climb

TOPOLOGIES: tuple[Topology, ...] = ("race", "line", "archive", "frontier")

#: Two slots an epoch for every topology but the line, which takes the first of each.
SCRIPT: tuple[tuple[ScriptedArm, ...], ...] = (
    (CONCISE, appends("Never guess.")),
    (CITES, appends("Be polite.")),
    (STEPS, appends("Use plain words.")),
)


def declare(tmp: Path, topology: Topology, *, max_epochs: int = 3) -> Climb:
    climb = make_climb(tmp, max_epochs=max_epochs, arms_per_epoch=2)
    if topology == "line":
        return climb.model_copy(
            update={"topology": topology, "arms_per_epoch": 1, "control": False}
        )
    return climb.model_copy(update={"topology": topology})


class TestWholeClimb:
    @pytest.mark.parametrize("topology", TOPOLOGIES)
    async def test_given_a_topology_when_a_climb_runs_then_it_ends_and_replays_to_its_terminal(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        run = tmp_path / "run"
        terminal = await run_climb(declare(tmp_path, topology), run, script=SCRIPT)
        assert terminal.kind == "reported"
        assert terminal.winner_id is not None
        replay = replay_run(run)
        assert (replay.reproduces_record, replay.changed) == (True, False)
        assert [r.parent_differs for r in replay.new.epochs] == [None, None, None]

    @pytest.mark.parametrize("topology", TOPOLOGIES)
    async def test_given_a_killed_climb_when_resumed_then_it_writes_the_uninterrupted_ledger(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        climb = declare(tmp_path, topology)
        whole, cut = tmp_path / "whole", tmp_path / "cut"
        expected = await run_climb(climb, whole, script=SCRIPT)
        with pytest.raises(Killed):
            await run_climb(climb, cut, script=SCRIPT, target=SpyTarget(climb, kill_after=12))
        assert await run_climb(climb, cut, script=SCRIPT) == expected
        once, twice = FileLedger(whole), FileLedger(cut)
        assert twice.rows() == once.rows()
        assert twice.load_state().proposals == once.load_state().proposals


#: Five epochs: after epoch 3 nothing beats the incumbent, so a sampling topology can draw a
#: parent that is not it.
LONG: tuple[tuple[ScriptedArm, ...], ...] = (
    *SCRIPT,
    (appends("Be brief."), appends("Cite sources twice.")),
    (appends("Think first."), CITES),
)


class TestParents:
    @pytest.mark.parametrize(
        ("topology", "parents"),
        [
            ("race", ["base", "e1-a1", "e2-a1", "e3-a1", "e3-a1"]),
            ("line", ["base", "e1-a1", "e2-a1", "e3-a1", "e3-a1"]),
            ("archive", ["base", "e1-a1", "e2-a1", "e3-a1", "e2-a1"]),
            ("frontier", ["base", "e1-a1", "e2-a1", "e3-a1", "e4-a2"]),
        ],
    )
    async def test_given_a_topology_when_a_climb_runs_then_its_epochs_start_from_its_parents(
        self, tmp_path: Path, topology: Topology, parents: list[str]
    ) -> None:
        run = tmp_path / "run"
        terminal = await run_climb(declare(tmp_path, topology, max_epochs=5), run, script=LONG)
        ledger = FileLedger(run)
        state = ledger.load_state()
        assert [p.parent_id for p in state.proposals] == parents
        # Whatever the parent, every epoch is compared with the incumbent.
        incumbents = [s.prior_incumbent_id for s in state.selections]
        assert incumbents == ["base", "e1-a1", "e2-a1", "e3-a1", "e3-a1"]
        assert terminal.winner_id == "e3-a1"
        # A control reruns the incumbent: none in a line, none when the parent is another arm.
        controls = sorted({r.epoch for r in ledger.rows() if r.kind == "control"})
        assert controls == [
            n
            for n, (parent, incumbent) in enumerate(zip(parents, incumbents, strict=True), 1)
            if topology != "line" and parent == incumbent
        ]
        replay = replay_run(run)
        assert (replay.reproduces_record, replay.changed) == (True, False)
        assert [r.parent_differs for r in replay.new.epochs] == [None] * 5


class TestSpikeGateAgainstTheParent:
    async def test_given_a_drawn_parent_when_the_spike_stage_runs_then_arms_must_beat_the_parent(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = declare(tmp_path, "archive", max_epochs=5).model_copy(
            update={"spike_gate_over_incumbent": True}
        )
        await run_climb(climb, run, script=LONG)
        ledger = FileLedger(run)
        assert [p.parent_id for p in ledger.load_state().proposals][4] == "e1-a1"
        fifth = [
            (r.arm_id, r.stage, r.status, r.reason)
            for r in ledger.rows()
            if r.epoch == 5 and r.stage != "finalise"
        ]
        # The incumbent e2-a1 scores 1.0 on the spike case; the drawn parent e1-a1 scores 2/3.
        # e5-a2 scores 1.0: over its parent, so it reaches the full run.
        assert fifth == [
            ("e5-proposer", "propose", "proposed", ""),
            (
                "e5-a1",
                "spike",
                "gated",
                "not over the base: spike-run reward 0.6667 against the base's 0.6667 on the "
                "same cases",
            ),
            ("e5-a2", "full", "scored", ""),
        ]


class TestNoiseBar:
    @pytest.mark.parametrize("topology", TOPOLOGIES)
    async def test_given_a_lead_inside_the_noise_when_a_climb_runs_then_it_is_not_kept(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        climb = declare(tmp_path, topology, max_epochs=1)
        (Path(climb.surface.root) / "prompt.txt").write_text(
            "Answer the question that is asked.\nShow your steps.\n", "utf-8"
        )
        # The repeat loses "steps" on c2 and c3: the noise reading is (1/2 + 1/3) / 3.
        noisy = [
            FakeFault(kind="omit", case=case, arm="base-repeat", keyword="show your steps")
            for case in ("c2", "c3")
        ]
        # "Be concise." gains 1/3 on c1 and on c3: a lead of 2/9, inside that reading.
        run = tmp_path / "run"
        terminal = await run_climb(climb, run, script=[[CONCISE]], faults=noisy)
        state = FileLedger(run).load_state()
        assert state.noise_reading == pytest.approx(5 / 18)
        lead = state.selections[0].standings[-1]
        assert lead.arm_id == "e1-a1"
        assert lead.lead == pytest.approx(2 / 9)
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")


class TestHeldOut:
    @pytest.mark.parametrize("topology", TOPOLOGIES)
    async def test_given_a_kept_arm_the_held_out_set_does_not_confirm_when_run_then_no_winner(
        self, tmp_path: Path, topology: Topology
    ) -> None:
        run = tmp_path / "run"
        climb = declare(tmp_path, topology, max_epochs=1)
        unconfirmed = FakeFault(kind="omit", case="h1", arm="e1-a1", keyword="cite")
        terminal = await run_climb(climb, run, script=[[CITES]], faults=[unconfirmed])
        assert terminal == Terminal(
            kind="reported",
            reason=(
                "e1-a1 cleared the noise reading and did not beat the base on the held-out "
                "set (0.0000 against 0.0000), so it is not the winner"
            ),
        )
        assert [s.winner_id for s in FileLedger(run).load_state().selections] == ["e1-a1"]
