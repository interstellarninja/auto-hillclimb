"""The grader text LAB and Terminal-Bench declare (`LeakMarked`), and that no bundled example
holds any of it."""

from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.benchmarks.lab.adapter import LabBenchmark
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import TerminalBenchBenchmark
from auto_hillclimb.core.leaks import LeakMarkers, find_leak
from auto_hillclimb.core.ports import LeakMarked
from tests.lab_support import TASK_ID, make_judge, make_lab_root
from tests.terminal_bench_support import FakeDocker, make_checkout

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def _examples() -> list[tuple[str, str | None]]:
    files: list[tuple[str, str | None]] = []
    for path in sorted(EXAMPLES.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            try:
                text: str | None = path.read_text("utf-8")
            except UnicodeDecodeError:
                text = None
            files.append((path.relative_to(EXAMPLES).as_posix(), text))
    return files


class TestLabMarkers:
    def test_given_the_lab_benchmark_when_asked_then_the_judges_fixed_lines_and_task_json(
        self, tmp_path: Path
    ) -> None:
        bench = LabBenchmark(make_lab_root(tmp_path), (TASK_ID,), make_judge())
        assert isinstance(bench, LeakMarked)
        assert bench.leak_markers() == LeakMarkers(
            strings=(
                "You are evaluating a legal AI agent's work product against a specific quality "
                "criterion.",
                "Evaluate the agent's output against the criterion above.",
                "- **PASS**: The agent's output satisfies the criterion as described",
                "- **FAIL**: The agent's output does not satisfy the criterion as described",
            ),
            globs=("task.json",),
        )

    def test_given_every_example_when_scanned_then_none_holds_the_lab_graders_text(
        self, tmp_path: Path
    ) -> None:
        bench = LabBenchmark(make_lab_root(tmp_path), (TASK_ID,), make_judge())
        assert find_leak(bench.leak_markers(), _examples()) is None


class TestTerminalBenchMarkers:
    def test_given_tasks_when_asked_then_their_solutions_and_test_paths_are_markers(
        self, tmp_path: Path
    ) -> None:
        root = make_checkout(tmp_path / "tb", "t1", "t2")
        bench = TerminalBenchBenchmark(root, ("t1", "t2"), docker=FakeDocker())
        assert isinstance(bench, LeakMarked)
        assert bench.leak_markers() == LeakMarkers(
            strings=("#!/bin/bash\ntouch /app/done.txt",),
            globs=("solution/solve.sh", "tests/test.sh"),
        )
        assert find_leak(bench.leak_markers(), _examples()) is None
