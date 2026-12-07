"""LAB as a `BenchmarkAdapter`: the tasks of one sparse checkout, staged and judged.

    cases(split)   one case per declared task; ``search`` tasks are the engine's full stage,
                   ``held_out`` tasks its held-out set, and there is no cheap stage
    stage          the task's documents copied to ``<workdir>/documents``, an empty
                   ``<workdir>/output``, and the task's own instructions as the prompt
    score          ``<workdir>/output`` read, converted to text, one judge call per criterion;
                   every call's tokens and cost written to ``<workdir>/judge.jsonl``

The checkout is read on every call, so a change to a task, a document or the pinned commit
after the declaration shows in `content_hash`, and a change to the judge, the reader or a
rubric shows in `scorer_hash`.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Literal

from auto_hillclimb.adapters.benchmarks.lab.fetch import load_record
from auto_hillclimb.adapters.benchmarks.lab.judge import RubricJudge
from auto_hillclimb.adapters.benchmarks.lab.reading import OutputReader, PackageReader
from auto_hillclimb.adapters.benchmarks.lab.scoring import DEFAULT_PARALLEL, TaskScore, score_task
from auto_hillclimb.adapters.benchmarks.lab.task import TASK_FILENAME, LabTask, load_task
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseInput,
    CaseScore,
    CriterionResult,
    Limits,
    RunOutcome,
    Split,
)

__all__ = ["JUDGE_LOG", "SCORE_FILE", "SCORING_VERSION", "LabBenchmark", "LabSplit"]

#: LAB's own split of its tasks: ``search`` tasks are climbed on, ``held_out`` ones are not
#: seen until the end. With one task everything is ``search``.
LabSplit = Literal["search", "held_out"]

#: Names the scoring rules in the scorer hash. Change it when a rule in scoring.py changes.
SCORING_VERSION: Final = "lab-scoring-2"

JUDGE_LOG: Final = "judge.jsonl"
SCORE_FILE: Final = "score.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LabBenchmark:
    def __init__(
        self,
        root: Path,
        tasks: Sequence[str],
        judge: RubricJudge,
        *,
        held_out: Sequence[str] = (),
        reader: OutputReader | None = None,
        parallel: int = DEFAULT_PARALLEL,
    ) -> None:
        """
        Args:
            root: A checkout made by ``auto-hillclimb bench fetch lab``.
            tasks: Every task this benchmark holds, as ``<practice-area>/<task>``.
            held_out: The tasks among them kept out of the search.
        """
        if not tasks:
            raise BenchmarkError("a LAB benchmark needs at least one task")
        unknown = sorted(set(held_out) - set(tasks))
        if unknown:
            raise BenchmarkError(f"held-out tasks not among the tasks: {', '.join(unknown)}")
        self._root = root
        self._tasks = tuple(dict.fromkeys(tasks))
        self._held_out = frozenset(held_out)
        self._judge = judge
        self._reader = reader or PackageReader()
        self._parallel = parallel

    def split_of(self, task_id: str) -> LabSplit:
        return "held_out" if task_id in self._held_out else "search"

    def task(self, task_id: str) -> LabTask:
        if task_id not in self._tasks:
            raise BenchmarkError(f"{task_id} is not a task of this benchmark")
        return load_task(self._root / "tasks" / task_id, task_id=task_id)

    def cases(self, split: Split) -> tuple[Case, ...]:
        if split == "cheap":
            return ()
        wanted: LabSplit = "search" if split == "full" else "held_out"
        cases: list[Case] = []
        for task_id in self._tasks:
            if self.split_of(task_id) != wanted:
                continue
            task = self.task(task_id)
            cases.append(
                Case(
                    id=task_id,
                    prompt=task.instructions,
                    split=split,
                    metadata={
                        "lab_split": wanted,
                        "title": task.title,
                        "deliverables": list(task.expected_filenames),
                        "criteria": len(task.criteria),
                    },
                )
            )
        return tuple(cases)

    def stage(self, case: Case, workdir: Path) -> CaseInput:
        """Lay the case out in ``workdir``. The prompt is the task's instructions, unchanged;
        where the documents are and what to name the deliverables is stated in ``context``."""
        task = self.task(case.id)
        source = task.documents_dir
        if not source.is_dir():
            raise BenchmarkError(f"{case.id} has no documents folder at {source}")
        documents = workdir / "documents"
        if documents.exists():
            shutil.rmtree(documents)
        workdir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, documents)
        (workdir / "output").mkdir(exist_ok=True)
        files = tuple(
            sorted(p.relative_to(workdir).as_posix() for p in documents.rglob("*") if p.is_file())
        )
        names = ", ".join(f"`{name}`" for name in task.expected_filenames)
        context = (
            f"The task's documents are in `documents/` and are read only: {', '.join(files)}. "
            f"Write each deliverable into `output/` under exactly this file name: {names}."
        )
        return CaseInput(
            case_id=case.id,
            prompt=task.instructions,
            context=context,
            workdir=str(workdir),
            files=files,
        )

    def release(self, staged: CaseInput) -> None:
        return None

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        if outcome.workdir is None:
            raise BenchmarkError("a LAB run is scored from its working folder, and none was given")
        workdir = Path(outcome.workdir)
        score = await self.score_run(case.id, workdir, max_cost_usd=limits.max_cost_usd)
        return CaseScore(
            criteria=tuple(
                CriterionResult(
                    id=c.criterion_id,
                    verdict=c.verdict,
                    reason=c.reasoning or c.ungraded_reason or "",
                )
                for c in score.criteria
            ),
            usage=score.usage,
            cost_usd=score.cost_usd,
        )

    async def score_run(
        self, task_id: str, run_dir: Path, *, max_cost_usd: float | None = None
    ) -> TaskScore:
        """Judge ``run_dir/output`` against the task and write the per-call record there."""
        score = await score_task(
            self.task(task_id),
            run_dir,
            self._judge,
            parallel=self._parallel,
            reader=self._reader,
            max_cost_usd=max_cost_usd,
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(c.as_dict(), sort_keys=True) for c in score.criteria]
        (run_dir / JUDGE_LOG).write_text("".join(f"{line}\n" for line in lines), "utf-8")
        (run_dir / SCORE_FILE).write_text(
            json.dumps(score.as_dict(), indent=1, sort_keys=True) + "\n", "utf-8"
        )
        return score

    def content_hash(self) -> str:
        """The pinned commit, each task's ``task.json`` and each of its documents."""
        record = load_record(self._root)
        body: list[object] = [record.url, record.tag, record.commit]
        for task_id in self._tasks:
            task = self.task(task_id)
            documents = task.documents_dir
            body.append(
                [
                    task_id,
                    self.split_of(task_id),
                    _sha256(task.task_dir / TASK_FILENAME),
                    [
                        [path.relative_to(documents).as_posix(), _sha256(path)]
                        for path in sorted(documents.rglob("*"))
                        if path.is_file()
                    ],
                ]
            )
        return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()

    def scorer_hash(self) -> str:
        """The judge (model, prompt, schema, settings), the reader, the scoring rules and
        every task's rubric text."""
        rubric = [
            [
                task_id,
                self.task(task_id).title,
                [
                    [c.id, c.title, c.match_criteria, list(c.deliverables)]
                    for c in self.task(task_id).criteria
                ],
            ]
            for task_id in self._tasks
        ]
        body = json.dumps(
            [SCORING_VERSION, self._judge.config.identity(), self._reader.reader_id, rubric]
        )
        return hashlib.sha256(body.encode("utf-8")).hexdigest()
