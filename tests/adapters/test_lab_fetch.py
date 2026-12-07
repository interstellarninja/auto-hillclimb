from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.fetch import (
    DEFAULT_SUBSET,
    DEFAULT_TAG,
    FETCH_RECORD,
    LAB_REPO_URL,
    FetchRecord,
    cache_root,
    clone_command,
    fetch,
    sparse_commands,
)
from auto_hillclimb.core.errors import BenchmarkError

TASK = "banking-finance/compare-compliance-certificate-against-financial-covenants"
OTHER = "banking-finance/identify-issues-in-commitment-letter"
COMMIT = "580611b6af43152162546fffad8b0143938a397f"


class FakeGit:
    """Stands in for git: records every command and answers the three that are read."""

    def __init__(self, dest: Path, *, present: Sequence[str] = (TASK, OTHER)) -> None:
        self._dest = dest
        self._present = present
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> str:
        self.commands.append(list(command))
        if command[1] == "clone":
            (self._dest / ".git").mkdir(parents=True)
        if "ls-tree" in command:
            return "".join(f"tasks/{task}\n" for task in self._present)
        if "rev-parse" in command:
            return f"{COMMIT}\n"
        if "count-objects" in command:
            return "count: 0\nsize-pack: 2048\n"
        return ""

    def verbs(self) -> list[str]:
        return [c[1] if c[1] != "-C" else c[3] for c in self.commands]


class TestFetchCommands:
    def test_given_a_tag_when_the_clone_is_built_then_it_has_no_blobs_history_or_files(
        self, tmp_path: Path
    ) -> None:
        assert clone_command("v1.4.0", tmp_path / "lab") == [
            "git",
            "clone",
            "--quiet",
            "--filter=blob:none",
            "--no-checkout",
            "--depth",
            "1",
            "--branch",
            "v1.4.0",
            "https://github.com/harveyai/harvey-labs",
            str(tmp_path / "lab"),
        ]

    def test_given_two_tasks_when_the_checkout_is_narrowed_then_only_they_and_two_files_are_in(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "lab"
        assert sparse_commands("v1.4.0", [TASK, OTHER], dest) == [
            [
                "git",
                "-C",
                str(dest),
                "sparse-checkout",
                "set",
                "--no-cone",
                "/LICENSE",
                "/CHANGELOG.md",
                f"/tasks/{TASK}/",
                f"/tasks/{OTHER}/",
            ],
            ["git", "-C", str(dest), "checkout", "--quiet", "--detach", "refs/tags/v1.4.0"],
        ]

    def test_given_extra_paths_when_the_checkout_is_narrowed_then_folders_and_files_are_anchored(
        self, tmp_path: Path
    ) -> None:
        (narrow, _) = sparse_commands("v1.4.0", [TASK], tmp_path, ["lab_core", "pyproject.toml"])
        assert narrow[6:] == [
            "/LICENSE",
            "/CHANGELOG.md",
            "/lab_core/",
            "/pyproject.toml",
            f"/tasks/{TASK}/",
        ]

    @pytest.mark.parametrize(
        ("tag", "tasks", "also", "message"),
        [
            ("main", [TASK], [], "'main' is not a LAB release tag"),
            ("v1.4.0; rm -rf ~", [TASK], [], "is not a LAB release tag"),
            ("v1.4.0", ["../../etc"], [], "not a LAB task name"),
            ("v1.4.0", ["banking-finance"], [], "not a LAB task name"),
            ("v1.4.0", ["Banking/Task Name"], [], "not a LAB task name"),
            ("v1.4.0", [TASK], ["../outside"], "not a path inside the LAB repository"),
            ("v1.4.0", [TASK], ["--upload-pack=x"], "not a path inside the LAB repository"),
        ],
    )
    def test_given_a_malformed_name_when_commands_are_built_then_it_is_refused(
        self, tmp_path: Path, tag: str, tasks: list[str], also: list[str], message: str
    ) -> None:
        with pytest.raises(BenchmarkError, match=message):
            sparse_commands(tag, tasks, tmp_path, also)

    def test_given_the_default_tag_when_asked_for_the_cache_then_it_is_outside_the_repository(
        self,
    ) -> None:
        assert DEFAULT_TAG == "v1.4.0"
        assert cache_root() == Path.home() / ".cache" / "auto-hillclimb" / "lab" / "v1.4.0"


class TestDefaultSubset:
    def test_given_the_declared_subset_when_read_then_it_is_eight_banking_finance_tasks(
        self,
    ) -> None:
        assert len(DEFAULT_SUBSET) == len(set(DEFAULT_SUBSET)) == 8
        assert {task.split("/")[0] for task in DEFAULT_SUBSET} == {"banking-finance"}
        assert TASK in DEFAULT_SUBSET
        assert sparse_commands("v1.4.0", DEFAULT_SUBSET, Path("x"))[0][8:] == [
            f"/tasks/{task}/" for task in DEFAULT_SUBSET
        ]


class TestFetch:
    def test_given_an_empty_cache_when_fetched_then_it_clones_narrows_and_records_the_commit(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "cache" / "v1.4.0"
        git = FakeGit(dest)
        record = fetch([TASK], dest=dest, run=git)
        assert record == FetchRecord(
            url=LAB_REPO_URL, tag="v1.4.0", commit=COMMIT, tasks=(TASK,), pack_kib=2048
        )
        assert git.verbs() == [
            "clone",
            "ls-tree",
            "sparse-checkout",
            "checkout",
            "rev-parse",
            "count-objects",
        ]
        assert git.commands[0] == clone_command("v1.4.0", dest)
        assert git.commands[2:4] == sparse_commands("v1.4.0", [TASK], dest)
        assert json.loads((dest / FETCH_RECORD).read_text()) == record.model_dump(mode="json")

    def test_given_a_checkout_with_one_task_when_another_is_fetched_then_both_are_kept(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "v1.4.0"
        fetch([TASK], dest=dest, run=FakeGit(dest))
        git = FakeGit(dest)
        record = fetch([OTHER], dest=dest, also=["lab_core"], run=git)
        assert (record.tasks, record.also) == ((TASK, OTHER), ("lab_core",))
        assert "clone" not in git.verbs()
        assert git.commands[1][6:] == [
            "/LICENSE",
            "/CHANGELOG.md",
            "/lab_core/",
            f"/tasks/{TASK}/",
            f"/tasks/{OTHER}/",
        ]

    def test_given_a_task_the_tag_does_not_have_when_fetched_then_nothing_is_checked_out(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "v1.4.0"
        git = FakeGit(dest, present=[OTHER])
        with pytest.raises(BenchmarkError) as raised:
            fetch([TASK], dest=dest, run=git)
        assert str(raised.value) == (f"not in LAB v1.4.0: {TASK}. banking-finance has: {OTHER}")
        assert git.verbs() == ["clone", "ls-tree"]
        assert (dest / FETCH_RECORD).exists() is False

    def test_given_a_checkout_of_another_tag_when_fetched_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "lab"
        fetch([TASK], dest=dest, run=FakeGit(dest))
        with pytest.raises(BenchmarkError, match=r"holds .* at v1\.4\.0, not v1\.3\.0"):
            fetch([TASK], tag="v1.3.0", dest=dest, run=FakeGit(dest))

    def test_given_git_that_resolves_no_commit_when_fetched_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        dest = tmp_path / "lab"

        class NoCommit(FakeGit):
            def __call__(self, command: Sequence[str]) -> str:
                answer = super().__call__(command)
                return "HEAD\n" if "rev-parse" in command else answer

        with pytest.raises(BenchmarkError, match="has no resolved commit for"):
            fetch([TASK], dest=dest, run=NoCommit(dest))
