from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.judge import JudgeReply, JudgeRequest
from auto_hillclimb.adapters.benchmarks.lab.scoring import CriterionScore, score_task
from auto_hillclimb.adapters.benchmarks.lab.task import LabTask, load_task
from auto_hillclimb.core.reward import CriterionPassRate
from auto_hillclimb.core.types import CaseResult, CriterionResult, UsageRow
from tests.lab_support import (
    CRITERIA,
    JUDGE_MODEL,
    MEMO,
    TASK_ID,
    CannedModel,
    make_judge,
    make_task,
    prose,
    reply,
    write_docx,
)

BORROWER, LEVERAGE, CURE, AMENDMENT = (str(c["title"]) for c in CRITERIA)


def task_and_run(tmp_path: Path, *, memo: bool = True, **changes: object) -> tuple[LabTask, Path]:
    task = load_task(make_task(tmp_path, TASK_ID, **changes), strict=False)
    run = tmp_path / "run"
    (run / "output").mkdir(parents=True)
    if memo:
        write_docx(run / "output" / MEMO)
    return task, run


def reward_of(criteria: tuple[CriterionScore, ...]) -> float:
    result = CaseResult(
        arm_id="base",
        case_id="c",
        trial=0,
        route="capabilities",
        split="full",
        status="scored",
        criteria=tuple(CriterionResult(id=c.criterion_id, verdict=c.verdict) for c in criteria),
    )
    return CriterionPassRate().compute(result)


class TestScoreTask:
    async def test_given_canned_verdicts_when_scored_then_both_figures_are_reported(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = CannedModel(
            {
                LEVERAGE: [reply("fail", "it says 3.10x")],
                CURE: [prose("No opinion."), prose("Still none.")],
            }
        )
        score = await score_task(task, run, make_judge(model))
        assert [(c.criterion_id, c.verdict, c.attempts) for c in score.criteria] == [
            ("C-001", "pass", 1),
            ("C-002", "fail", 1),
            ("C-003", "ungraded", 2),
            ("C-004", "pass", 1),
        ]
        assert (score.n_passed, score.n_failed, score.n_ungraded) == (2, 1, 1)
        assert (score.all_passed, score.score, score.criterion_pass_rate) == (False, 0.0, 0.5)
        assert reward_of(score.criteria) == 0.5
        assert score.criteria[2].ungraded_reason == (
            "the judge reply held no verdict that could be parsed"
        )
        assert score.headline() == (
            "banking-finance/check-covenant-memo: all_passed=no (0.0), criteria 2/4 (50.0%), "
            "failed 1, ungraded 1"
        )

    async def test_given_every_criterion_passing_when_scored_then_the_task_is_all_passed(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        score = await score_task(task, run, make_judge())
        assert (score.all_passed, score.score, score.criterion_pass_rate) == (True, 1.0, 1.0)

    async def test_given_five_judge_calls_when_scored_then_each_ones_tokens_and_cost_are_kept(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = CannedModel({CURE: [prose("Unsure."), reply("pass", tokens=(2000, 50))]})
        score = await score_task(task, run, make_judge(model))
        row = UsageRow(model=JUDGE_MODEL, role="judge", input_tokens=1000, output_tokens=100)
        assert score.criteria[0].usage == (row,)
        assert score.criteria[2].usage == (
            row,
            UsageRow(model=JUDGE_MODEL, role="judge", input_tokens=2000, output_tokens=50),
        )
        assert [c.cost_usd for c in score.criteria] == [0.0012, 0.0012, 0.0033, 0.0012]
        assert (len(score.usage), score.cost_usd) == (5, 0.0069)
        assert score.criteria[2].as_dict() == {
            "criterion_id": "C-003",
            "title": CURE,
            "verdict": "pass",
            "reasoning": "because",
            "deliverables": [MEMO],
            "judge_model": JUDGE_MODEL,
            "attempts": 2,
            "input_tokens": 3000,
            "cached_input_tokens": 0,
            "cache_write_tokens": 0,
            "output_tokens": 150,
            "cost_usd": 0.0033,
            "latency_ms": 0.0,
            "ungraded_reason": None,
        }
        summary = score.as_dict()
        assert (summary["judge_calls"], summary["judge_input_tokens"]) == (5, 6000)
        assert (summary["judge_output_tokens"], summary["judge_cost_usd"]) == (450, 0.0069)

    async def test_given_a_deliverable_when_scored_then_the_judge_reads_its_text_under_its_name(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = CannedModel()
        await score_task(task, run, make_judge(model))
        assert len({r.shared for r in model.requests}) == 1
        assert model.requests[0].shared.endswith(
            "## Task\nCheck a Covenant Memo — Deviation Analysis\n\n"
            "## Agent's Output\n"
            "## Agent Output: covenant-memo.docx\n"
            "# Covenant Memo\n\nThe Borrower is Harbour Mills LLC.\n\n"
            "- Leverage is 3.25x against a 3.50x limit.\n\n"
        )

    async def test_given_a_deliverable_under_another_name_when_scored_then_it_is_still_judged(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path, memo=False)
        write_docx(run / "output" / "final-memo.docx")
        score = await score_task(task, run, make_judge())
        assert (score.n_passed, score.failure_reason) == (4, None)
        assert score.resolution.inexact == {
            MEMO: ("final-memo.docx", "only file with a .docx extension")
        }


class TestScoreTaskWithoutAJudgeCall:
    async def test_given_no_deliverable_when_scored_then_it_is_a_scored_zero_with_no_call(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path, memo=False)
        model = CannedModel()
        score = await score_task(task, run, make_judge(model))
        assert model.requests == []
        assert [(c.verdict, c.reasoning) for c in score.criteria] == [
            ("fail", f"deliverable not found: {MEMO}")
        ] * 4
        assert (score.n_failed, score.criterion_pass_rate, score.cost_usd) == (4, 0.0, 0.0)
        assert reward_of(score.criteria) == 0.0
        assert score.failure_reason == (
            f"no deliverable produced; expected ['{MEMO}'], found nothing"
        )

    async def test_given_no_output_folder_at_all_when_scored_then_it_is_still_a_scored_zero(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path, memo=False)
        shutil.rmtree(run / "output")
        score = await score_task(task, run, make_judge())
        assert (score.n_failed, score.n_ungraded, score.score) == (4, 0, 0.0)

    async def test_given_a_deliverable_that_cannot_be_read_when_scored_then_it_is_ungraded(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path, memo=False)
        (run / "output" / MEMO).write_bytes(b"not a word file")
        model = CannedModel()
        score = await score_task(task, run, make_judge(model))
        assert model.requests == []
        assert {c.verdict for c in score.criteria} == {"ungraded"}
        assert score.criteria[0].ungraded_reason == (
            f"deliverable read error: (could not read {MEMO}: BadZipFile: File is not a zip file)"
        )
        assert reward_of(score.criteria) == 0.0

    async def test_given_one_of_two_deliverables_missing_when_scored_then_only_its_criteria_fail(
        self, tmp_path: Path
    ) -> None:
        sheet = {**CRITERIA[1], "deliverables": ["schedule.md"]}
        both = {**CRITERIA[2], "deliverables": [MEMO, "schedule.md"]}
        task, run = task_and_run(
            tmp_path,
            deliverables={MEMO: MEMO, "schedule.md": "schedule.md"},
            criteria=[CRITERIA[0], sheet, both],
        )
        model = CannedModel()
        score = await score_task(task, run, make_judge(model))
        assert [(c.criterion_id, c.verdict) for c in score.criteria] == [
            ("C-001", "pass"),
            ("C-002", "fail"),
            ("C-003", "pass"),
        ]
        assert score.criteria[1].reasoning == "deliverable not found: schedule.md"
        assert model.titles() == [BORROWER, CURE]
        assert model.requests[1].shared.endswith(
            "## Agent Output: schedule.md\n(File not found: schedule.md)\n\n"
        )
        assert score.failure_reason is None

    async def test_given_criteria_scoped_to_no_file_when_scored_then_they_read_every_output(
        self, tmp_path: Path
    ) -> None:
        unscoped = {**CRITERIA[0], "deliverables": []}
        task, run = task_and_run(tmp_path, criteria=[unscoped])
        (run / "output" / "notes.md").write_text("Side notes.", "utf-8")
        model = CannedModel()
        await score_task(task, run, make_judge(model))
        assert "## covenant-memo.docx\n# Covenant Memo" in model.requests[0].shared
        assert "## notes.md\nSide notes." in model.requests[0].shared

    async def test_given_unscoped_criteria_and_no_output_when_scored_then_they_fail_uncalled(
        self, tmp_path: Path
    ) -> None:
        unscoped = {**CRITERIA[0], "deliverables": []}
        task, run = task_and_run(tmp_path, memo=False, deliverables={}, criteria=[unscoped])
        model = CannedModel()
        score = await score_task(task, run, make_judge(model))
        assert [(c.verdict, c.reasoning) for c in score.criteria] == [
            ("fail", "no agent output found")
        ]
        assert model.requests == []


class OrderedModel(CannedModel):
    """Records how many calls were in flight when each one started."""

    def __init__(self) -> None:
        super().__init__()
        self.started_with: list[int] = []
        self._running = 0

    async def complete(self, request: JudgeRequest) -> JudgeReply:
        self.started_with.append(self._running)
        self._running += 1
        await asyncio.sleep(0.01)
        self._running -= 1
        return await super().complete(request)


class TestScoreTaskOrderAndCeiling:
    async def test_given_four_criteria_on_one_file_when_scored_then_the_first_call_runs_alone(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = OrderedModel()
        await score_task(task, run, make_judge(model), parallel=4)
        assert model.started_with == [0, 0, 1, 2]

    async def test_given_a_parallel_limit_of_two_when_scored_then_two_calls_are_in_flight_at_most(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = OrderedModel()
        await score_task(task, run, make_judge(model), parallel=2)
        assert max(model.started_with) == 1

    async def test_given_a_cost_ceiling_for_two_calls_when_scored_then_the_rest_are_ungraded(
        self, tmp_path: Path
    ) -> None:
        task, run = task_and_run(tmp_path)
        model = CannedModel(default=reply("pass", tokens=(1500, 800)))
        score = await score_task(task, run, make_judge(model), parallel=1, max_cost_usd=0.0085)
        assert [(c.verdict, c.attempts) for c in score.criteria] == [
            ("pass", 1),
            ("pass", 1),
            ("ungraded", 0),
            ("ungraded", 0),
        ]
        assert score.criteria[3].ungraded_reason == "the cost ceiling was reached before this call"
        assert (len(model.requests), score.cost_usd) == (2, 0.0062)
        assert score.cost_usd <= 0.0085
        assert reward_of(score.criteria) == pytest.approx(0.5)
