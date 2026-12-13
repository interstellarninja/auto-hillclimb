from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from auto_hillclimb.core.errors import SandboxError
from auto_hillclimb.core.types import (
    Arm,
    CaseResult,
    CriterionResult,
    FileChange,
    LedgerRow,
    Manifest,
    Surface,
    Workcopy,
    arm_fingerprint,
)
from auto_hillclimb.services.sandbox import DirSandbox, surface_files, trimmed_trace
from tests.support import HARNESS, make_surface, make_world

PARENT = Arm(id="base", kind="base", fingerprint="parent-print")
IDS = {"a1": "e1-a1", "a2": "e1-a2"}
ROW = LedgerRow(
    arm_id="base",
    parent_id=None,
    kind="base",
    epoch=0,
    stage="baseline",
    status="scored",
    fingerprint="f",
)
RESULT = CaseResult(
    arm_id="base", case_id="c1", trial=0, route="capabilities", split="spike", status="scored"
)


def opened(tmp_path: Path) -> tuple[DirSandbox, Workcopy, Surface]:
    root, _ = make_world(tmp_path)
    (root / "engine.py").write_text("SECRET = 1\n")
    (root / "notes").mkdir()
    (root / "notes" / "eval.md").write_text("the answers\n")
    surface = make_surface(root)
    sandbox = DirSandbox(tmp_path / "tmp")
    return sandbox, sandbox.open(root, surface, ("a1", "a2"), [ROW], [RESULT]), surface


def slot(workcopy: Workcopy, name: str = "a1") -> Path:
    return Path(workcopy.root) / "arms" / name


def manifest(workcopy: Workcopy, name: str = "a1") -> None:
    (slot(workcopy, name) / "manifest.json").write_text(
        json.dumps({"changes": "c", "provenance": "p"})
    )


class TestDirSandboxOpen:
    def test_given_a_harness_with_other_files_when_opened_then_only_the_surface_is_copied(
        self, tmp_path: Path
    ) -> None:
        _, workcopy, _ = opened(tmp_path)
        root = Path(workcopy.root)
        assert sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) == [
            "arms/a1/tree/prompt.txt",
            "arms/a2/tree/prompt.txt",
            "feedback/base__c1__t0.md",
            "ledger/cases.jsonl",
            "ledger/ledger.jsonl",
        ]
        assert (slot(workcopy) / "tree" / "prompt.txt").read_text() == HARNESS

    def test_given_ledger_rows_when_opened_then_the_projection_holds_them_read_only(
        self, tmp_path: Path
    ) -> None:
        _, workcopy, _ = opened(tmp_path)
        ledger = Path(workcopy.root) / "ledger"
        assert (ledger / "ledger.jsonl").read_text() == ROW.model_dump_json() + "\n"
        assert (ledger / "cases.jsonl").read_text() == RESULT.model_dump_json() + "\n"
        assert [os.access(p, os.W_OK) for p in (ledger, *sorted(ledger.iterdir()))] == [
            False,
            False,
            False,
        ]

    def test_given_a_surface_that_matches_nothing_when_opened_then_it_is_an_error(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        surface = Surface(kind="prompt", root=str(root), include=("missing.txt",))
        with pytest.raises(SandboxError, match="no file under"):
            DirSandbox(tmp_path / "tmp").open(root, surface, ("a1",), [], [])

    def test_given_a_surface_that_may_be_empty_when_opened_then_a_slot_can_create_the_file(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        surface = Surface(kind="prompt", root=str(root), include=("missing.txt",))
        sandbox = DirSandbox(tmp_path / "tmp")
        workcopy = sandbox.open(root, surface, ("a1",), [], [], may_be_empty=True)
        tree = slot(workcopy) / "tree"
        assert (tree.is_dir(), list(tree.iterdir())) == (True, [])
        (tree / "missing.txt").write_text("new\n")
        manifest(workcopy)
        (arm,) = sandbox.collect(workcopy, PARENT, IDS)
        assert arm.files == (FileChange(path="missing.txt", content="new\n"),)
        assert arm.diff == "--- /dev/null\n+++ b/missing.txt\n@@ -0,0 +1 @@\n+new\n"
        assert surface_files(root, surface, may_be_empty=True) == {}

    def test_given_a_symlink_in_the_surface_when_read_then_it_is_an_error(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        (root / "prompt.txt").unlink()
        (root / "prompt.txt").symlink_to("/etc/hosts")
        with pytest.raises(SandboxError, match=r"symlink or a non-text file: prompt\.txt"):
            surface_files(root, make_surface(root))


class TestDirSandboxCollect:
    def test_given_an_edited_slot_when_collected_then_the_engine_computes_the_diff(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        (slot(workcopy) / "tree" / "prompt.txt").write_text(HARNESS + "Cite sources.\n")
        manifest(workcopy)
        change = FileChange(path="prompt.txt", content=HARNESS + "Cite sources.\n")
        assert sandbox.collect(workcopy, PARENT, IDS) == (
            Arm(
                id="e1-a1",
                parent_id="base",
                kind="candidate",
                diff=(
                    "--- a/prompt.txt\n+++ b/prompt.txt\n@@ -1 +1,2 @@\n"
                    " Answer the question that is asked.\n+Cite sources.\n"
                ),
                files=(change,),
                manifest=Manifest(changes="c", provenance="p"),
                fingerprint=arm_fingerprint("parent-print", (change,)),
            ),
        )

    def test_given_an_untouched_slot_when_collected_then_it_is_not_an_arm(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        assert sandbox.collect(workcopy, PARENT, IDS) == ()

    def test_given_a_new_and_a_deleted_file_when_collected_then_both_are_changes(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        (slot(workcopy) / "tree" / "prompt.txt").unlink()
        (slot(workcopy) / "tree" / "sub").mkdir()
        (slot(workcopy) / "tree" / "sub" / "scorer.py").write_text("PASS = True\n")
        (arm,) = sandbox.collect(workcopy, PARENT, IDS)
        assert arm.files == (
            FileChange(path="prompt.txt", content=None),
            FileChange(path="sub/scorer.py", content="PASS = True\n"),
        )
        assert arm.diff == (
            "--- a/prompt.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-Answer the question that is asked.\n"
            "--- /dev/null\n+++ b/sub/scorer.py\n@@ -0,0 +1 @@\n+PASS = True\n"
        )
        assert arm.manifest is None

    def test_given_a_symlink_in_a_slot_when_collected_then_it_is_listed_and_not_followed(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        outside = tmp_path / "outside.txt"
        outside.write_text("the benchmark\n")
        (slot(workcopy) / "tree" / "prompt.txt").unlink()
        (slot(workcopy) / "tree" / "prompt.txt").symlink_to(outside)
        (slot(workcopy) / "tree" / "linked").symlink_to(tmp_path)
        (arm,) = sandbox.collect(workcopy, PARENT, IDS)
        assert (arm.symlinks, arm.files, arm.diff) == (("linked", "prompt.txt"), (), "")

    def test_given_a_non_text_file_when_collected_then_it_is_listed_as_binary(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        (slot(workcopy) / "tree" / "prompt.txt").write_bytes(b"\xff\xfe\x00")
        (arm,) = sandbox.collect(workcopy, PARENT, IDS)
        assert (arm.binary, arm.files) == (("prompt.txt",), ())

    def test_given_a_broken_manifest_when_collected_then_the_arm_has_none(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        (slot(workcopy) / "tree" / "prompt.txt").write_text("x\n")
        (slot(workcopy) / "manifest.json").write_text('{"changes": "only this"}')
        (slot(workcopy, "a2") / "tree" / "prompt.txt").write_text("y\n")
        (slot(workcopy, "a2") / "manifest.json").write_text("not json")
        assert [a.manifest for a in sandbox.collect(workcopy, PARENT, IDS)] == [None, None]

    def test_given_a_change_outside_every_slot_when_collected_then_it_is_never_seen(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        (Path(workcopy.root) / "arms" / "escape.txt").write_text("x")
        (Path(workcopy.root) / "stray.txt").write_text("x")
        assert sandbox.collect(workcopy, PARENT, IDS) == ()


class TestDirSandboxClose:
    def test_given_an_open_working_copy_when_closed_then_the_folder_is_gone(
        self, tmp_path: Path
    ) -> None:
        sandbox, workcopy, _ = opened(tmp_path)
        sandbox.close(workcopy)
        assert Path(workcopy.root).exists() is False
        assert list((tmp_path / "tmp").iterdir()) == []


class TestDirSandboxEvidence:
    def test_given_scored_runs_when_opened_then_each_has_its_failed_criteria_and_reasons(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        result = RESULT.model_copy(
            update={
                "case_id": "area/task one",
                "reward": 0.5,
                "criteria": (
                    CriterionResult(id="C-001", verdict="pass", reason="stated"),
                    CriterionResult(id="C-002", verdict="fail", reason="the ratio\n is missing"),
                    CriterionResult(id="C-003", verdict="ungraded", reason="no reply"),
                    CriterionResult(id="C-004", verdict="pass"),
                ),
            }
        )
        sandbox = DirSandbox(tmp_path / "tmp")
        workcopy = sandbox.open(root, make_surface(root), ("a1",), [ROW], [result])
        feedback = Path(workcopy.root) / "feedback" / "base__area_task_one__t0.md"
        assert feedback.read_text("utf-8") == (
            "# base on area/task one, trial 0\n\n"
            "Status scored; 2 of 4 criteria passed; reward 0.5000.\n\n"
            "## Criteria not passed, with the judge's reason\n\n"
            "- C-002 (fail): the ratio is missing\n"
            "- C-003 (ungraded): no reply\n"
        )
        with pytest.raises(PermissionError):
            feedback.write_text("edited")
        sandbox.close(workcopy)
        assert not Path(workcopy.root).exists()

    def test_given_a_run_with_a_trace_when_opened_then_the_copy_holds_it_with_long_text_cut(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        trace = tmp_path / "run" / "trace.jsonl"
        trace.parent.mkdir()
        lines = [
            {"kind": "tool_call", "tool": "read_file", "args": {"path": "a.docx", "offset": 0}},
            {"kind": "tool_result", "result": "x" * 2_500, "parts": ["y" * 2_001, 7]},
        ]
        trace.write_text("".join(json.dumps(line) + "\n" for line in lines), "utf-8")
        result = RESULT.model_copy(update={"trace_path": str(trace)})
        missing = RESULT.model_copy(update={"arm_id": "other", "trace_path": str(trace) + ".no"})
        workcopy = DirSandbox(tmp_path / "tmp").open(
            root, make_surface(root), ("a1",), [ROW], [result, missing]
        )
        traces = Path(workcopy.root) / "traces"
        assert sorted(p.name for p in traces.iterdir()) == ["base__c1__t0.jsonl"]
        kept = [
            json.loads(line) for line in (traces / "base__c1__t0.jsonl").read_text().splitlines()
        ]
        assert kept == [
            lines[0],
            {
                "kind": "tool_result",
                "result": "x" * 2_000 + " [cut: 500 more characters]",
                "parts": ["y" * 2_000 + " [cut: 1 more characters]", 7],
            },
        ]
        with pytest.raises(PermissionError):
            (traces / "new.jsonl").write_text("x")

    def test_given_a_very_long_trace_when_trimmed_then_the_lines_past_the_limit_are_counted(
        self, tmp_path: Path
    ) -> None:
        trace = tmp_path / "trace.jsonl"
        trace.write_text("".join(json.dumps({"seq": i}) + "\n" for i in range(450)), "utf-8")
        text = trimmed_trace(trace)
        assert text is not None
        kept = [json.loads(line) for line in text.splitlines()]
        assert (len(kept), kept[399], kept[400]) == (401, {"seq": 399}, {"cut": 50})
        (tmp_path / "not.jsonl").write_text("not json\n", "utf-8")
        assert trimmed_trace(tmp_path / "not.jsonl") is None


class TestWhatMayOnlyBeRead:
    def test_given_reference_files_when_opened_then_they_are_copied_read_only_outside_the_arms(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        (root / "notes").mkdir()
        (root / "notes" / "guide.md").write_text("how the harness is built\n")
        (root / "engine.py").write_text("SECRET = 1\n")
        surface = make_surface(root).model_copy(update={"reference": ("notes/**",)})
        sandbox = DirSandbox(tmp_path / "tmp")
        workcopy = sandbox.open(root, surface, ("a1",), [ROW], [RESULT])
        copied = Path(workcopy.root) / "reference" / "notes" / "guide.md"
        assert copied.read_text() == "how the harness is built\n"
        assert not os.access(copied, os.W_OK)
        assert not os.access(copied.parent, os.W_OK)
        everything = sorted(
            p.relative_to(workcopy.root).as_posix()
            for p in Path(workcopy.root).rglob("*")
            if p.is_file()
        )
        assert "arms/a1/tree/notes/guide.md" not in everything
        assert not [name for name in everything if name.endswith("engine.py")]
        sandbox.close(workcopy)
        assert not Path(workcopy.root).exists()

    def test_given_a_change_to_a_reference_copy_when_collected_then_it_is_in_no_arm(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        (root / "notes").mkdir()
        (root / "notes" / "guide.md").write_text("how the harness is built\n")
        surface = make_surface(root).model_copy(update={"reference": ("notes/**",)})
        sandbox = DirSandbox(tmp_path / "tmp")
        workcopy = sandbox.open(root, surface, ("a1",), [ROW], [RESULT])
        (slot(workcopy) / "tree" / "prompt.txt").write_text(HARNESS + "Cite sources.\n")
        manifest(workcopy)
        (arm,) = sandbox.collect(workcopy, PARENT, IDS)
        assert arm.changed_paths == ("prompt.txt",)

    def test_given_earlier_arms_when_opened_then_each_diff_is_there_read_only(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        earlier = Arm(
            id="e1-a1", parent_id="base", kind="candidate", diff="+a line\n", fingerprint="f"
        )
        sandbox = DirSandbox(tmp_path / "tmp")
        workcopy = sandbox.open(root, make_surface(root), ("a1",), [ROW], [RESULT], [earlier])
        kept = Path(workcopy.root) / "attempts" / "e1-a1.diff"
        assert kept.read_text() == "+a line\n"
        assert not os.access(kept, os.W_OK)
