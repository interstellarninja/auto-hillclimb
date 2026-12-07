from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.fetch import cache_root
from auto_hillclimb.adapters.benchmarks.lab.task import Criterion, load_task
from auto_hillclimb.core.errors import BenchmarkError
from tests.lab_support import CRITERIA, MEMO, TASK_ID, make_task

PINNED = (
    cache_root("v1.4.0")
    / "tasks/banking-finance/compare-compliance-certificate-against-financial-covenants"
)


class TestLoadTask:
    def test_given_a_task_in_the_v140_shape_when_loaded_then_every_field_is_read(
        self, tmp_path: Path
    ) -> None:
        folder = make_task(tmp_path)
        task = load_task(folder)
        assert (task.task_id, task.title, task.work_type) == (
            TASK_ID,
            "Check a Covenant Memo — Deviation Analysis",
            "review",
        )
        assert task.instructions == (
            "Review the certificate against the agreement. Output: `covenant-memo.docx`."
        )
        assert task.tags == ("Banking & Finance", "covenant-compliance")
        assert (task.deliverables, task.expected_filenames) == ({MEMO: MEMO}, (MEMO,))
        assert task.criteria[1] == Criterion(
            id="C-002",
            title="Leverage ratio is 3.25x",
            match_criteria="PASS if the memo states leverage of 3.25x. FAIL otherwise.",
            deliverables=(MEMO,),
        )
        assert [c.id for c in task.criteria] == ["C-001", "C-002", "C-003", "C-004"]
        assert task.documents_dir == folder.resolve() / "documents"

    def test_given_a_task_three_folders_deep_when_loaded_with_its_id_then_the_id_is_kept(
        self, tmp_path: Path
    ) -> None:
        folder = make_task(tmp_path, "funds/draft-lpa/scenario-01")
        assert load_task(folder, task_id="funds/draft-lpa/scenario-01").task_id == (
            "funds/draft-lpa/scenario-01"
        )

    def test_given_keys_this_loader_has_never_seen_when_loaded_then_they_are_ignored(
        self, tmp_path: Path
    ) -> None:
        criteria = [{**c, "weight": 2} for c in CRITERIA]
        folder = make_task(tmp_path, criteria=criteria, evaluation_options={"x": 1})
        assert len(load_task(folder).criteria) == 4

    def test_given_instructions_in_a_file_beside_the_task_when_loaded_then_they_are_read(
        self, tmp_path: Path
    ) -> None:
        folder = make_task(tmp_path, instructions="")
        (folder / "instructions.md").write_text("Draft the memo.", "utf-8")
        assert load_task(folder).instructions == "Draft the memo."

    def test_given_a_shared_documents_folder_when_loaded_then_it_is_the_documents_folder(
        self, tmp_path: Path
    ) -> None:
        folder = make_task(tmp_path, docs_dir="../../dms")
        assert load_task(folder).documents_dir == (tmp_path / "tasks" / "dms").resolve()

    def test_given_two_criteria_with_one_id_when_loaded_then_the_task_is_refused(
        self, tmp_path: Path
    ) -> None:
        folder = make_task(tmp_path, criteria=[CRITERIA[0], CRITERIA[0]])
        with pytest.raises(BenchmarkError, match=r"duplicate criterion ids: \['C-001'\]"):
            load_task(folder)

    def test_given_no_criteria_when_loaded_then_the_task_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(BenchmarkError, match="does not match the LAB task shape"):
            load_task(make_task(tmp_path, criteria=[]))

    def test_given_a_criterion_on_an_undeclared_file_when_loaded_then_the_task_is_refused(
        self, tmp_path: Path
    ) -> None:
        orphan = {**CRITERIA[0], "id": "C-009", "deliverables": ["schedule.xlsx"]}
        folder = make_task(tmp_path, criteria=[*CRITERIA, orphan])
        with pytest.raises(BenchmarkError, match=r"C-009.*schedule\.xlsx.*can never pass"):
            load_task(folder)
        assert len(load_task(folder, strict=False).criteria) == 5

    @pytest.mark.parametrize(
        ("content", "message"),
        [
            (None, "no task.json in"),
            ("{not json", "cannot be read as JSON"),
            ("[1, 2]", "holds a list, not a JSON object"),
            (json.dumps({"title": "T"}), "does not match the LAB task shape"),
        ],
    )
    def test_given_a_task_file_that_is_missing_or_wrong_when_loaded_then_it_is_refused(
        self, tmp_path: Path, content: str | None, message: str
    ) -> None:
        if content is not None:
            (tmp_path / "task.json").write_text(content, "utf-8")
        with pytest.raises(BenchmarkError, match=message):
            load_task(tmp_path)


@pytest.mark.skipif(not PINNED.is_dir(), reason="the pinned LAB task has not been fetched")
class TestLoadTheFetchedTask:
    def test_given_the_pinned_task_at_v140_when_loaded_then_it_has_its_49_criteria(self) -> None:
        task = load_task(PINNED)
        assert task.task_id == (
            "banking-finance/compare-compliance-certificate-against-financial-covenants"
        )
        assert task.expected_filenames == ("deviation-analysis-memo.docx",)
        assert len(task.criteria) == 49
        assert {c.deliverables for c in task.criteria} == {("deviation-analysis-memo.docx",)}
        assert sorted(p.name for p in task.documents_dir.iterdir()) == [
            "cfo-transmittal-email.eml",
            "credit-agreement-excerpts.docx",
            "q1-2025-compliance-certificate.docx",
            "q1-2025-financial-summary.xlsx",
            "second-amendment.docx",
        ]
