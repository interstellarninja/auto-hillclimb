from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.adapter import LabBenchmark
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.adapters.common.docker import Done
from auto_hillclimb.api.bench import ScoreReport, check_terminal_bench, score_lab
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose
from auto_hillclimb.core.errors import ClimbRefused
from tests.lab_support import (
    CRITERIA,
    JUDGE_MODEL,
    MEMO,
    METER,
    TASK_ID,
    CannedModel,
    make_lab_root,
    reply,
    write_docx,
)
from tests.support import make_climb
from tests.terminal_bench_support import FakeDocker, make_checkout

LEVERAGE = str(CRITERIA[1]["title"])


def stored_run(tmp_path: Path) -> Path:
    run = tmp_path / "stored"
    write_docx(run / "output" / MEMO)
    rows = [
        {"criterion_id": "C-001", "verdict": "pass", "judge_model": "an-earlier-judge"},
        {"criterion_id": "C-002", "verdict": "pass", "judge_model": "an-earlier-judge"},
        {"criterion_id": "C-003", "verdict": "fail", "judge_model": "an-earlier-judge"},
        {"criterion_id": "C-004", "verdict": "pass", "judge_model": "an-earlier-judge"},
    ]
    (run / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    return run


async def score(
    tmp_path: Path, model: CannedModel, *, cap_usd: float, compare: bool = False
) -> ScoreReport:
    run = stored_run(tmp_path)
    return await score_lab(
        TASK_ID,
        run,
        out_dir=tmp_path / "out",
        cap_usd=cap_usd,
        root=make_lab_root(tmp_path),
        judge_model=JUDGE_MODEL,
        compare=run / "results.jsonl" if compare else None,
        model=model,
        meter=METER,
    )


class TestScoreLab:
    async def test_given_a_stored_run_when_scored_under_the_cap_then_the_report_has_every_figure(
        self, tmp_path: Path
    ) -> None:
        model = CannedModel({LEVERAGE: [reply("fail", "it says 3.10x")]})
        report = await score(tmp_path, model, cap_usd=1.0, compare=True)
        out = tmp_path / "out"
        assert report.text == (
            f"task       {TASK_ID} (4 criteria)\n"
            f"judge      {JUDGE_MODEL}\n"
            "estimate   4 judge calls for 4 criteria, 131 characters of deliverable, "
            "about 1210 prompt tokens in all\n"
            "           expected 0.0049 USD with the shared text cached, 0.0052 USD without, "
            "at most 0.0342 USD\n"
            "cap        1.00 USD\n"
            "\n"
            "C-001   pass      0.0012  Memo names the Borrower\n"
            "C-002   fail      0.0012  Leverage ratio is 3.25x\n"
            "C-003   pass      0.0012  Flags the missed cure period\n"
            "C-004   pass      0.0012  Does not cite the superseded amendment\n"
            "\n"
            f"result     {TASK_ID}: all_passed=no (0.0), criteria 3/4 (75.0%), failed 1, "
            "ungraded 0\n"
            "tokens     4 calls: 4000 fresh input, 0 cache writes, 0 cache reads, 400 output\n"
            "cost       0.0048 USD of 1.00 (prompts 0.0040; 0.0040 with nothing cached, "
            "so caching saved 0.0000)\n"
            "stored     4 verdicts by an-earlier-judge: 3 passed\n"
            "agreement  2 of 4 criteria have the same verdict\n"
            "           C-002: stored pass, now fail\n"
            "           C-003: stored fail, now pass\n"
            f"record     {out}\n"
        )
        assert report.score is not None and report.score.n_passed == 3
        assert sorted(p.name for p in out.iterdir()) == ["judge.jsonl", "output", "score.json"]
        assert sorted(p.name for p in (tmp_path / "stored").iterdir()) == [
            "output",
            "results.jsonl",
        ]

    async def test_given_an_estimate_over_the_cap_when_scored_then_no_judge_call_is_made(
        self, tmp_path: Path
    ) -> None:
        model = CannedModel()
        report = await score(tmp_path, model, cap_usd=0.001)
        assert report.score is None
        assert report.text.splitlines()[-2:] == [
            "cap        0.00 USD",
            "not run    the estimate is over the cap",
        ]
        assert model.requests == []
        assert (tmp_path / "out").exists() is False

    async def test_given_a_cap_the_judging_reaches_when_scored_then_the_spend_stays_under_it(
        self, tmp_path: Path
    ) -> None:
        model = CannedModel(default=reply("pass", tokens=(1500, 800)))
        report = await score(tmp_path, model, cap_usd=0.013)
        assert report.score is not None
        assert [c.verdict for c in report.score.criteria] == [
            "pass",
            "pass",
            "ungraded",
            "ungraded",
        ]
        assert len(model.requests) == 2
        assert report.score.cost_usd == 0.0062 <= 0.013
        assert "cost       0.0062 USD of 0.01" in report.text

    async def test_given_a_folder_with_no_output_when_scored_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="has no output/ folder to score"):
            await score_lab(
                TASK_ID, tmp_path, out_dir=tmp_path / "out", cap_usd=1.0, model=CannedModel()
            )


class TestBenchCli:
    def test_given_a_run_folder_with_no_output_when_scored_then_it_exits_two_with_the_reason(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["bench", "score", "lab", "--task", TASK_ID, "--run-dir", str(tmp_path)])
        assert code == 2
        assert "ClimbRefused" in capsys.readouterr().err

    def test_given_a_malformed_task_name_when_fetched_then_it_exits_two_before_any_git_call(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(
            ["bench", "fetch", "lab", "--tasks", "../etc", "--cache-dir", str(tmp_path / "c")]
        )
        assert code == 2
        assert "not a LAB task name" in capsys.readouterr().err
        assert (tmp_path / "c").exists() is False


class TestComposeLab:
    def test_given_a_climb_on_lab_when_composed_then_its_benchmark_reads_the_declared_checkout(
        self, tmp_path: Path
    ) -> None:
        root = make_lab_root(tmp_path)
        climb = make_climb(tmp_path).model_copy(
            update={
                "benchmark": "lab",
                "benchmark_options": {"root": str(root), "tasks": [TASK_ID]},
            }
        )
        benchmark = compose(climb).benchmark
        assert isinstance(benchmark, LabBenchmark)
        assert [case.id for case in benchmark.cases("full")] == [TASK_ID]
        assert len(benchmark.scorer_hash()) == 64

    def test_given_lab_options_with_no_task_list_when_composed_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={"benchmark": "lab", "benchmark_options": {"tasks": TASK_ID}}
        )
        with pytest.raises(ClimbRefused, match="tasks must be a list of task names"):
            compose(climb)


class SolvingDocker(FakeDocker):
    """A stand-in Docker whose tests pass exactly when the task's solution was run first."""

    def run(self, argv: Sequence[str], *, timeout_s: float, stdin: bytes | None = None) -> Done:
        if argv[1] == "run":
            self.reward = "0"
        if "/solution/solve.sh" in " ".join(argv):
            self.reward = "1"
        return super().run(argv, timeout_s=timeout_s, stdin=stdin)


class NoDaemon(FakeDocker):
    """A Docker command line with no daemon behind it."""

    def run(self, argv: Sequence[str], *, timeout_s: float, stdin: bytes | None = None) -> Done:
        return Done(
            1,
            "",
            "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. "
            "Is the docker daemon running?",
        )


class TestCheckTerminalBench:
    def test_given_a_sound_scorer_when_checked_then_the_solution_passes_and_untouched_fails(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb2", "t1")
        benchmark = TerminalBenchBenchmark(root, ("t1",), docker=SolvingDocker(image=True))
        text, sound = check_terminal_bench(("t1",), out_dir=tmp_path / "out", benchmark=benchmark)
        assert sound
        assert text.splitlines()[:3] == [
            "t1                           reference  pass  1 of 1 tests",
            "t1                           untouched  fail  1 of 1 tests",
            "scorer     sound on these tasks",
        ]

    def test_given_a_scorer_that_passes_anything_when_checked_then_it_is_said_not_to_be_sound(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb2", "t1")
        benchmark = TerminalBenchBenchmark(root, ("t1",), docker=FakeDocker(image=True))
        text, sound = check_terminal_bench(("t1",), out_dir=tmp_path / "out", benchmark=benchmark)
        assert not sound
        assert "scorer     NOT sound on these tasks" in text

    def test_given_a_task_that_cannot_be_built_when_checked_then_the_others_are_still_checked(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb2", "t1")
        benchmark = TerminalBenchBenchmark(root, ("t1",), docker=FakeDocker(fail="build"))
        text, sound = check_terminal_bench(("t1",), out_dir=tmp_path / "out", benchmark=benchmark)
        assert not sound
        assert text.splitlines()[0] == (
            "t1                           reference  error building the image of t1 failed: "
            "build went wrong"
        )
        assert len(text.splitlines()) == 4
        assert text.splitlines()[2] == (
            "scorer     not checked on t1: a task could not be built or marked "
            "(the error is on its line)"
        )

    def test_given_no_docker_daemon_when_checked_then_the_cause_is_named_not_an_unsound_scorer(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb2", "t1")
        benchmark = TerminalBenchBenchmark(root, ("t1",), docker=NoDaemon())
        text, sound = check_terminal_bench(("t1",), out_dir=tmp_path / "out", benchmark=benchmark)
        assert not sound
        assert "NOT sound" not in text
        assert text.splitlines()[2] == (
            "scorer     not checked on t1: no Docker daemon answered; start Docker and check again"
        )
        assert "Is the docker daemon running?" in text.splitlines()[0]

    def test_given_a_task_not_fetched_when_checked_then_the_fetch_is_named(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb2", "t1")
        benchmark = TerminalBenchBenchmark(root, ("t1", "t2"), docker=SolvingDocker(image=True))
        text, sound = check_terminal_bench(
            ("t1", "t2"), out_dir=tmp_path / "out", benchmark=benchmark
        )
        assert not sound
        assert text.splitlines()[4] == (
            "scorer     not checked on t2: a task is not fetched; fetch it first: "
            "uv run auto-hillclimb bench fetch terminal-bench"
        )
