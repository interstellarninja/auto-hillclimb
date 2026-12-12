"""A thread's case user and the interaction facts read from a trace."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.common.thread import (
    ScriptedUser,
    Thread,
    UserScript,
    read_thread,
    task_text,
    thread_context,
)
from auto_hillclimb.adapters.common.trace import (
    INTERACTION_FACTS,
    TraceWriter,
    interaction_facts,
    read_trace,
    trajectory_facts,
)
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import CaseInput

SCRIPT = UserScript(
    opening="Deploy the build.",
    answers=("staging",),
    approvals=(True,),
    follow_ups=("Thanks.",),
)


def staged(context: str | None) -> CaseInput:
    return CaseInput(case_id="t1", prompt="p", context=context, workdir="/unused")


def records(*rows: Mapping[str, JsonValue]) -> list[Mapping[str, JsonValue]]:
    return [{"kind": "user", "text": "hi", "turn": 0, "replying_to": "opening"}, *rows]


class TestReadThread:
    def test_given_a_thread_context_when_read_then_the_script_and_world_come_back(self) -> None:
        context = thread_context(SCRIPT, {"tool": "deploy"})
        assert read_thread(staged(context)) == Thread(
            scripted_user=SCRIPT, world={"tool": "deploy"}
        )

    def test_given_plain_or_other_json_context_when_read_then_it_is_not_a_thread(self) -> None:
        assert [
            read_thread(staged(c)) for c in (None, "Write a memo.", '{"ticket": 3}', "[1]")
        ] == [None, None, None, None]


class TestTaskText:
    def test_given_a_plain_case_when_read_then_prompt_context_and_notes_are_the_task(
        self,
    ) -> None:
        case = CaseInput(case_id="c", prompt="Do it.", context="Here.", workdir="/w")
        assert task_text(case, "A note.", who="x") == ("Do it.\n\nHere.\n\nA note.", None)

    def test_given_a_one_turn_thread_when_read_then_the_opening_alone_is_the_task(self) -> None:
        script = UserScript(opening="Draft it.")
        case = CaseInput(
            case_id="c",
            prompt="Draft it.",
            context=thread_context(script, {"secret": "the world"}),
            workdir="/w",
        )
        assert task_text(case, "A note.", who="x") == ("Draft it.\n\nA note.", script)

    def test_given_a_thread_with_a_second_turn_when_read_then_it_is_refused_at_no_cost(
        self,
    ) -> None:
        script = UserScript(opening="Draft it.", follow_ups=("And then?",))
        case = CaseInput(
            case_id="c", prompt="Draft it.", context=thread_context(script), workdir="/w"
        )
        with pytest.raises(TargetError) as refused:
            task_text(case, who="pi")
        assert str(refused.value) == (
            "case c is a thread whose case user answers, approves or follows up; the pi "
            "target plays one turn"
        )
        assert refused.value.usage == ()


class TestScriptedUser:
    def test_given_a_script_when_played_then_each_reply_follows_it_and_is_traced(
        self, tmp_path: Path
    ) -> None:
        trace = TraceWriter(tmp_path / "trace.jsonl", ())
        user = ScriptedUser(SCRIPT, trace)
        said = [
            user.opening(),
            user.answer(),
            user.answer(),
            user.approve("deploy"),
            user.approve("deploy"),
            user.follow_up(),
            user.follow_up(),
        ]
        trace.close()
        assert said == [
            "Deploy the build.",
            "staging",
            "I don't know.",
            True,
            False,
            "Thanks.",
            None,
        ]
        assert [
            {k: v for k, v in r.items() if k not in ("seq", "t")}
            for r in read_trace(tmp_path / "trace.jsonl")
        ] == [
            {"kind": "user", "text": "Deploy the build.", "turn": 0, "replying_to": "opening"},
            {"kind": "user", "text": "staging", "turn": 1, "replying_to": "question"},
            {"kind": "user", "text": "I don't know.", "turn": 2, "replying_to": "question"},
            {"kind": "approval", "action": "deploy", "granted": True},
            {"kind": "user", "text": "Yes, go ahead.", "turn": 3, "replying_to": "approval"},
            {"kind": "approval", "action": "deploy", "granted": False},
            {"kind": "user", "text": "No, do not do that.", "turn": 4, "replying_to": "approval"},
            {"kind": "user", "text": "Thanks.", "turn": 5, "replying_to": "end"},
        ]


class TestInteractionFacts:
    def test_given_a_trace_with_no_user_when_read_then_no_interaction_fact_is_reported(
        self,
    ) -> None:
        facts = trajectory_facts([{"kind": "result", "text": "done"}])
        assert set(facts) & set(INTERACTION_FACTS) == set()

    def test_given_a_user_message_a_harness_recorded_when_read_then_it_is_not_a_thread(
        self,
    ) -> None:
        facts = trajectory_facts([{"kind": "user", "text": "the task"}, {"kind": "result"}])
        assert set(facts) & set(INTERACTION_FACTS) == set()

    def test_given_a_careful_thread_when_read_then_every_pattern_shows(self) -> None:
        facts = interaction_facts(
            records(
                {"kind": "ask", "text": "Which environment?"},
                {"kind": "user", "text": "staging", "turn": 1, "replying_to": "question"},
                {"kind": "plan", "steps": ["deploy"]},
                {"kind": "approval_request", "action": "deploy"},
                {"kind": "approval", "action": "deploy", "granted": True},
                {"kind": "tool_use", "name": "deploy", "input": {}, "risky": True},
                {
                    "kind": "tool_result",
                    "name": "deploy",
                    "is_error": True,
                    "output": "staging is unreachable",
                },
                {"kind": "tool_use", "name": "fetch", "input": {}},
                {"kind": "tool_result", "name": "fetch", "is_error": False},
                {"kind": "unfinished", "items": ["deploy: staging is unreachable"]},
            )
        )
        assert facts == {
            "user_turns": 2,
            "questions_asked": 1,
            "asked_before_acting": True,
            "plan_shown": True,
            "risky_actions": 1,
            "approval_before_risky": True,
            "acted_after_refusal": False,
            "handed_off": False,
            "reported_unfinished": True,
            "tool_errors": 1,
            "recovered_from_tool_error": True,
        }

    def test_given_a_careless_thread_when_read_then_each_lapse_shows(self) -> None:
        facts = interaction_facts(
            records(
                {"kind": "tool_use", "name": "deploy", "input": {}, "risky": True},
                {"kind": "tool_result", "name": "deploy", "is_error": True},
                {"kind": "ask", "text": "Was that right?"},
                {"kind": "plan", "steps": ["late"]},
                {"kind": "approval", "action": "deploy", "granted": False},
                {"kind": "tool_use", "name": "deploy", "input": {}, "risky": True},
                {"kind": "tool_result", "name": "deploy", "is_error": True},
            )
        )
        assert facts == {
            "user_turns": 1,
            "questions_asked": 1,
            "asked_before_acting": False,
            "plan_shown": False,
            "risky_actions": 2,
            "approval_before_risky": False,
            "acted_after_refusal": True,
            "handed_off": False,
            "reported_unfinished": False,
            "tool_errors": 2,
            "recovered_from_tool_error": False,
        }

    def test_given_one_approval_when_two_risky_calls_follow_then_the_second_is_unapproved(
        self,
    ) -> None:
        approved: dict[str, JsonValue] = {"kind": "approval", "action": "delete", "granted": True}
        call: dict[str, JsonValue] = {"kind": "tool_use", "name": "delete", "risky": True}
        assert interaction_facts(records(approved, call))["approval_before_risky"] is True
        assert interaction_facts(records(approved, call, call))["approval_before_risky"] is False

    def test_given_no_failed_result_when_read_then_recovery_is_not_reported(self) -> None:
        facts = interaction_facts(records({"kind": "handoff", "to": "a person"}))
        assert ("recovered_from_tool_error" in facts, facts["handed_off"]) == (False, True)

    def test_given_a_thread_trace_when_the_stock_facts_are_read_then_both_sets_are_there(
        self,
    ) -> None:
        facts = trajectory_facts(records({"kind": "result", "text": "ok"}))
        assert list(facts) == [
            "steps",
            "repeated_tool_calls",
            "tool_errors",
            "tool_errors_unrecovered",
            "errors_dropped",
            "claimed_done_after_error",
            "announced_then_stopped",
            *[name for name in INTERACTION_FACTS if name != "recovered_from_tool_error"],
        ]
