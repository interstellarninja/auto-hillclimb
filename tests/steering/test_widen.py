"""Widen on fakes: a climb narrowed by ``case_ids`` hands its winner (else its promoted leader)
to a child climb on every case or a declared wider set; the child is an ordinary climb, and
each report names the other. Refused while the parent runs, when it runs every case already,
when it has no arm to hand on, and when the child's cases are not wider."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.types import BASE_ARM_ID, BASE_REPEAT_ARM_ID, Climb, WidenedFrom
from auto_hillclimb.services.decisions import DecisionRefused
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run
from auto_hillclimb.steering.widen import widen, widen_source
from tests.support import CITES, OUTSIDE, Killed, SpyTarget, make_climb, run_climb

NARROW = ("c1", "c2")


def narrowed(tmp: Path, *, case_ids: tuple[str, ...] = NARROW, **given: object) -> Climb:
    return make_climb(tmp, **given).model_copy(update={"id": "narrow", "case_ids": case_ids})  # type: ignore[arg-type]


def winner_prompt(run: Path, arm: str) -> str:
    return (FileLedger(run).variant_dir(arm) / "prompt.txt").read_text("utf-8")


class TestWiden:
    async def test_given_a_narrowed_winner_when_widened_then_the_child_runs_every_case_on_it(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        parent = narrowed(tmp_path, max_epochs=1)
        terminal = await run_climb(parent, runs / "narrow", script=[[CITES]])
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")
        text, path = widen(runs / "narrow", "wide")
        assert path == runs / "narrow" / "widen" / "wide" / "climb.yaml"
        assert text == f"wrote {path} from e1-a1 of narrow, on every case\n"
        child = load_climb(path)
        surface = path.parent / "surface"
        assert child == parent.model_copy(
            update={
                "id": "wide",
                "case_ids": (),
                "surface": parent.surface.model_copy(update={"root": str(surface.resolve())}),
                "widened_from": WidenedFrom(climb="narrow", arm_id="e1-a1", case_ids=NARROW),
            }
        )
        assert (surface / "prompt.txt").read_text("utf-8") == winner_prompt(
            runs / "narrow", "e1-a1"
        )
        assert await run_climb(child, runs / "wide", script=[[CITES]])
        ledger = FileLedger(runs / "wide")
        cells = ledger.case_results()
        assert [c.arm_id for c in cells][:6] == [BASE_ARM_ID] * 3 + [BASE_REPEAT_ARM_ID] * 3
        assert sorted({c.case_id for c in cells}) == ["c1", "c2", "c3", "h1"]
        assert (
            ledger.load_climb().benchmark_hash
            == FileLedger(runs / "narrow").load_climb().benchmark_hash
        )
        assert "widened    to wide\n" in report_run(runs / "narrow")
        assert "widened    from narrow e1-a1 on 2 case(s), to every case\n" in report_run(
            runs / "wide"
        )

    async def test_given_a_declared_wider_set_when_widened_then_the_child_runs_those_cases(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        await run_climb(narrowed(tmp_path, max_epochs=1), run, script=[[CITES]])
        text, path = widen(run, "wider", ["c1", "c2", "c3"])
        assert text == f"wrote {path} from e1-a1 of narrow, on 3 cases\n"
        assert load_climb(path).case_ids == ("c1", "c2", "c3")
        assert "widened    to wider (declared)\n" in report_run(run)

    async def test_given_a_stopped_climb_with_a_promoted_arm_when_widened_then_that_arm_is_handed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        terminal = await run_climb(
            narrowed(tmp_path, case_ids=("c1", "c2", "c3"), cap_usd=0.20), run
        )
        assert (terminal.kind, terminal.winner_id, terminal.leader_id) == (
            "stopped",
            None,
            "e1-a1",
        )
        assert widen_source(run) == WidenedFrom(
            climb="narrow", arm_id="e1-a1", case_ids=("c1", "c2", "c3")
        )
        _, path = widen(run, "wide")
        assert (path.parent / "surface" / "prompt.txt").read_text("utf-8") == winner_prompt(
            run, "e1-a1"
        )


class TestWidenRefuses:
    async def test_given_a_climb_still_running_when_widened_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        climb = narrowed(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=2))
        with pytest.raises(DecisionRefused, match=r"^narrow has not ended$"):
            widen(run, "wide")
        assert not (run / "widen").exists()

    async def test_given_a_climb_on_every_case_when_widened_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        await run_climb(narrowed(tmp_path, case_ids=(), max_epochs=1), run, script=[[CITES]])
        with pytest.raises(DecisionRefused, match="runs every case already"):
            widen(run, "wide")

    async def test_given_no_winner_and_no_promoted_arm_when_widened_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        terminal = await run_climb(narrowed(tmp_path, max_epochs=1), run, script=[[OUTSIDE]])
        assert (terminal.winner_id, terminal.leader_id) == (None, None)
        with pytest.raises(DecisionRefused, match="no winner and no promoted arm to widen"):
            widen(run, "wide")

    @pytest.mark.parametrize("case_ids", [["c1", "c2"], ["c1", "c3"]])
    async def test_given_cases_no_wider_when_widened_then_nothing_is_written(
        self, tmp_path: Path, case_ids: list[str]
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        await run_climb(narrowed(tmp_path, max_epochs=1), run, script=[[CITES]])
        with pytest.raises(
            DecisionRefused,
            match=r"^the child is no valid climb: a climb widened from narrow runs every case "
            r"or more cases than its 2: case_ids must hold all of them and more$",
        ):
            widen(run, "wide", case_ids)
        assert not (run / "widen").exists()

    async def test_given_its_own_id_or_a_written_child_when_widened_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "runs" / "narrow"
        await run_climb(narrowed(tmp_path, max_epochs=1), run, script=[[CITES]])
        with pytest.raises(DecisionRefused, match="needs an id of its own"):
            widen(run, "narrow")
        widen(run, "wide")
        with pytest.raises(DecisionRefused, match="exists already"):
            widen(run, "wide")
