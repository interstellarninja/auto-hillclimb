"""The Terminal-Bench adapter against a made-up checkout and a stand-in for Docker."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.terminal_bench import runner
from auto_hillclimb.adapters.benchmarks.terminal_bench.adapter import (
    SCORE_FILE,
    VERIFIER_DIR,
    TerminalBenchBenchmark,
)
from auto_hillclimb.adapters.benchmarks.terminal_bench.factory import create
from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import (
    DEFAULT_COMMIT,
    DEFAULT_HELD_OUT,
    DEFAULT_SEARCH,
    FETCH_RECORD,
    REPO_URL,
    FetchRecord,
    fetch,
    fetch_commands,
)
from auto_hillclimb.adapters.benchmarks.terminal_bench.task import load_task
from auto_hillclimb.adapters.common.docker import Volume
from auto_hillclimb.core.errors import BenchmarkError, ClimbRefused
from auto_hillclimb.core.reward import TaskPass
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseResult,
    CriterionResult,
    Environment,
    Limits,
    RunOutcome,
)
from auto_hillclimb.services.metering import PriceTableMeter
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.support import make_climb
from tests.terminal_bench_support import COMMIT, FakeDocker, make_checkout, make_task

KEY = "sk-test-0123456789abcdef-never-a-real-key"
LIMITS = Limits(timeout_s=60.0)


def bench(root: Path, docker: FakeDocker, **more: object) -> TerminalBenchBenchmark:
    options: dict[str, object] = {"held_out": ("t2",), "docker": docker, "owner": 4242, **more}
    return TerminalBenchBenchmark(root, ("t1", "t2"), **options)  # type: ignore[arg-type]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return make_checkout(tmp_path / "tb2", "t1", "t2")


def names_in(archive: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return sorted(tar.getnames())


class TestLoadTask:
    def test_given_a_task_folder_when_read_then_its_limits_and_instruction_are_the_tasks_own(
        self, root: Path
    ) -> None:
        task = load_task(root, "t1")
        assert task.model_dump(exclude={"task_dir"}) == {
            "id": "t1",
            "instruction": "Make the file /app/done.txt for t1.\n",
            "difficulty": "easy",
            "category": "software-engineering",
            "agent_timeout_s": 900.0,
            "verifier_timeout_s": 120.0,
            "build_timeout_s": 600.0,
            "cpus": 1.0,
            "memory_mb": 512,
            "docker_image": "someone/t1:20251031",
            "verifier_env": {},
            "solution_env": {},
        }

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ("compose", "it needs more than one container"),
            ("no_dockerfile", "it has no Dockerfile"),
            ("no_tests", "it has no tests/test.sh"),
            ("gpus = 0|gpus = 1", "it needs a graphics processor"),
            ("allow_internet = true|allow_internet = false", "it must run without a network"),
            ("mcp_servers = []|mcp_servers = ['x']", "it needs MCP servers"),
        ],
    )
    def test_given_a_task_this_runner_cannot_run_as_meant_when_read_then_it_is_refused(
        self, root: Path, change: str, reason: str
    ) -> None:
        task = root / "t1"
        if change == "compose":
            (task / "environment" / "docker-compose.yaml").write_text("services: {}\n", "utf-8")
        elif change == "no_dockerfile":
            (task / "environment" / "Dockerfile").unlink()
        elif change == "no_tests":
            (task / "tests" / "test.sh").unlink()
        else:
            old, new = change.split("|")
            text = (task / "task.toml").read_text("utf-8")
            assert old in text
            (task / "task.toml").write_text(text.replace(old, new), "utf-8")
        with pytest.raises(BenchmarkError, match=reason):
            load_task(root, "t1")

    @pytest.mark.parametrize("name", ["../t1", "T1", "", "a/b"])
    def test_given_a_name_that_is_not_a_task_folder_when_read_then_it_is_refused(
        self, root: Path, name: str
    ) -> None:
        with pytest.raises(BenchmarkError, match="not a Terminal-Bench task name"):
            load_task(root, name)

    def test_given_a_verifier_that_wants_this_machines_environment_when_read_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        text = '\n[verifier.env]\nOPENAI_API_KEY = "${OPENAI_API_KEY}"\n'
        task = make_task(tmp_path, "judge")
        body = (task / "task.toml").read_text("utf-8").replace("\n[verifier.env]\n", text)
        (task / "task.toml").write_text(body, "utf-8")
        with pytest.raises(BenchmarkError, match="takes a value from this machine's environment"):
            load_task(tmp_path, "judge")


class TestCommands:
    def test_given_a_task_when_its_build_is_built_then_it_sees_its_environment_folder_only(
        self, root: Path
    ) -> None:
        task = load_task(root, "t1")
        tag = runner.image_tag(task)
        assert tag == f"auto-hillclimb/tb2-t1:{runner.environment_hash(task)[:12]}"
        assert runner.build_command(task, tag) == [
            "docker",
            "build",
            "--label",
            "auto-hillclimb=1",
            "--label",
            "auto-hillclimb.task=t1",
            "--tag",
            tag,
            str(root / "t1" / "environment"),
        ]

    def test_given_any_build_when_built_then_no_argument_or_secret_is_passed_to_it(
        self, root: Path
    ) -> None:
        command = runner.build_command(load_task(root, "t1"), "x:y")
        assert not [word for word in command if word.startswith(("--build-arg", "--secret"))]
        assert "--platform" not in command

    def test_given_a_task_when_its_tests_are_run_then_it_is_by_bash_with_the_output_kept(
        self, root: Path
    ) -> None:
        assert runner.verify_command("c1", load_task(root, "t1")) == [
            "docker",
            "exec",
            "c1",
            "bash",
            "-c",
            "(/tests/test.sh) > /logs/verifier/test-stdout.txt 2>&1",
        ]

    def test_given_a_task_when_its_solution_is_run_then_it_is_by_bash_as_the_benchmark_runs_it(
        self, root: Path
    ) -> None:
        assert runner.oracle_command("c1", load_task(root, "t1")) == [
            "docker",
            "exec",
            "--env",
            "DEBIAN_FRONTEND=noninteractive",
            "c1",
            "bash",
            "-c",
            "(/solution/solve.sh) > /logs/agent/oracle.txt 2>&1",
        ]


class TestReadReward:
    @pytest.mark.parametrize(
        ("files", "reward"),
        [
            ({"reward.txt": "1\n"}, 1.0),
            ({"reward.txt": "0"}, 0.0),
            ({"reward.txt": "0.5"}, 0.5),
            ({"reward.json": '{"reward": 1}', "reward.txt": "0"}, 1.0),
            ({"reward.json": '{"accuracy": 0.25}'}, 0.25),
            ({"reward.json": "1"}, 1.0),
        ],
    )
    def test_given_what_the_tests_wrote_when_read_then_the_reward_is_that_number(
        self, tmp_path: Path, files: dict[str, str], reward: float
    ) -> None:
        for name, body in files.items():
            (tmp_path / name).write_text(body, "utf-8")
        assert runner.read_reward(tmp_path) == reward

    @pytest.mark.parametrize(
        ("files", "reason"),
        [
            ({}, "wrote no reward file"),
            ({"reward.txt": ""}, "does not hold a number"),
            ({"reward.txt": "passed"}, "does not hold a number"),
            ({"reward.txt": "nan"}, "does not hold a finite number"),
            ({"reward.json": "{"}, "is not JSON"),
            ({"reward.json": '{"a": 1, "b": 0}'}, "holds several rewards"),
            ({"reward.json": '{"reward": "1"}'}, "does not hold a finite number"),
            ({"reward.json": '{"reward": true}'}, "does not hold a finite number"),
        ],
    )
    def test_given_no_readable_reward_when_read_then_the_run_is_not_marked_at_all(
        self, tmp_path: Path, files: dict[str, str], reason: str
    ) -> None:
        for name, body in files.items():
            (tmp_path / name).write_text(body, "utf-8")
        with pytest.raises(BenchmarkError, match=reason):
            runner.read_reward(tmp_path)

    def test_given_a_test_report_when_read_then_each_test_is_named_with_its_status(
        self, tmp_path: Path
    ) -> None:
        report = {"results": {"tests": [{"name": "a", "status": "passed"}, {"name": "b"}]}}
        (tmp_path / "ctrf.json").write_text(json.dumps(report), "utf-8")
        assert runner.read_tests(tmp_path) == (("a", "passed"), ("b", ""))
        (tmp_path / "ctrf.json").write_text("not json", "utf-8")
        assert runner.read_tests(tmp_path) == ()


class TestFetch:
    def test_given_a_commit_when_fetched_then_one_tree_is_asked_for_and_recorded(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "cache" / COMMIT
        ran: list[list[str]] = []

        def run(command: object) -> str:
            ran.append(list(command))  # type: ignore[call-overload]
            if ran[-1][1] == "init":
                dest.mkdir(parents=True)
            return COMMIT + "\n" if "rev-parse" in ran[-1] else ""

        record = fetch(COMMIT, dest=dest, run=run)
        git = ["git", "-C", str(dest)]
        assert ran == [
            ["git", "init", "--quiet", str(dest)],
            [*git, "remote", "add", "origin", REPO_URL],
            [*git, "fetch", "--quiet", "--depth", "1", "origin", COMMIT],
            [*git, "checkout", "--quiet", "--detach", "FETCH_HEAD"],
            [*git, "rev-parse", "HEAD"],
        ]
        assert record == FetchRecord(url=REPO_URL, commit=COMMIT)
        assert json.loads((dest / FETCH_RECORD).read_text("utf-8")) == record.model_dump()
        assert fetch(COMMIT, dest=dest, run=run) == record
        assert len(ran) == 5

    def test_given_a_checkout_of_another_commit_when_fetched_then_it_is_refused(
        self, root: Path
    ) -> None:
        with pytest.raises(BenchmarkError, match="holds"):
            fetch("f" * 40, dest=root, run=lambda command: "")

    def test_given_a_branch_name_when_fetched_then_it_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(BenchmarkError, match="not a full commit id"):
            fetch_commands("main", tmp_path)

    def test_given_the_declared_subset_then_it_is_four_search_and_four_held_out_tasks(self) -> None:
        assert len(DEFAULT_COMMIT) == 40
        assert (len(DEFAULT_SEARCH), len(DEFAULT_HELD_OUT)) == (4, 4)
        assert not set(DEFAULT_SEARCH) & set(DEFAULT_HELD_OUT)


class TestCases:
    def test_given_a_spike_stage_when_cases_are_listed_then_the_search_tasks_are_in_it_too(
        self, root: Path
    ) -> None:
        benchmark = bench(root, FakeDocker(), spike_stage=True)
        assert [(c.id, c.split) for c in benchmark.cases("spike")] == [("t1", "spike")]
        assert [(c.id, c.split) for c in benchmark.cases("full")] == [("t1", "full")]
        assert [(c.id, c.split) for c in benchmark.cases("held_out")] == [("t2", "held_out")]

    def test_given_a_held_out_task_when_cases_are_listed_then_the_splits_are_disjoint(
        self, root: Path
    ) -> None:
        benchmark = bench(root, FakeDocker())
        assert benchmark.cases("spike") == ()
        assert [(c.id, c.split) for c in benchmark.cases("full")] == [("t1", "full")]
        assert benchmark.cases("held_out") == (
            Case(
                id="t2",
                prompt="Make the file /app/done.txt for t2.\n",
                split="held_out",
                metadata={
                    "terminal_bench_split": "held_out",
                    "difficulty": "easy",
                    "category": "software-engineering",
                    "agent_timeout_s": 900.0,
                    "verifier_timeout_s": 120.0,
                },
            ),
        )

    def test_given_a_held_out_task_that_is_not_a_task_when_built_then_it_is_refused(
        self, root: Path
    ) -> None:
        with pytest.raises(BenchmarkError, match="held-out tasks not among the tasks: t9"):
            TerminalBenchBenchmark(root, ("t1",), held_out=("t9",), docker=FakeDocker())


class TestStage:
    def test_given_no_image_when_staged_then_it_is_built_started_and_carried_as_the_environment(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker()
        benchmark = bench(root, docker)
        staged = benchmark.stage(benchmark.cases("full")[0], tmp_path / "cell")
        assert docker.kinds() == ["inspect", "build", "run", "true", "logs", "pwd"]
        started = docker.calls[2]
        container = started[started.index("--name") + 1]
        assert container.startswith("ahc-tb2-4242-t1-")
        assert staged == CaseInput(
            case_id="t1",
            prompt="Make the file /app/done.txt for t1.\n",
            workdir=str(tmp_path / "cell"),
            container=Environment(container=container, workdir="/app", agent_timeout_s=900.0),
        )
        assert docker.swept == 1

    def test_given_a_task_when_started_then_it_has_the_tasks_limits_and_a_lifetime(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True)
        benchmark = bench(root, docker, volumes=(Volume("ahc-rt", "/opt/auto-hillclimb/runtime"),))
        benchmark.stage(benchmark.cases("full")[0], tmp_path / "cell")
        assert docker.kinds() == ["inspect", "run", "true", "logs", "pwd"]
        started = docker.calls[1]
        tag = runner.image_tag(load_task(root, "t1"))
        assert started[started.index("--memory") + 1] == "512m"
        assert started[started.index("--memory-swap") + 1] == "512m"
        assert started[started.index("--cpus") + 1] == "1"
        assert started[started.index("--mount") + 1].endswith(",readonly")
        assert started[-4:] == [tag, "sh", "-c", "sleep 1620"]
        assert "auto-hillclimb.owner=4242" in started

    def test_given_an_agents_container_when_staged_then_the_solution_is_never_copied_into_it(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker()
        benchmark = bench(root, docker)
        case = benchmark.cases("full")[0]
        staged = benchmark.stage(case, tmp_path / "cell")
        await_score = benchmark._verify(  # the scoring half, without an event loop
            benchmark._live[staged.workdir], tmp_path / "cell"
        )
        assert await_score.criteria[0].verdict == "pass"
        said = " ".join(word for command in docker.calls for word in command)
        assert "solution" not in said and "solve.sh" not in said
        assert [names_in(archive) for archive in docker.inputs] == [["test.sh", "test_outputs.py"]]

    def test_given_a_task_asking_for_more_memory_than_allowed_when_staged_then_nothing_starts(
        self, root: Path, tmp_path: Path
    ) -> None:
        make_task(root, "big", memory_mb=8192)
        docker = FakeDocker()
        benchmark = TerminalBenchBenchmark(root, ("big",), docker=docker, max_memory_mb=4096)
        with pytest.raises(BenchmarkError, match="asks for 8192 MB"):
            benchmark.stage(Case(id="big", prompt=""), tmp_path / "cell")
        assert docker.calls == []

    def test_given_a_build_that_fails_when_staged_then_no_container_is_started(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(fail="build")
        benchmark = bench(root, docker)
        with pytest.raises(BenchmarkError, match="building the image of t1 failed: build went"):
            benchmark.stage(benchmark.cases("full")[0], tmp_path / "cell")
        assert docker.kinds() == ["inspect", "build"]

    @pytest.mark.parametrize("broken", ["mkdir", "pwd"])
    def test_given_a_container_that_breaks_while_being_prepared_when_staged_then_it_is_removed(
        self, root: Path, tmp_path: Path, broken: str
    ) -> None:
        docker = FakeDocker(image=True, fail=broken)
        benchmark = bench(root, docker)
        with pytest.raises(BenchmarkError):
            benchmark.stage(benchmark.cases("full")[0], tmp_path / "cell")
        started = docker.calls[1]
        container = started[started.index("--name") + 1]
        assert docker.calls[-1] == ["docker", "rm", "--force", "--volumes", container]
        assert benchmark._live == {}


class TestScore:
    async def _scored(
        self, root: Path, cell: Path, docker: FakeDocker
    ) -> tuple[TerminalBenchBenchmark, CaseInput, object]:
        benchmark = bench(root, docker)
        case = benchmark.cases("full")[0]
        staged = benchmark.stage(case, cell)
        score = await benchmark.score(case, RunOutcome(workdir=staged.workdir), LIMITS)
        return benchmark, staged, score

    async def test_given_a_reward_of_one_when_scored_then_the_task_and_each_test_are_criteria(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True, tests=(("a::test_x", "passed"), ("a::test_y", "skipped")))
        _, _, score = await self._scored(root, tmp_path / "cell", docker)
        assert score.criteria == (  # type: ignore[attr-defined]
            CriterionResult(
                id="task", verdict="pass", reason="the task's tests wrote a reward of 1"
            ),
            CriterionResult(id="test:a::test_x", verdict="pass", reason="reported as passed"),
            CriterionResult(id="test:a::test_y", verdict="ungraded", reason="reported as skipped"),
        )
        assert score.cost_usd == 0.0  # type: ignore[attr-defined]
        assert docker.kinds()[5:] == ["clear", "unpack:tests", "verify", "cp"]
        assert docker.timeouts[docker.kinds().index("verify")] == 120.0
        stored = json.loads((tmp_path / "cell" / SCORE_FILE).read_text("utf-8"))
        assert (stored["task"], stored["reward"], stored["passed"]) == ("t1", 1.0, True)

    async def test_given_a_reward_of_zero_when_scored_then_the_task_fails_and_the_reward_is_zero(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True, reward="0", tests=(("a::test_x", "failed"),))
        _, _, score = await self._scored(root, tmp_path / "cell", docker)
        task, test = score.criteria  # type: ignore[attr-defined]
        assert (task.id, task.verdict) == ("task", "fail")
        assert "collected 1 item" in task.reason
        assert (test.id, test.verdict) == ("test:a::test_x", "fail")
        result = CaseResult(
            arm_id="base",
            case_id="t1",
            trial=0,
            route="capabilities",
            split="full",
            status="scored",
            criteria=(task, test),
        )
        assert TaskPass().compute(result) == 0.0

    async def test_given_tests_that_wrote_no_reward_when_scored_then_the_run_is_not_marked(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True, reward=None)
        with pytest.raises(BenchmarkError, match="wrote no reward file"):
            await self._scored(root, tmp_path / "cell", docker)

    async def test_given_tests_that_outlast_their_time_when_scored_then_the_run_is_not_marked(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True, hang="/tests/test.sh) >")
        with pytest.raises(BenchmarkError, match="did not end within 120s"):
            await self._scored(root, tmp_path / "cell", docker)

    async def test_given_a_key_in_what_the_tests_printed_when_scored_then_it_is_cut_out(
        self, root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
        docker = FakeDocker(image=True, stdout_text=f"found {KEY} in a file\n")
        await self._scored(root, tmp_path / "cell", docker)
        kept = (tmp_path / "cell" / VERIFIER_DIR / "test-stdout.txt").read_text("utf-8")
        assert kept == "found [redacted] in a file\n"

    async def test_given_a_scored_case_when_released_then_its_container_is_removed_once(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True)
        benchmark, staged, _ = await self._scored(root, tmp_path / "cell", docker)
        assert staged.container is not None
        benchmark.release(staged)
        benchmark.release(staged)
        removals = [command for command in docker.calls if command[1] == "rm"]
        assert removals == [["docker", "rm", "--force", "--volumes", staged.container.container]]

    async def test_given_a_case_that_was_never_staged_when_scored_then_it_is_an_error(
        self, root: Path, tmp_path: Path
    ) -> None:
        benchmark = bench(root, FakeDocker())
        with pytest.raises(BenchmarkError, match="no running container"):
            await benchmark.score(
                benchmark.cases("full")[0], RunOutcome(workdir=str(tmp_path)), LIMITS
            )


class TestCheck:
    def test_given_the_reference_when_checked_then_the_solution_runs_in_its_own_container(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True)
        benchmark = bench(root, docker)
        score = benchmark.check("t1", tmp_path / "ref", reference=True)
        assert score.criteria[0].verdict == "pass"
        assert docker.kinds() == [
            "inspect",
            "run",
            "true",
            "logs",
            "pwd",
            "unpack:solution",
            "solve",
            "clear",
            "unpack:tests",
            "verify",
            "cp",
            "rm",
        ]
        assert [names_in(archive) for archive in docker.inputs] == [
            ["solve.sh"],
            ["test.sh", "test_outputs.py"],
        ]

    def test_given_a_check_that_breaks_when_checked_then_its_container_is_still_removed(
        self, root: Path, tmp_path: Path
    ) -> None:
        docker = FakeDocker(image=True, reward=None)
        with pytest.raises(BenchmarkError):
            bench(root, docker).check("t1", tmp_path / "ref", reference=False)
        assert docker.kinds()[-1] == "rm"


class TestHashes:
    def test_given_a_change_to_a_test_when_hashed_then_only_the_scorer_hash_moves(
        self, root: Path
    ) -> None:
        benchmark = bench(root, FakeDocker())
        content, scorer = benchmark.content_hash(), benchmark.scorer_hash()
        (root / "t2" / "tests" / "test_outputs.py").write_text("def test_done(): pass\n", "utf-8")
        assert (benchmark.content_hash(), benchmark.scorer_hash() != scorer) == (content, True)

    @pytest.mark.parametrize("path", ["instruction.md", "task.toml", "environment/Dockerfile"])
    def test_given_a_change_to_a_task_file_when_hashed_then_the_content_hash_moves(
        self, root: Path, path: str
    ) -> None:
        benchmark = bench(root, FakeDocker())
        before = benchmark.content_hash()
        with (root / "t1" / path).open("a", encoding="utf-8") as handle:
            handle.write("\n# changed\n")
        assert benchmark.content_hash() != before

    def test_given_a_change_to_a_solution_when_hashed_then_neither_hash_moves(
        self, root: Path
    ) -> None:
        benchmark = bench(root, FakeDocker())
        before = (benchmark.content_hash(), benchmark.scorer_hash())
        (root / "t1" / "solution" / "solve.sh").write_text("#!/bin/bash\ntrue\n", "utf-8")
        assert (benchmark.content_hash(), benchmark.scorer_hash()) == before


class TestFactory:
    def _climb(self, tmp_path: Path, options: dict[str, object]) -> object:
        climb = make_climb(tmp_path)
        return climb.model_copy(
            update={"benchmark": "terminal_bench", "benchmark_options": options}
        )

    def test_given_tasks_and_a_volume_when_created_then_the_benchmark_holds_them(
        self, root: Path, tmp_path: Path
    ) -> None:
        options = {
            "root": str(root),
            "tasks": ["t1", "t2"],
            "held_out": ["t2"],
            "volumes": [{"name": "ahc-rt", "target": "/opt/auto-hillclimb/runtime"}],
        }
        benchmark = create(self._climb(tmp_path, options), PriceTableMeter())  # type: ignore[arg-type]
        assert [c.id for c in benchmark.cases("full")] == ["t1"]
        assert [c.id for c in benchmark.cases("held_out")] == ["t2"]
        assert benchmark._volumes == (Volume("ahc-rt", "/opt/auto-hillclimb/runtime"),)

    @pytest.mark.parametrize(
        ("options", "reason"),
        [
            ({"task": ["t1"]}, "unknown benchmark_options for terminal_bench: task"),
            ({"tasks": "t1"}, "benchmark_options.tasks must be a list of task names"),
            ({"tasks": ["t1"], "volumes": [{"name": "x"}]}, "must be a list of {name, target}"),
            (
                {"tasks": ["t1"], "volumes": [{"name": "/var/run/docker.sock", "target": "/s"}]},
                "not a Docker volume name",
            ),
        ],
    )
    def test_given_options_of_the_wrong_shape_when_created_then_the_climb_is_refused(
        self, tmp_path: Path, options: dict[str, object], reason: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=reason):
            create(self._climb(tmp_path, options), PriceTableMeter())  # type: ignore[arg-type]


class TestTerminalBenchContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, root: Path, tmp_path: Path) -> BenchmarkKit:
        docker = FakeDocker()

        def alike(staged: CaseInput) -> CaseInput:
            # Each staging starts a container of its own.
            assert staged.container is not None
            fresh = staged.container.model_copy(update={"container": ""})
            return staged.model_copy(update={"workdir": "", "container": fresh})

        return BenchmarkKit(
            make=lambda: bench(root, docker), workdirs=tmp_path / "cells", alike=alike
        )
