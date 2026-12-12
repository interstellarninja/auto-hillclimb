"""Cost class in the report: the graph example climbed with its ``graph`` component opened
shows each epoch's winner's lead per added model call; the same climb not opening it, and
every run directory written before components, report as before."""

from __future__ import annotations

from pathlib import Path

from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import calls_table, report_run
from auto_hillclimb.steering.workflow import run_workflow

GRAPH = Path(__file__).resolve().parents[2] / "examples" / "graph_topology" / "climb.yaml"


async def climbed(run_dir: Path, *, opened: bool) -> str:
    loaded = load_climb(GRAPH)
    if opened:
        surface = loaded.surface.model_copy(update={"components": ("graph",)})
        loaded = loaded.model_copy(update={"surface": surface})
    built = compose(loaded)
    await run_workflow(
        loaded,
        run_dir=run_dir,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
        clock=lambda: 0.0,
    )
    return report_run(run_dir)


class TestLeadPerAddedCall:
    async def test_given_the_graph_opened_when_reported_then_each_winner_shows_lead_per_call(
        self, tmp_path: Path
    ) -> None:
        report = await climbed(tmp_path / "run", opened=True)
        events = [e for e in FileLedger(tmp_path / "run").events() if e["event"] == "components"]
        assert events[-1]["opened"] == [
            {"name": "graph", "axis": "control", "cost_class": "adds_calls", "state_class": "none"}
        ]
        start = report.index("calls per cell")
        assert report[start:].split("\n\n")[0].splitlines() == [
            "calls per cell (graph can add model calls; base 1.00):",
            "arm    vs base  calls  added  lead per added call",
            "e1-a1  +0.5000  2.00   +1.00  +0.5000",
            "e2-a2  +0.8333  4.00   +3.00  +0.2778",
        ]

    async def test_given_the_same_climb_not_opening_it_when_reported_then_nothing_is_added(
        self, tmp_path: Path
    ) -> None:
        plain = await climbed(tmp_path / "plain", opened=False)
        assert "calls per cell" not in plain
        assert [
            e for e in FileLedger(tmp_path / "plain").events() if e["event"] == "components"
        ] == []

    def test_given_no_component_that_adds_calls_when_tabled_then_the_table_is_empty(self) -> None:
        assert calls_table((), (), ()) == []
