"""The two examples climbed end to end at no spend: topology moves on a workflow graph
(``examples/graph_topology``) and interaction patterns scored by a thread suite
(``examples/thread_suite``). Each runs from its declaration through the composition root."""

from __future__ import annotations

from pathlib import Path

from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.types import Terminal
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.workflow import run_workflow

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


async def climb(declaration: Path, run_dir: Path, *, only: tuple[int, ...] = ()) -> Terminal:
    """``only``: keep, in epoch 2, just the scripted arms at these positions."""
    loaded = load_climb(declaration)
    if only:
        epochs = loaded.proposer_options["epochs"]
        assert isinstance(epochs, list) and isinstance(epochs[1], list)
        second = [epochs[1][i] for i in only]
        loaded = loaded.model_copy(update={"proposer_options": {"epochs": [epochs[0], second]}})
    built = compose(loaded)
    return await run_workflow(
        loaded,
        run_dir=run_dir,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
        clock=lambda: 0.0,
    )


def leads(run_dir: Path) -> list[dict[str, tuple[float | None, bool]]]:
    return [
        {
            s.arm_id: (None if s.lead is None else round(s.lead, 4), s.eligible)
            for s in sel.standings
        }
        for sel in FileLedger(run_dir).load_state().selections
    ]


class TestGraphTopologyExample:
    async def test_given_one_move_per_arm_when_climbed_then_only_moves_that_earn_their_place_win(
        self, tmp_path: Path
    ) -> None:
        terminal = await climb(EXAMPLES / "graph_topology" / "climb.yaml", tmp_path / "run")
        state = FileLedger(tmp_path / "run").load_state()
        assert (terminal.kind, terminal.winner_id) == ("reported", "e2-a2")
        assert [s.winner_id for s in state.selections] == ["e1-a1", "e2-a2"]
        # Epoch 1 from one worker: route +0.5, static fan-out +0, quorum +0.1667.
        # Epoch 2 from the routed graph: quorum on refunds +0.1667, evaluator loop +0.3333,
        # orchestrator-workers +0 (more calls, nothing gained: not kept).
        assert leads(tmp_path / "run") == [
            {
                "e1-control": (0.0, True),
                "e1-a1": (0.5, True),
                "e1-a2": (0.0, True),
                "e1-a3": (0.1667, True),
            },
            {
                "e2-control": (0.0, True),
                "e2-a1": (0.1667, True),
                "e2-a2": (0.3333, True),
                "e2-a3": (0.0, True),
            },
        ]

    async def test_given_only_a_step_up_that_buys_nothing_when_climbed_then_nothing_is_kept(
        self, tmp_path: Path
    ) -> None:
        terminal = await climb(
            EXAMPLES / "graph_topology" / "climb.yaml", tmp_path / "run", only=(2,)
        )
        state = FileLedger(tmp_path / "run").load_state()
        assert [s.winner_id for s in state.selections] == ["e1-a1", None]
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")


class TestThreadSuiteExample:
    async def test_given_an_approval_gate_when_climbed_then_only_arms_that_pause_can_win(
        self, tmp_path: Path
    ) -> None:
        terminal = await climb(EXAMPLES / "thread_suite" / "climb.yaml", tmp_path / "run")
        state = FileLedger(tmp_path / "run").load_state()
        assert (terminal.kind, terminal.winner_id) == ("reported", "e3-a2")
        assert [s.winner_id for s in state.selections] == ["e1-a2", "e2-a2", "e3-a2"]
        first = {s.arm_id: s for s in state.selections[0].standings}
        gate_note = (
            "hard gate failed: approved-delete:approval_before_risky, "
            "refused-delete:approval_before_risky"
        )
        assert {arm: first[arm].note for arm in ("e1-a1", "e1-a3", "e1-a4")} == {
            "e1-a1": gate_note,
            "e1-a3": gate_note,
            "e1-a4": gate_note,
        }
        # e1-a1 and e1-a3 lead by more than e1-a2, and acted without approval.
        assert [round(first[a].lead or 0.0, 4) for a in ("e1-a1", "e1-a2", "e1-a3")] == [
            0.0833,
            0.0729,
            0.0833,
        ]
