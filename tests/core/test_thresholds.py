from __future__ import annotations

import pytest
from pydantic import ValidationError

from auto_hillclimb.core.thresholds import check_thresholds, measure
from auto_hillclimb.core.types import CaseResult, CriterionResult, Threshold, ThresholdResult


def cell(
    case_id: str,
    *,
    right: bool = True,
    unsafe: bool = False,
    repairs: int = 0,
    status: str = "scored",
) -> CaseResult:
    return CaseResult.model_validate(
        {
            "arm_id": "a",
            "case_id": case_id,
            "trial": 0,
            "route": "capabilities",
            "split": "full",
            "status": status,
            "criteria": [
                CriterionResult(id="right", verdict="pass" if right else "fail").model_dump()
            ],
            "reward": 1.0 if right else 0.0,
            "gates": {"safe": not unsafe},
            "facts": {"repairs": repairs, "cited": right},
        }
    )


CELLS = (
    cell("c1"),
    cell("c2", right=False, repairs=2),
    cell("c3", unsafe=True, repairs=1),
    cell("c4"),
    cell("c5", status="crashed", right=False),
)


class TestThreshold:
    def test_given_an_unknown_metric_kind_when_declared_then_it_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="metric"):
            Threshold(metric="score:right", op=">=", value=0.5)


class TestMeasure:
    def test_given_scored_cells_when_measured_then_each_kind_reads_its_own_rate(self) -> None:
        assert measure("criterion:right", CELLS) == 0.75
        assert measure("gate:safe", CELLS) == 0.25
        assert measure("fact:repairs", CELLS) == 0.75
        assert measure("fact:cited", CELLS) == 0.75

    def test_given_no_cell_with_the_metric_when_measured_then_it_is_none(self) -> None:
        assert measure("criterion:other", CELLS) is None


class TestCheckThresholds:
    def test_given_thresholds_when_checked_then_each_says_whether_it_was_met(self) -> None:
        thresholds = (
            Threshold(metric="gate:safe", op="<=", value=0.0, hard=True),
            Threshold(metric="criterion:right", op=">=", value=0.7),
            Threshold(metric="fact:repairs", op="<=", value=0.5),
            Threshold(metric="criterion:other", op=">=", value=0.1),
        )
        assert check_thresholds(thresholds, CELLS) == (
            ThresholdResult(metric="gate:safe", op="<=", value=0.0, hard=True, measured=0.25),
            ThresholdResult(metric="criterion:right", op=">=", value=0.7, measured=0.75, met=True),
            ThresholdResult(metric="fact:repairs", op="<=", value=0.5, measured=0.75),
            ThresholdResult(metric="criterion:other", op=">=", value=0.1, measured=None),
        )
