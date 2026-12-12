"""Invariants 3 and 6 for a simulated owner that calls a model: each turn after the start is
reserved against the climb's cap at the choke point, settled, recorded in
``owner-calls.jsonl``, and given again instead of asked when a resumed climb shows the same
view. An owner that never calls a model is not metered at all."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.decisions import (
    OwnerInstruction,
    OwnerRule,
    OwnerTurn,
    OwnerView,
    SimulatedAnswer,
    SimulatedMessage,
)
from auto_hillclimb.core.types import CellKey, Climb
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.standing import spent_usd
from auto_hillclimb.steering.interactive import simulate
from auto_hillclimb.steering.interactive.simulate import SimulationResult
from auto_hillclimb.steering.workflow import climb_gate
from tests.api.test_interactive_cli import climb_yaml
from tests.support import Killed

RULES = (OwnerRule(kind="review_arms", answer="approve"),)


class CostlyOwner:
    """Approves every ask it is shown by rule 0 and reports a cost for every turn."""

    def __init__(
        self,
        *,
        cost_usd: float = 0.05,
        estimate_usd: float | None = 0.05,
        fail: bool = False,
        killed: bool = False,
    ) -> None:
        self._killed = killed
        self._cost = cost_usd
        self._estimate = estimate_usd
        self._fail = fail
        self.views: list[OwnerView] = []

    @property
    def instruction(self) -> OwnerInstruction:
        return OwnerInstruction(name="costly", rules=RULES)

    @property
    def estimate_usd(self) -> float | None:
        return self._estimate

    async def turn(self, view: OwnerView) -> OwnerTurn:
        self.views.append(view)
        if self._killed and view.phase != "start":
            raise Killed
        if self._fail and view.phase != "start":
            raise RuntimeError("the model said nothing")
        answers = tuple(SimulatedAnswer(ask_id=a.id, answer="approve", rule=0) for a in view.asks)
        return OwnerTurn(answers=answers, cost_usd=self._cost if view.phase != "start" else None)

    def watch(self, key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]:
        return ()


async def drive_with(tmp: Path, owner: CostlyOwner, **budget: float) -> SimulationResult:
    climb = load_climb(climb_yaml(tmp, max_epochs=1))
    if budget:
        climb = climb.model_copy(update={"budget": climb.budget.model_copy(update=budget)})
    built = compose(climb)
    runs = tmp / "runs"
    return await simulate(
        climb,
        owner,
        run_dir=runs / climb.id,
        runs_dir=runs,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
    )


def the_climb(tmp: Path) -> Climb:
    return FileLedger(tmp / "runs" / "owner-climb").load_climb()


class TestOwnerTurnsAreMetered:
    async def test_given_an_owner_that_costs_when_it_drives_then_each_turn_is_reserved_and_recorded(
        self, tmp_path: Path
    ) -> None:
        owner = CostlyOwner()
        result = await drive_with(tmp_path, owner)
        run = tmp_path / "runs" / "owner-climb"
        assert result.terminal is not None and result.terminal.kind == "reported"
        calls = OwnerRecord(run).owner_calls()
        # The start is never metered; the review pause and the end are.
        assert [(c.n, c.cost_usd, c.error) for c in calls] == [(1, 0.05, None), (2, 0.05, None)]
        assert [v.phase for v in owner.views] == ["start", "paused", "ended"]
        owner_journal = [
            (e.event, e.key, e.amount)
            for e in FileLedger(run).reservations()
            if e.key[0] == "owner"
        ]
        assert owner_journal == [
            ("open", ("owner", "turn-1", 0), 0.05),
            ("close", ("owner", "turn-1", 0), 0.05),
            ("open", ("owner", "turn-2", 0), 0.05),
            ("close", ("owner", "turn-2", 0), 0.05),
        ]
        ledger = FileLedger(run)
        cells = sum(c.cost_usd for c in ledger.case_results())
        assert round(spent_usd(ledger), 6) == round(cells + 0.1, 6)
        assert round(climb_gate(the_climb(tmp_path), run).spent_usd, 6) == round(cells + 0.1, 6)

    async def test_given_a_recorded_turn_when_the_same_view_is_shown_again_then_no_call_is_made(
        self, tmp_path: Path
    ) -> None:
        await drive_with(tmp_path, CostlyOwner())
        run = tmp_path / "runs" / "owner-climb"
        before = (run / "owner-calls.jsonl").read_text("utf-8")
        again = CostlyOwner()
        result = await drive_with(tmp_path, again)
        assert result.terminal is not None
        assert [v.phase for v in again.views] == ["start"]
        assert (run / "owner-calls.jsonl").read_text("utf-8") == before

    async def test_given_a_cap_that_cannot_cover_a_turn_when_due_then_the_owner_stops_uncalled(
        self, tmp_path: Path
    ) -> None:
        owner = CostlyOwner(estimate_usd=5.0)
        result = await drive_with(tmp_path, owner)
        assert [v.phase for v in owner.views] == ["start"]
        assert result.log[-1] == (
            "the simulated owner stopped: the climb's cap cannot cover the simulated owner's "
            "next turn"
        )
        assert OwnerRecord(tmp_path / "runs" / "owner-climb").owner_calls() == []
        assert [a.subject for a in result.pending] == ["e1-a1", "e1-a2"]

    async def test_given_an_owner_that_raises_when_called_then_it_is_charged_and_stops(
        self, tmp_path: Path
    ) -> None:
        result = await drive_with(tmp_path, CostlyOwner(estimate_usd=0.07, fail=True))
        (call,) = OwnerRecord(tmp_path / "runs" / "owner-climb").owner_calls()
        assert (call.n, call.turn, call.cost_usd, call.error) == (
            1,
            None,
            0.07,
            "RuntimeError: the model said nothing",
        )
        assert result.log[-1] == (
            "the simulated owner's turn failed and was charged: "
            "RuntimeError: the model said nothing"
        )

    async def test_given_an_owner_that_calls_no_model_when_it_drives_then_nothing_is_metered(
        self, tmp_path: Path
    ) -> None:
        result = await drive_with(tmp_path, CostlyOwner(cost_usd=0.0, estimate_usd=None))
        run = tmp_path / "runs" / "owner-climb"
        assert result.terminal is not None
        assert not (run / "owner-calls.jsonl").exists()
        assert [e for e in FileLedger(run).reservations() if e.key[0] == "owner"] == []

    async def test_given_a_turn_lost_in_flight_when_resumed_then_it_is_charged_and_asked_again(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(Killed):
            await drive_with(tmp_path, CostlyOwner(killed=True))
        resumed = CostlyOwner()
        result = await drive_with(tmp_path, resumed)
        run = tmp_path / "runs" / "owner-climb"
        assert result.terminal is not None
        owner_journal = [
            (e.event, e.key[1]) for e in FileLedger(run).reservations() if e.key[0] == "owner"
        ]
        assert owner_journal == [
            ("open", "turn-1"),
            ("lost", "turn-1"),
            ("open", "turn-1"),
            ("close", "turn-1"),
            ("open", "turn-2"),
            ("close", "turn-2"),
        ]
        ledger = FileLedger(run)
        cells = sum(c.cost_usd for c in ledger.case_results())
        assert round(spent_usd(ledger), 6) == round(cells + 0.05 + 0.1, 6)
