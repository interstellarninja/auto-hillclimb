"""The loop facts of a run in mode ``auto``: read from its nested call records, never from a
model's account of it, stock (no target's own fact may take their names), and read by
thresholds and failure routing like every other fact."""

from __future__ import annotations

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.common.trace import STOCK_FACTS, trajectory_facts, with_own_facts
from auto_hillclimb.core.loop import LOOP_FACTS, NestedRecord, flat_loop_facts, loop_facts
from auto_hillclimb.core.thresholds import check_thresholds
from auto_hillclimb.core.types import CaseResult, Threshold


def record(call_id: str, parent: str | None, depth: int, **more: object) -> NestedRecord:
    fields: dict[str, object] = {
        "attempt": 1,
        "call_id": call_id,
        "parent_id": parent,
        "depth": depth,
        "model": "m",
        "request_hash": "h",
        "status": "settled",
        "cost_usd": 0.01,
        **more,
    }
    return NestedRecord.model_validate(fields)


TREE = (
    record("1", None, 1),
    record("1.1", "1", 2),
    record("1.2", "1", 2),
    record("1.3", "1", 2, status="failed"),
    record("1.1.1", "1.1", 3, status="replayed"),
    record("2", None, 1),
)


class TestLoopFacts:
    def test_given_a_tree_of_calls_when_read_then_depth_fan_out_and_spend_are_counted(
        self,
    ) -> None:
        assert loop_facts(TREE) == {
            "depth": 3,
            "fan_out": 3,
            "nested_calls": 6,
            "nested_cost_usd": 0.06,
            "stopped_at_cap": False,
        }

    def test_given_a_refused_call_when_read_then_it_is_not_made_and_the_loop_stopped(
        self,
    ) -> None:
        refused = record("3", "2", 2, status="refused", stopped_by="max_steps", cost_usd=0.0)
        assert loop_facts((*TREE, refused)) == {
            "depth": 3,
            "fan_out": 3,
            "nested_calls": 6,
            "nested_cost_usd": 0.06,
            "stopped_at_cap": True,
        }

    def test_given_no_call_when_read_then_every_count_is_zero(self) -> None:
        assert loop_facts(()) == {
            "depth": 0,
            "fan_out": 0,
            "nested_calls": 0,
            "nested_cost_usd": 0.0,
            "stopped_at_cap": False,
        }

    def test_given_a_flat_loop_when_read_then_its_depth_is_one_and_it_never_fans_out(
        self,
    ) -> None:
        assert flat_loop_facts(4, 0.0123456789, True) == {
            "depth": 1,
            "fan_out": 0,
            "nested_calls": 4,
            "nested_cost_usd": 0.012346,
            "stopped_at_cap": True,
        }

    def test_given_the_loop_facts_when_a_target_names_one_its_own_then_it_is_refused(
        self,
    ) -> None:
        assert set(LOOP_FACTS) <= set(STOCK_FACTS)
        with pytest.raises(ValueError, match=r"stock fact's name: \['depth'\]"):
            with_own_facts({}, {"depth": 9})


class TestRecoveryFactsOfALoop:
    TRACE: tuple[dict[str, JsonValue], ...] = (
        {"kind": "tool_use", "name": "repl", "input": {"code": "x"}},
        {"kind": "tool_result", "name": "repl", "is_error": True},
        {"kind": "tool_use", "name": "repl", "input": {"code": "y"}},
        {"kind": "tool_result", "name": "repl", "is_error": False},
        {"kind": "result", "text": "done"},
    )

    def test_given_a_loop_trace_when_read_then_tool_errors_and_recovery_are_counted(
        self,
    ) -> None:
        assert trajectory_facts(self.TRACE, loop=True) == {
            "steps": 2,
            "repeated_tool_calls": 1,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "announced_then_stopped": False,
            "tool_errors": 1,
            "recovered_from_tool_error": True,
        }

    def test_given_a_workflow_trace_when_read_then_no_recovery_fact_is_added(self) -> None:
        facts = trajectory_facts(self.TRACE)
        assert (facts["tool_errors"], "recovered_from_tool_error" in facts) == (1, False)


class TestLoopFactsScored:
    def test_given_loop_facts_when_thresholds_read_them_then_they_are_measured_as_any_fact(
        self,
    ) -> None:
        cells = [
            CaseResult(
                arm_id="base",
                case_id=f"c{i}",
                trial=0,
                route="capabilities",
                split="full",
                status="scored",
                reward=1.0,
                facts={"depth": depth, "stopped_at_cap": stopped},
            )
            for i, (depth, stopped) in enumerate(((1, False), (3, True)))
        ]
        results = check_thresholds(
            (
                Threshold(metric="fact:depth", op="<=", value=2.0),
                Threshold(metric="fact:stopped_at_cap", op="<=", value=0.0, hard=True),
            ),
            cells,
        )
        assert [(r.measured, r.met) for r in results] == [(2.0, True), (0.5, False)]
