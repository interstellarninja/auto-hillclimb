"""A climb paused after the baseline is ended at no cost: ``last-epoch 0`` runs no epoch,
calls no proposer and scores no held-out cell, and its terminal says so."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.core.errors import ClimbPaused
from auto_hillclimb.core.thresholds import ENDED_AFTER_BASELINE
from auto_hillclimb.core.types import Climb, Terminal
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive import admit, drive, tell
from auto_hillclimb.steering.replay import replay_run
from tests.support import METER, SpyProposer, SpyTarget, cases_path, clock, make_climb, run_climb

T0 = datetime(2026, 12, 13, 9, tzinfo=UTC)
#: The base and its repeat on the three search cases: the cells of the baseline.
BASELINE_CELLS = 6
ENDED = Terminal(kind="reported", reason=ENDED_AFTER_BASELINE)


async def paused(tmp_path: Path) -> tuple[Climb, Path, SpyTarget, SpyProposer]:
    """A two-epoch climb paused after its baseline, before the first proposer call."""
    climb, run = make_climb(tmp_path, max_epochs=2), tmp_path / "run"
    target, proposer = SpyTarget(climb), SpyProposer()
    with pytest.raises(ClimbPaused, match="paused before the epoch 1 proposer call"):
        await run_climb(climb, run, target=target, proposer=proposer, max_new_cells=BASELINE_CELLS)
    assert len(target.ran) == BASELINE_CELLS
    return climb, run, target, proposer


def spent(run: Path) -> float:
    return sum(e.amount for e in FileLedger(run).reservations() if e.event == "close")


class TestEndedAfterTheBaseline:
    def test_the_reason_is_fixed(self) -> None:
        assert ENDED_AFTER_BASELINE == (
            "no epoch ran: the climb was ended after the baseline (last-epoch 0)"
        )

    async def test_given_a_climb_paused_after_the_baseline_when_ended_then_nothing_more_is_spent(
        self, tmp_path: Path
    ) -> None:
        climb, run, target, proposer = await paused(tmp_path)
        before = spent(run)
        terminal = await run_climb(climb, run, target=target, proposer=proposer, last_epoch=0)
        ledger = FileLedger(run)
        state = ledger.load_state()
        events = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]
        assert terminal == ENDED
        assert (len(target.ran), proposer.epochs, spent(run)) == (BASELINE_CELLS, [], before)
        assert [(row.arm_id, row.stage) for row in ledger.rows()] == [
            ("base", "baseline"),
            ("base-repeat", "baseline"),
        ]
        assert (state.proposals, state.held_out, state.terminal) == ((), {}, ENDED)
        assert [e["event"] for e in events][-2:] == ["epochs_cut", "terminal"]
        assert [e.key[0] for e in ledger.reservations()].count("proposer") == 0

    async def test_given_a_climb_ended_after_the_baseline_when_replayed_then_it_reproduces(
        self, tmp_path: Path
    ) -> None:
        climb, run, target, proposer = await paused(tmp_path)
        await run_climb(climb, run, target=target, proposer=proposer, last_epoch=0)
        replay = replay_run(run)
        assert (replay.reproduces_record, replay.changed) == (True, False)
        assert (replay.old.terminal, replay.new.terminal) == (ENDED, ENDED)

    async def test_given_a_new_climb_when_run_with_last_epoch_0_then_only_the_baseline_runs(
        self, tmp_path: Path
    ) -> None:
        climb, run = make_climb(tmp_path, max_epochs=2), tmp_path / "run"
        target, proposer = SpyTarget(climb), SpyProposer()
        terminal = await run_climb(climb, run, target=target, proposer=proposer, last_epoch=0)
        assert (terminal, len(target.ran), proposer.epochs) == (ENDED, BASELINE_CELLS, [])

    async def test_given_one_epoch_ended_after_it_when_no_arm_wins_then_held_out_runs_as_before(
        self, tmp_path: Path
    ) -> None:
        # Only a climb no epoch ran in skips the held-out stage: last-epoch 1 is unchanged.
        climb, run = make_climb(tmp_path, max_epochs=2), tmp_path / "run"
        target = SpyTarget(climb)
        terminal = await run_climb(
            climb, run, target=target, proposer=SpyProposer([[]]), last_epoch=1
        )
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert target.ran[-1] == ("base", "h1", 0)


class TestToldAtThePause:
    async def test_given_the_pause_when_told_last_epoch_0_then_the_next_run_ends_the_climb(
        self, tmp_path: Path
    ) -> None:
        climb, run, target, proposer = await paused(tmp_path)
        message = tell(run, "last-epoch 0", "enqueue", now=T0)
        late = tell(run, "note try citing sources", "enqueue", now=T0)
        result = await drive(
            climb,
            run_dir=run,
            target=target,
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=proposer,
            meter=METER,
            clock=clock,
            now=lambda: T0,
        )
        admissions = {a.message_id: (a.status, a.reason) for a in OwnerRecord(run).admissions()}
        assert (message.status, result.terminal) == ("queued", ENDED)
        assert (len(target.ran), proposer.epochs) == (BASELINE_CELLS, [])
        assert admissions == {
            message.id: ("applied", ""),
            late.id: (
                "rejected",
                "no epoch is left to join (the climb ends after epoch 0); use try, or a child "
                "climb",
            ),
        }

    async def test_given_last_epoch_0_applied_when_a_note_comes_later_then_no_epoch_is_left(
        self, tmp_path: Path
    ) -> None:
        climb, run, _, _ = await paused(tmp_path)
        record = OwnerRecord(run)
        tell(run, "last-epoch 0", "enqueue", now=T0)
        admit(record, climb, T0)
        tell(run, "note try citing sources", "enqueue", now=T0)
        (late,) = admit(record, climb, T0)
        assert (late.status, late.reason) == (
            "rejected",
            "no epoch is left to join (the climb ends after epoch 0); use try, or a child climb",
        )
