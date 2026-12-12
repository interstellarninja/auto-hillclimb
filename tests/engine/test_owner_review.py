"""The owner's part in an epoch, and a target's own check of an arm: the pause for review, a
refusal after it, the epoch the climb is ended on, and what a proposer is and is not shown."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.core.errors import ArmRefused, ClimbPaused
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    Limits,
    ProposerBrief,
    ProposerResult,
    RunOutcome,
    Variant,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run
from tests.support import (
    CITES,
    CONCISE,
    STEPS,
    SpyProposer,
    SpyTarget,
    make_climb,
    run_climb,
)


class CheckingTarget(SpyTarget):
    """A target with a check of its own: it refuses an arm that tells the agent to be concise,
    says what it checked of every other arm, and reports a fact about each run."""

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        variant = await super().build(base, arm, dest)
        text = (dest / "prompt.txt").read_text("utf-8")
        if "Be concise." in text:
            raise ArmRefused("its own tests failed: 1 failed, 2 passed")
        if arm.kind != "candidate":
            return variant
        return variant.model_copy(update={"handle": {**variant.handle, "checks": "3 passed"}})

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        outcome = await super().run_case(variant, case, limits)
        facts = {"wrote_a_file": variant.arm_id != "base", "epochs_used": 3}
        return outcome.model_copy(update={"facts": facts})


class LookingProposer(SpyProposer):
    """Records the text of every read-only file its working copy held."""

    def __init__(self, script: list[list[object]]) -> None:
        super().__init__(script)  # type: ignore[arg-type]
        self.texts: list[dict[str, str]] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        self.texts.append(
            {
                path.relative_to(workcopy).as_posix(): path.read_text("utf-8")
                for path in sorted(workcopy.rglob("*"))
                if path.is_file() and "arms" not in path.relative_to(workcopy).parts[:1]
            }
        )
        return await super().propose(workcopy, brief, n)


def one_epoch(tmp_path: Path, **more: object) -> Climb:
    return make_climb(tmp_path, max_epochs=1, **more)  # type: ignore[arg-type]


class TestTargetCheck:
    async def test_given_an_arm_the_target_refuses_when_the_climb_runs_then_it_is_never_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        target = CheckingTarget(climb)
        await run_climb(climb, run, script=[[CITES, CONCISE]], target=target)
        rows = {row.arm_id: row for row in FileLedger(run).rows()}
        assert (rows["e1-a2"].stage, rows["e1-a2"].status, rows["e1-a2"].reason) == (
            "check",
            "refused",
            "its own tests failed: 1 failed, 2 passed",
        )
        assert (rows["e1-a2"].cells, rows["e1-a2"].cost_usd) == (0, 0.0)
        assert not [key for key in target.ran if key[0] == "e1-a2"]

    async def test_given_an_arm_the_target_checked_when_recorded_then_its_row_says_what_was_found(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        await run_climb(climb, run, script=[[CITES]], target=CheckingTarget(climb))
        rows = {row.arm_id: row for row in FileLedger(run).rows()}
        assert (rows["e1-a1"].checks, rows["base"].checks) == ("3 passed", "")

    async def test_given_runs_with_facts_when_reported_then_each_fact_is_a_column(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        await run_climb(climb, run, script=[[CITES]], target=CheckingTarget(climb))
        lines = report_run(run).splitlines()
        head = lines.index("runs (what the target observed, one line per run):")
        assert lines[head + 1].split() == [
            "arm",
            "case",
            "trial",
            "split",
            "wrote_a_file",
            "epochs_used",
            "criteria",
            "cost",
            "$",
            "wall",
            "s",
            "status",
        ]
        first = ["base", "c1", "0", "spike", "no", "3", "1/3", "0.0110", "0", "scored"]
        assert lines[head + 2].split() == first
        arm_row = next(line for line in lines[head:] if line.startswith("e1-a1"))
        assert arm_row.split()[4:6] == ["yes", "3"]
        table = next(line for line in lines if line.startswith("arm ") and "checks" in line)
        assert table.split()[-2:] == ["checks", "note"]


class TestReview:
    async def test_given_review_when_a_epoch_is_built_then_it_pauses_before_any_arm_runs(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        target = SpyTarget(climb)
        with pytest.raises(ClimbPaused, match=r"paused for review after epoch 1's check"):
            await run_climb(climb, run, script=[[CITES, STEPS]], target=target, review=True)
        ledger = FileLedger(run)
        assert {key[0] for key in target.ran} == {"base", "base-repeat"}
        assert ledger.load_state().terminal is None
        assert (run / "arms" / "e1-a1" / "patch.diff").read_text("utf-8").count("+Always cite") == 1

    async def test_given_an_arm_refused_after_review_when_resumed_then_it_is_a_row_and_never_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        target = SpyTarget(climb)
        with pytest.raises(ClimbPaused):
            await run_climb(climb, run, script=[[CITES, STEPS]], target=target, review=True)
        refusals = {"e1-a2": "the notice says to stop"}
        await run_climb(climb, run, script=[[CITES, STEPS]], target=target, owner_refusals=refusals)
        rows = {row.arm_id: row for row in FileLedger(run).rows()}
        assert (rows["e1-a2"].status, rows["e1-a2"].reason) == (
            "refused",
            "refused by the owner on reading the diff: the notice says to stop",
        )
        assert rows["e1-a1"].status == "scored"
        assert not [key for key in target.ran if key[0] == "e1-a2"]
        assert FileLedger(run).load_state().owner_refusals == refusals

    async def test_given_review_when_the_arms_have_already_run_then_it_does_not_pause_again(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = one_epoch(tmp_path)
        with pytest.raises(ClimbPaused):
            await run_climb(climb, run, script=[[CITES]], max_new_cells=7)
        terminal = await run_climb(climb, run, script=[[CITES]], review=True)
        assert terminal.kind == "reported"


class TestLastEpoch:
    async def test_given_two_declared_epochs_when_ended_after_the_first_then_one_proposer_call(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=2)
        proposer = SpyProposer([[CITES], [STEPS]])
        terminal = await run_climb(climb, run, proposer=proposer, last_epoch=1)
        assert (terminal.kind, proposer.epochs) == ("reported", [1])
        events = [json.loads(line) for line in (run / "events.jsonl").read_text().splitlines()]
        cut = next(event for event in events if event["event"] == "epochs_cut")
        assert (cut["last_epoch"], cut["declared"]) == (1, 2)


class TestWhatTheProposerIsShown:
    async def test_given_a_second_epoch_when_proposing_then_the_earlier_diffs_are_there_to_read(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=2)
        proposer = LookingProposer([[CITES, CONCISE], [STEPS]])
        await run_climb(climb, run, proposer=proposer, target=CheckingTarget(climb))
        first, second = proposer.texts
        assert not [name for name in first if name.startswith("attempts/")]
        assert "+Be concise." in second["attempts/e1-a2.diff"]
        assert "its own tests failed: 1 failed, 2 passed" in second["ledger/ledger.jsonl"]

    async def test_given_judge_reasons_withheld_when_proposing_then_no_reason_is_in_the_copy(
        self, tmp_path: Path
    ) -> None:
        shown, blind = tmp_path / "shown", tmp_path / "blind"
        climb = make_climb(shown, max_epochs=1)
        open_proposer = LookingProposer([[CITES]])
        await run_climb(climb, shown / "run", proposer=open_proposer)
        withheld = make_climb(blind, max_epochs=1).model_copy(update={"judge_reasons": False})
        blind_proposer = LookingProposer([[CITES]])
        await run_climb(withheld, blind / "run", proposer=blind_proposer)
        reason = "looked for 'cite sources'"
        assert reason in "".join(open_proposer.texts[0].values())
        assert reason not in "".join(blind_proposer.texts[0].values())
        assert "- cites (fail)\n" in "".join(blind_proposer.texts[0].values())
