"""Read and validate a LAB ``task.json`` before anything expensive happens.

The shape at ``v1.4.0`` (the same as at ``v1.0`` for the pinned banking and finance tasks)::

    {
      "title":        "Compare Compliance Certificate Against Financial Covenants — …",
      "work_type":    "review",
      "tags":         ["Banking & Finance", "covenant-compliance", …],
      "instructions": "Review the attached … Output: `deviation-analysis-memo.docx`.",
      "deliverables": {"deviation-analysis-memo.docx": "deviation-analysis-memo.docx"},
      "criteria":     [{"id": "C-001", "title": …, "deliverables": [...], "match_criteria": …}]
    }

- Unknown keys are ignored, not rejected: LAB keeps adding fields.
- A criterion scoped to a file the task never asks for is refused: it could never pass, and
  finding that out at load costs nothing while finding it out after 49 judge calls costs 49
  judge calls. Upstream does not check this. ``strict=False`` loads such a task anyway.
- A task with no criteria is refused, as upstream's ``validate_task_config`` refuses it.
- ``docs_dir`` is read: a task may point at a document folder shared with other tasks.
- The id of a task is its path under ``tasks/``; LAB's tasks carry no id field.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from auto_hillclimb.core.errors import BenchmarkError

__all__ = ["DOCUMENTS_DIRNAME", "TASK_FILENAME", "Criterion", "LabTask", "load_task"]

TASK_FILENAME: Final = "task.json"
DOCUMENTS_DIRNAME: Final = "documents"


class Criterion(BaseModel):
    """One rubric line: a pass-or-fail question about one or more named deliverables.

    ``match_criteria`` is prose in a fixed shape, "PASS if … FAIL if …", and goes to the
    judge word for word. It is often quantitative, which is why the judge must see the
    deliverable's real content.
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    match_criteria: str = Field(min_length=1)
    #: The files this criterion is graded against. Empty: everything the agent wrote.
    deliverables: tuple[str, ...] = ()


class LabTask(BaseModel):
    """A LAB task: what to do, what to hand back, and how it will be marked."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    title: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    #: ``{deliverable name: expected filename}``; the two are the same in every task seen.
    deliverables: dict[str, str] = Field(default_factory=dict)
    criteria: tuple[Criterion, ...] = Field(min_length=1)
    work_type: str | None = None
    tags: tuple[str, ...] = ()
    #: A document folder relative to the task's own, when the task shares one.
    docs_dir: str | None = None

    task_id: str = Field(min_length=1)
    task_dir: Path

    @property
    def documents_dir(self) -> Path:
        if self.docs_dir:
            return (self.task_dir / self.docs_dir).resolve()
        return self.task_dir / DOCUMENTS_DIRNAME

    @property
    def expected_filenames(self) -> tuple[str, ...]:
        """The files the agent is expected to leave in ``output/``, sorted."""
        return tuple(sorted(set(self.deliverables.values())))

    @model_validator(mode="after")
    def _criteria_have_one_id_each(self) -> Self:
        counts = Counter(c.id for c in self.criteria)
        duplicates = sorted(cid for cid, n in counts.items() if n > 1)
        if duplicates:
            raise ValueError(f"duplicate criterion ids: {duplicates}")
        return self


def _orphans(task: LabTask) -> dict[str, list[str]]:
    """Criteria graded against a file the task does not declare, by criterion id."""
    declared = set(task.deliverables.values()) | set(task.deliverables)
    if not declared:
        return {}
    return {
        criterion.id: sorted(set(criterion.deliverables) - declared)
        for criterion in task.criteria
        if set(criterion.deliverables) - declared
    }


def load_task(task_dir: Path, *, task_id: str | None = None, strict: bool = True) -> LabTask:
    """Load and validate the ``task.json`` in ``task_dir``.

    Raises:
        BenchmarkError: The file is missing, is not a JSON object, does not match the LAB
            shape, or (when ``strict``) scopes a criterion to an undeclared deliverable.
    """
    directory = task_dir.resolve()
    path = directory / TASK_FILENAME
    try:
        payload = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as exc:
        raise BenchmarkError(f"no {TASK_FILENAME} in {directory}") from exc
    except (OSError, ValueError) as exc:
        raise BenchmarkError(f"{path} cannot be read as JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise BenchmarkError(f"{path} holds a {type(payload).__name__}, not a JSON object")
    if not payload.get("instructions"):
        # Upstream's loader falls back to a file beside task.json.
        beside = directory / "instructions.md"
        if beside.is_file():
            payload["instructions"] = beside.read_text("utf-8")
    payload["task_id"] = task_id or f"{directory.parent.name}/{directory.name}"
    payload["task_dir"] = directory
    try:
        task = LabTask.model_validate(payload)
    except ValueError as exc:
        raise BenchmarkError(f"{path} does not match the LAB task shape: {exc}") from exc
    orphans = _orphans(task)
    if orphans and strict:
        raise BenchmarkError(
            f"{task.task_id}: {len(orphans)} criteria are graded against deliverables the task "
            f"does not declare ({orphans}); such a criterion can never pass"
        )
    return task
