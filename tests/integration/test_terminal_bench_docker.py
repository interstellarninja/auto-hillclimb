"""The Terminal-Bench adapter against a real Docker daemon and a made-up task: no model, no
key that works, no network beyond one small public base image. Skipped without Docker."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.terminal_bench import runner
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.adapters.benchmarks.terminal_bench.task import load_task
from auto_hillclimb.adapters.common.docker import docker_available
from auto_hillclimb.core.reward import TaskPass
from auto_hillclimb.core.types import CaseResult, Limits, RunOutcome
from tests.terminal_bench_support import make_checkout

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="no Docker daemon"),
]

KEY = "sk-test-0123456789abcdef-never-a-real-key"
TASK = "ahc-selftest"


def docker(*argv: str) -> str:
    done = subprocess.run(["docker", *argv], capture_output=True, text=True, check=False)
    return done.stdout.strip()


def labelled_containers() -> set[str]:
    listing = docker("ps", "--all", "--filter", "label=auto-hillclimb.task=" + TASK, "-q")
    return set(listing.split())


@pytest.fixture
def benchmark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TerminalBenchBenchmark]:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    root = make_checkout(tmp_path / "tb2", TASK)
    bench = TerminalBenchBenchmark(root, (TASK,))
    tag = runner.image_tag(load_task(root, TASK))
    yield bench
    assert labelled_containers() == set()
    subprocess.run(["docker", "image", "rm", "--force", tag], capture_output=True, check=False)


def reward(score: object, case_id: str = TASK) -> float:
    result = CaseResult(
        arm_id="base",
        case_id=case_id,
        trial=0,
        route="capabilities",
        split="full",
        status="scored",
        criteria=score.criteria,  # type: ignore[attr-defined]
    )
    return TaskPass().compute(result)


class TestAgainstDocker:
    def test_given_the_tasks_solution_when_checked_then_the_scorer_says_pass(
        self, benchmark: TerminalBenchBenchmark, tmp_path: Path
    ) -> None:
        assert reward(benchmark.check(TASK, tmp_path / "ref", reference=True)) == 1.0
        assert (tmp_path / "ref" / "verifier" / "reward.txt").read_text("utf-8").strip() == "1"

    def test_given_an_untouched_container_when_checked_then_the_scorer_says_fail(
        self, benchmark: TerminalBenchBenchmark, tmp_path: Path
    ) -> None:
        assert reward(benchmark.check(TASK, tmp_path / "nop", reference=False)) == 0.0

    async def test_given_a_staged_case_when_inspected_then_it_is_limited_and_holds_no_key(
        self, benchmark: TerminalBenchBenchmark, tmp_path: Path
    ) -> None:
        case = benchmark.cases("full")[0]
        staged = benchmark.stage(case, tmp_path / "cell")
        assert staged.environment is not None
        name = staged.environment.container
        try:
            config = json.loads(docker("inspect", name))[0]
            host = config["HostConfig"]
            assert host["Memory"] == 512 * 1024 * 1024
            assert host["MemorySwap"] == 512 * 1024 * 1024
            assert host["NanoCpus"] == 1_000_000_000
            assert (host["Privileged"], host["NetworkMode"], host["AutoRemove"]) == (
                False,
                "bridge",
                True,
            )
            assert not host["Binds"]
            assert config["Mounts"] == []
            assert config["Config"]["Labels"]["auto-hillclimb"] == "1"
            assert KEY not in json.dumps(config)
            assert staged.environment.workdir == "/app"
            assert docker("exec", name, "ls", "/") and "solution" not in docker(
                "exec", name, "ls", "/"
            )
            history = docker("history", "--no-trunc", config["Config"]["Image"])
            image = docker("image", "inspect", config["Config"]["Image"])
            assert KEY not in history and KEY not in image
            subprocess.run(["docker", "exec", name, "touch", "/app/done.txt"], check=True)
            score = await benchmark.score(
                case, RunOutcome(workdir=staged.workdir), Limits(timeout_s=120.0)
            )
            assert reward(score) == 1.0
        finally:
            benchmark.release(staged)
        assert name not in docker("ps", "--all", "--format", "{{.Names}}").split()

    def test_given_a_container_whose_owner_is_gone_when_the_next_run_starts_then_it_is_swept(
        self, benchmark: TerminalBenchBenchmark, tmp_path: Path
    ) -> None:
        root = benchmark._root
        orphaned = TerminalBenchBenchmark(root, (TASK,), owner=2_000_000_000)
        left = orphaned.stage(orphaned.cases("full")[0], tmp_path / "left")
        assert left.environment is not None
        assert left.environment.container in docker("ps", "--format", "{{.Names}}").split()
        fresh = TerminalBenchBenchmark(root, (TASK,))
        staged = fresh.stage(fresh.cases("full")[0], tmp_path / "fresh")
        try:
            names = docker("ps", "--all", "--format", "{{.Names}}").split()
            assert left.environment.container not in names
        finally:
            fresh.release(staged)
