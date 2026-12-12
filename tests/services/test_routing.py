from __future__ import annotations

from pathlib import Path

from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.routing import render_routing, route_run
from tests.steering.test_replay import cells, one_case_winner


class TestRouteRecordedClimb:
    def test_given_a_held_out_case_every_arm_fails_alike_when_routed_then_it_is_a_case_defect(
        self, tmp_path: Path
    ) -> None:
        run = one_case_winner(tmp_path, repeat_fails="c7")
        held = [
            r.model_copy(update={"reward": 0.0})
            for r in [
                *cells("base", cases=("h2",), split="held_out"),
                *cells("e1-a1", cases=("h2",), split="held_out"),
            ]
        ]
        for result in held:
            FileLedger(run).append_case(result)
        routing = route_run(run)
        assert [(r.epoch, [(c.case_id, c.route, c.signal) for c in r.cases]) for r in routing] == [
            (
                1,
                [("c1", "harness", "passed_elsewhere"), ("c7", "harness", "passed_elsewhere")],
            ),
            (
                None,
                [
                    ("c1", "harness", "passed_elsewhere"),
                    ("c7", "harness", "passed_elsewhere"),
                    ("h2", "case_defect", "same_failure_on_every_arm"),
                ],
            ),
        ]
        text = render_routing("test-climb", routing)
        assert text.splitlines()[0] == "climb      test-climb"
        assert "  h2  case_defect  same_failure_on_every_arm  6/6 cells  base, e1-a1" in text
