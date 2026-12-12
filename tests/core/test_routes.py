from __future__ import annotations

from auto_hillclimb.core.routes import floor_fell, on_route, route_scores
from auto_hillclimb.core.thresholds import held_out_verdict
from auto_hillclimb.core.types import Attempt, Budget, CaseResult, Climb, Route, Surface


def _cell(arm: str, case: str, route: Route, reward: float) -> CaseResult:
    return CaseResult(
        arm_id=arm,
        case_id=case,
        trial=0,
        route=route,
        split="held_out",
        status="scored",
        reward=reward,
    )


def _climb(route: Route) -> Climb:
    return Climb(
        id="c",
        target="fake",
        benchmark="fake",
        proposer="fake",
        route=route,
        surface=Surface(kind="prompt", root="h", include=("prompt.txt",)),
        reward_id="criterion_pass_rate",
        budget=Budget(cap_usd=1, max_epochs=1, case_timeout_s=1, cell_estimate_usd=0.1),
    )


BASE = [_cell("base", "b1", "blue", 0.0), _cell("base", "c1", "capabilities", 1.0)]
DROPS = [_cell("a", "b1", "blue", 1.0), _cell("a", "c1", "capabilities", 0.5)]


class TestRoutes:
    def test_given_cells_on_two_routes_when_scored_then_each_route_is_read_apart(self) -> None:
        assert route_scores(DROPS) == {"blue": 1.0, "capabilities": 0.5}
        assert on_route(DROPS, "blue") == (DROPS[0],)

    def test_given_an_arm_below_the_incumbent_on_another_route_when_read_then_the_floor_fell(
        self,
    ) -> None:
        assert floor_fell(DROPS, BASE, "blue") == ["capabilities 0.500 < 1.000"]
        assert floor_fell(DROPS, BASE, "capabilities") == []

    def test_given_cells_on_one_route_when_read_then_there_is_no_floor(self) -> None:
        only = [c for c in DROPS if c.route == "blue"]
        assert floor_fell(only, BASE[:1], "blue") == []

    def test_given_a_winner_that_drops_the_held_out_floor_when_confirmed_then_it_is_not(
        self,
    ) -> None:
        base = Attempt(
            arm_id="base",
            epoch=2,
            stage="finalise",
            status="scored",
            case_results=tuple(BASE),
            mean_reward=0.0,
        )
        won = Attempt(
            arm_id="a",
            epoch=2,
            stage="finalise",
            status="scored",
            case_results=tuple(DROPS),
            mean_reward=1.0,
        )
        assert held_out_verdict("a", base, won, _climb("blue")) == (
            "a cleared the noise reading and fell below the base on the held-out floor: "
            "capabilities 0.500 < 1.000, so it is not the winner"
        )
