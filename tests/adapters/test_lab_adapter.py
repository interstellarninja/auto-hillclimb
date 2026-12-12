from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.adapter import JUDGE_LOG, SCORE_FILE, LabBenchmark
from auto_hillclimb.adapters.benchmarks.lab.factory import create
from auto_hillclimb.adapters.benchmarks.lab.fetch import FETCH_RECORD, cache_root, load_record
from auto_hillclimb.adapters.benchmarks.lab.judge import RUBRIC_CRITERION_PROMPT, JudgeConfig
from auto_hillclimb.adapters.benchmarks.lab.reading import PackageReader
from auto_hillclimb.core.errors import BenchmarkError, ClimbRefused
from auto_hillclimb.core.reward import CriterionPassRate
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    Arm,
    Budget,
    CaseInput,
    CaseScore,
    CriterionResult,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)
from auto_hillclimb.engine.runner import Cell, Runner
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.ledger import FileLedger
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.lab_support import (
    CONFIG,
    CRITERIA,
    JUDGE_MODEL,
    MEMO,
    METER,
    OTHER_TASK_ID,
    TASK,
    TASK_ID,
    CannedModel,
    make_judge,
    make_lab_root,
    make_task,
    reply,
    write_docx,
    write_xlsx,
)
from tests.support import make_climb

LIMITS = Limits(timeout_s=5.0)
LEVERAGE = str(CRITERIA[1]["title"])


def benchmark(tmp_path: Path, model: CannedModel | None = None) -> LabBenchmark:
    return LabBenchmark(make_lab_root(tmp_path), (TASK_ID,), make_judge(model))


class TestLabBenchmarkCases:
    def test_given_one_task_when_listed_then_it_is_a_search_case_in_the_full_stage(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        assert bench.cases("full") == (
            Case(
                id=TASK_ID,
                prompt=str(TASK["instructions"]),
                split="full",
                metadata={
                    "lab_split": "search",
                    "title": "Check a Covenant Memo — Deviation Analysis",
                    "deliverables": [MEMO],
                    "criteria": 4,
                },
            ),
        )
        assert (bench.cases("spike"), bench.cases("held_out")) == ((), ())
        assert bench.split_of(TASK_ID) == "search"

    def test_given_a_held_out_task_when_listed_then_it_is_kept_out_of_the_search(
        self, tmp_path: Path
    ) -> None:
        root = make_lab_root(tmp_path, TASK_ID, OTHER_TASK_ID)
        bench = LabBenchmark(
            root, (TASK_ID, OTHER_TASK_ID), make_judge(), held_out=(OTHER_TASK_ID,)
        )
        assert [c.id for c in bench.cases("full")] == [TASK_ID]
        assert [(c.id, c.split, c.metadata["lab_split"]) for c in bench.cases("held_out")] == [
            (OTHER_TASK_ID, "held_out", "held_out")
        ]

    def test_given_no_tasks_or_an_unknown_held_out_task_when_built_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        root = make_lab_root(tmp_path)
        with pytest.raises(BenchmarkError, match="at least one task"):
            LabBenchmark(root, (), make_judge())
        with pytest.raises(BenchmarkError, match="held-out tasks not among the tasks: x/y"):
            LabBenchmark(root, (TASK_ID,), make_judge(), held_out=("x/y",))
        with pytest.raises(BenchmarkError, match="x/y is not a task of this benchmark"):
            LabBenchmark(root, (TASK_ID,), make_judge()).task("x/y")


class TestLabBenchmarkStage:
    def test_given_a_case_when_staged_then_documents_are_copied_and_deliverables_are_named(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("full")
        workdir = tmp_path / "work"
        staged = bench.stage(case, workdir)
        assert staged == CaseInput(
            case_id=TASK_ID,
            prompt="Review the certificate against the agreement. Output: `covenant-memo.docx`.",
            context=(
                "The task's documents are in `documents/` and are read only: "
                "documents/agreement.docx, documents/certificate.txt. "
                "Write each deliverable into `output/` under exactly this file name: "
                "`covenant-memo.docx`."
            ),
            workdir=str(workdir),
            files=("documents/agreement.docx", "documents/certificate.txt"),
        )
        assert (workdir / "documents" / "certificate.txt").read_text() == "Leverage: 3.25x\n"
        assert list((workdir / "output").iterdir()) == []
        assert sorted(p.name for p in workdir.iterdir()) == ["documents", "output"]

    def test_given_a_staged_folder_when_staged_again_then_the_documents_are_fresh(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("full")
        workdir = tmp_path / "work"
        bench.stage(case, workdir)
        (workdir / "documents" / "certificate.txt").write_text("tampered", "utf-8")
        bench.stage(case, workdir)
        assert (workdir / "documents" / "certificate.txt").read_text() == "Leverage: 3.25x\n"


class TestLabReadableCopies:
    def copies(self, tmp_path: Path) -> LabBenchmark:
        root = make_lab_root(tmp_path)
        write_xlsx(
            root / "tasks" / TASK_ID / "documents" / "summary.xlsx",
            [("Income", [["Line", "Q1"], ["EBITDA", 9.9]])],
        )
        return LabBenchmark(root, (TASK_ID,), make_judge(), readable_copies=True)

    def test_given_readable_copies_when_staged_then_each_word_and_excel_file_has_a_text_twin(
        self, tmp_path: Path
    ) -> None:
        bench = self.copies(tmp_path)
        (case,) = bench.cases("full")
        workdir = tmp_path / "work"
        staged = bench.stage(case, workdir)
        documents = workdir / "documents"
        assert sorted(p.name for p in documents.iterdir()) == [
            "agreement.docx",
            "agreement.docx.txt",
            "certificate.txt",
            "summary.xlsx",
            "summary.xlsx.txt",
        ]
        assert (documents / "agreement.docx.txt").read_text() == (
            "# Credit Agreement\n\nLimit 3.50x.\n"
        )
        assert "| EBITDA | 9.9 |" in (documents / "summary.xlsx.txt").read_text()
        assert staged.prompt == bench.task(TASK_ID).instructions
        assert staged.files == tuple(f"documents/{p.name}" for p in sorted(documents.iterdir()))
        assert (staged.context or "").endswith(
            "Each Word and Excel document also has a plain-text copy beside it, with `.txt` "
            "added to its name, holding the same text and tables: "
            "`documents/agreement.docx.txt`, `documents/summary.xlsx.txt`."
        )
        assert sorted(p.name for p in workdir.iterdir()) == ["documents", "output"]

    def test_given_a_broken_document_when_staged_then_it_gets_no_copy_and_is_not_named(
        self, tmp_path: Path
    ) -> None:
        bench = self.copies(tmp_path)
        (bench.task(TASK_ID).documents_dir / "summary.xlsx").write_bytes(b"not a zip")
        (case,) = bench.cases("full")
        staged = bench.stage(case, tmp_path / "work")
        assert not (tmp_path / "work" / "documents" / "summary.xlsx.txt").exists()
        assert (staged.context or "").endswith("`documents/agreement.docx.txt`.")

    def test_given_copies_on_or_off_when_hashed_then_only_the_content_hash_tells_them_apart(
        self, tmp_path: Path
    ) -> None:
        on = self.copies(tmp_path)
        off = LabBenchmark(tmp_path / "lab", (TASK_ID,), make_judge())
        assert on.content_hash() != off.content_hash()
        assert on.scorer_hash() == off.scorer_hash()

    def test_given_copies_off_when_staged_then_staging_and_the_hash_are_as_before(
        self, tmp_path: Path
    ) -> None:
        # The content hash of a declaration without the option, pinned so that adding the
        # option can never move a stored climb's benchmark hash.
        bench = benchmark(tmp_path)
        assert (
            bench.content_hash()
            == LabBenchmark(
                tmp_path / "lab", (TASK_ID,), make_judge(), readable_copies=False
            ).content_hash()
        )
        (case,) = bench.cases("full")
        bench.stage(case, tmp_path / "work")
        assert not list((tmp_path / "work" / "documents").glob("*.txt.txt"))
        assert not (tmp_path / "work" / "documents" / "agreement.docx.txt").exists()

    @pytest.mark.skipif(
        not (cache_root("v1.4.0") / "tasks" / "banking-finance").is_dir(),
        reason="the LAB v1.4.0 tasks are not fetched on this machine",
    )
    def test_given_the_fetched_covenant_task_when_staged_then_every_binary_document_is_readable(
        self, tmp_path: Path
    ) -> None:
        task_id = "banking-finance/compare-compliance-certificate-against-financial-covenants"
        root = cache_root("v1.4.0")
        if not (root / "tasks" / task_id).is_dir():
            pytest.skip(f"{task_id} is not fetched")
        bench = LabBenchmark(root, (task_id,), make_judge(), readable_copies=True)
        (case,) = bench.cases("full")
        staged = bench.stage(case, tmp_path / "work")
        documents = tmp_path / "work" / "documents"
        binaries = sorted(p.name for p in documents.iterdir() if p.suffix in (".docx", ".xlsx"))
        assert len(binaries) == 4
        for name in binaries:
            text = (documents / f"{name}.txt").read_text("utf-8")
            assert len(text) > 1000 and "PK" not in text[:4]
        assert "Q1 2025" in (documents / "q1-2025-financial-summary.xlsx.txt").read_text()
        assert all(f"`documents/{name}.txt`" in (staged.context or "") for name in binaries)


class TestLabBenchmarkScore:
    async def test_given_a_run_with_its_deliverable_when_scored_then_each_call_is_on_record(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path, CannedModel({LEVERAGE: [reply("fail", "it says 3.10x")]}))
        (case,) = bench.cases("full")
        workdir = tmp_path / "work"
        bench.stage(case, workdir)
        write_docx(workdir / "output" / MEMO)
        limits = LIMITS.model_copy(update={"max_cost_usd": 1.0})
        score = await bench.score(case, RunOutcome(workdir=str(workdir)), limits)
        row = UsageRow(model=JUDGE_MODEL, role="judge", input_tokens=1000, output_tokens=100)
        assert score == CaseScore(
            criteria=(
                CriterionResult(id="C-001", verdict="pass", reason="because"),
                CriterionResult(id="C-002", verdict="fail", reason="it says 3.10x"),
                CriterionResult(id="C-003", verdict="pass", reason="because"),
                CriterionResult(id="C-004", verdict="pass", reason="because"),
            ),
            usage=(row,) * 4,
            cost_usd=0.0048,
        )
        logged = [json.loads(line) for line in (workdir / JUDGE_LOG).read_text().splitlines()]
        assert [
            (r["criterion_id"], r["verdict"], r["input_tokens"], r["cost_usd"]) for r in logged
        ] == [
            ("C-001", "pass", 1000, 0.0012),
            ("C-002", "fail", 1000, 0.0012),
            ("C-003", "pass", 1000, 0.0012),
            ("C-004", "pass", 1000, 0.0012),
        ]
        summary = json.loads((workdir / SCORE_FILE).read_text())
        assert (summary["all_passed"], summary["criterion_pass_rate"]) == (False, 0.75)
        assert (summary["judge_calls"], summary["judge_cost_usd"]) == (4, 0.0048)

    async def test_given_an_outcome_with_no_working_folder_when_scored_then_it_is_an_error(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (case,) = bench.cases("full")
        with pytest.raises(BenchmarkError, match="scored from its working folder"):
            await bench.score(case, RunOutcome(output="the memo, as text"), LIMITS)


class TestLabBenchmarkHashes:
    def test_given_an_unchanged_checkout_when_hashed_twice_then_both_hashes_are_stable(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        assert bench.content_hash() == bench.content_hash()
        assert bench.scorer_hash() == bench.scorer_hash()
        assert (len(bench.content_hash()), len(bench.scorer_hash())) == (64, 64)

    def test_given_a_changed_document_when_hashed_then_only_the_content_hash_changes(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        before = (bench.content_hash(), bench.scorer_hash())
        path = tmp_path / "lab" / "tasks" / TASK_ID / "documents" / "certificate.txt"
        path.write_text("Leverage: 9.99x\n", "utf-8")
        assert bench.content_hash() != before[0]
        assert bench.scorer_hash() == before[1]

    def test_given_another_pinned_commit_when_hashed_then_the_content_hash_changes(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        before = bench.content_hash()
        root = tmp_path / "lab"
        moved = load_record(root).model_copy(update={"commit": "0" * 40})
        (root / FETCH_RECORD).write_text(moved.model_dump_json(), "utf-8")
        assert bench.content_hash() != before

    def test_given_a_checkout_with_no_fetch_record_when_hashed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        (tmp_path / "lab" / FETCH_RECORD).unlink()
        with pytest.raises(BenchmarkError, match="not a LAB checkout made by"):
            bench.content_hash()

    @pytest.mark.parametrize(
        "config",
        [
            replace(CONFIG, prompt=RUBRIC_CRITERION_PROMPT.replace("legal AI agent", "agent")),
            replace(CONFIG, judge_model="another-judge"),
        ],
        ids=["prompt", "model"],
    )
    def test_given_a_judge_with_another_prompt_or_model_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path, config: JudgeConfig
    ) -> None:
        root = make_lab_root(tmp_path)
        first = LabBenchmark(root, (TASK_ID,), make_judge())
        second = LabBenchmark(root, (TASK_ID,), make_judge(config=config))
        assert first.scorer_hash() != second.scorer_hash()
        assert first.content_hash() == second.content_hash()

    def test_given_an_edited_rubric_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        bench = benchmark(tmp_path)
        before = bench.scorer_hash()
        easier = [{**CRITERIA[0], "match_criteria": "PASS always."}, *CRITERIA[1:]]
        make_task(tmp_path / "lab", TASK_ID, criteria=easier)
        assert bench.scorer_hash() != before

    def test_given_another_reader_when_hashed_then_the_scorer_hash_changes(
        self, tmp_path: Path
    ) -> None:
        class OtherReader(PackageReader):
            @property
            def reader_id(self) -> str:
                return "another-reader"

        root = make_lab_root(tmp_path)
        first = LabBenchmark(root, (TASK_ID,), make_judge())
        second = LabBenchmark(root, (TASK_ID,), make_judge(), reader=OtherReader())
        assert first.scorer_hash() != second.scorer_hash()


class WritingTarget:
    """A target that writes the memo into the staged ``output/`` folder, or writes nothing."""

    def __init__(self, surface: Surface, *, writes: bool) -> None:
        self._surface = surface
        self._writes = writes

    def surface(self) -> Surface:
        return self._surface

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        return Variant(arm_id=arm.id, root=str(dest))

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        if self._writes:
            write_docx(Path(case.workdir) / "output" / MEMO)
        return RunOutcome(output="done", cost_usd=0.01)

    async def close(self, variant: Variant) -> None:
        return None


class TestLabBenchmarkThroughTheEngine:
    async def run_cell(
        self, tmp_path: Path, *, writes: bool, model: CannedModel
    ) -> tuple[object, ...]:
        bench = benchmark(tmp_path, model)
        climb = make_climb(tmp_path)
        ledger = FileLedger(tmp_path / "run")
        ledger.declare(climb, benchmark_hash="b", scorer_hash="s")
        gate = BudgetGuard(cap_usd=1.0, cell_estimate_usd=0.05)
        runner = Runner(
            target=WritingTarget(climb.surface, writes=writes),
            benchmark=bench,
            reward=CriterionPassRate(),
            gate=gate,
            meter=METER,
            ledger=ledger,
            budget=Budget(cap_usd=1.0, max_epochs=1, case_timeout_s=5.0, cell_estimate_usd=0.05),
            clock=lambda: 0.0,
        )
        variant = Variant(arm_id="base", root=str(tmp_path))
        (case,) = bench.cases("full")
        batch = await runner.run([Cell(variant=variant, case=case, trial=0)])
        result = batch.results[("base", TASK_ID, 0)]
        return (
            result.status,
            result.reward,
            [c.verdict for c in result.criteria],
            result.agent_cost_usd,
            result.judge_cost_usd,
            round(gate.spent_usd, 6),
        )

    async def test_given_a_run_that_wrote_its_deliverable_when_run_then_the_reward_is_the_pass_rate(
        self, tmp_path: Path
    ) -> None:
        model = CannedModel({LEVERAGE: [reply("fail")]})
        assert await self.run_cell(tmp_path, writes=True, model=model) == (
            "scored",
            0.75,
            ["pass", "fail", "pass", "pass"],
            0.01,
            0.0048,
            0.0148,
        )

    async def test_given_a_run_that_wrote_nothing_when_run_then_it_is_scored_zero_not_an_error(
        self, tmp_path: Path
    ) -> None:
        model = CannedModel()
        assert await self.run_cell(tmp_path, writes=False, model=model) == (
            "scored",
            0.0,
            ["fail", "fail", "fail", "fail"],
            0.01,
            0.0,
            0.01,
        )
        assert model.requests == []


class TestLabFactory:
    def test_given_an_option_the_factory_does_not_read_when_created_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={
                "benchmark": "lab",
                "benchmark_options": {"tasks": ["a/b"], "root": str(tmp_path), "held_ot": []},
            }
        )
        with pytest.raises(ClimbRefused, match="held_ot"):
            create(climb, METER)

    def test_given_readable_copies_when_created_then_it_must_be_true_or_false(
        self, tmp_path: Path
    ) -> None:
        def made(value: object) -> LabBenchmark:
            climb = make_climb(tmp_path).model_copy(
                update={
                    "benchmark": "lab",
                    "benchmark_options": {
                        "tasks": [TASK_ID],
                        "root": str(make_lab_root(tmp_path / str(value))),
                        "readable_copies": value,
                    },
                }
            )
            return create(climb, METER)

        assert made(True).content_hash() != made(False).content_hash()
        with pytest.raises(ClimbRefused, match="readable_copies must be true or false"):
            made("yes")


class TestLabBenchmarkContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> BenchmarkKit:
        root = make_lab_root(tmp_path)
        return BenchmarkKit(
            make=lambda: LabBenchmark(root, (TASK_ID,), make_judge(None)),
            workdirs=tmp_path / "cells",
        )
