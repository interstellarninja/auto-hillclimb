from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from auto_hillclimb.adapters.benchmarks.lab.judge import (
    PROMPTS,
    RUBRIC_CRITERION_PROMPT,
    VERDICT_SCHEMA,
    CostCeiling,
    JudgeConfig,
    JudgeReply,
    JudgeResult,
    parse_verdict,
    split_prompt,
)
from auto_hillclimb.core.errors import BenchmarkError
from auto_hillclimb.core.types import UsageRow
from tests.lab_support import CONFIG, JUDGE_MODEL, CannedModel, make_judge, prose, reply

TITLE = "Leverage ratio is 3.25x"
VARIABLES = {
    "task_description": "Check a Covenant Memo",
    "agent_output": "## Agent Output: memo.docx\nLeverage is {3.25x}.",
    "criterion_title": TITLE,
    "match_criteria": "PASS if the memo states leverage of 3.25x. FAIL otherwise.",
}


def row(input_tokens: int = 1000, output_tokens: int = 100) -> UsageRow:
    return UsageRow(
        model=JUDGE_MODEL, role="judge", input_tokens=input_tokens, output_tokens=output_tokens
    )


class TestParseVerdict:
    def test_given_a_structured_reply_when_parsed_then_the_verdict_and_reasoning_are_read(
        self,
    ) -> None:
        assert parse_verdict(reply("pass", "it says 3.25x")) == ("pass", "it says 3.25x")

    def test_given_a_fenced_block_in_prose_when_parsed_then_the_verdict_is_found(self) -> None:
        text = 'Here you go:\n```json\n{"reasoning": "missing", "verdict": "FAIL"}\n```'
        assert parse_verdict(JudgeReply(text=text)) == ("fail", "missing")

    def test_given_a_bare_object_in_prose_when_parsed_then_the_verdict_is_found(self) -> None:
        text = 'I think {"verdict": "pass", "reasoning": {"note": 1}} is right.'
        assert parse_verdict(JudgeReply(text=text)) == ("pass", "{'note': 1}")

    @pytest.mark.parametrize(
        "text",
        [
            "The memo passes.",
            '{"verdict": "partial", "reasoning": "half"}',
            '{"verdict": true}',
            '{"reasoning": "no verdict key"}',
            "{broken",
            "",
        ],
    )
    def test_given_a_reply_with_no_pass_or_fail_when_parsed_then_there_is_no_verdict(
        self, text: str
    ) -> None:
        assert parse_verdict(JudgeReply(text=text)) is None


class TestSplitPrompt:
    def test_given_upstreams_prompt_when_split_then_the_two_parts_join_to_the_whole(self) -> None:
        head, tail = split_prompt()
        assert head + tail == RUBRIC_CRITERION_PROMPT
        assert head.endswith("## Agent's Output\n{agent_output}\n\n")
        assert tail.startswith("## Criterion\n**{criterion_title}**")

    def test_given_a_prompt_with_no_criterion_heading_when_split_then_it_is_refused(self) -> None:
        with pytest.raises(BenchmarkError, match="no '## Criterion' line"):
            split_prompt("Judge this: {agent_output}")


class TestLabJudgeGrade:
    async def test_given_a_clear_reply_when_graded_then_the_call_and_its_cost_are_recorded(
        self,
    ) -> None:
        model = CannedModel({TITLE: [reply("pass", "it says 3.25x", tokens=(8000, 200))]})
        result = await make_judge(model).grade(VARIABLES)
        assert result == JudgeResult(
            verdict="pass",
            reasoning="it says 3.25x",
            judge_model=JUDGE_MODEL,
            usage=(row(8000, 200),),
            cost_usd=0.0084,
            latency_ms=0.0,
            attempts=1,
        )
        (request,) = model.requests
        assert request.prompt == RUBRIC_CRITERION_PROMPT.format(**VARIABLES)
        assert request.shared.endswith("Leverage is {3.25x}.\n\n")
        assert (request.model, request.schema, request.max_tokens, request.effort) == (
            JUDGE_MODEL,
            VERDICT_SCHEMA,
            1000,
            "low",
        )

    async def test_given_an_unparseable_reply_twice_when_graded_then_it_is_ungraded_and_paid_for(
        self,
    ) -> None:
        model = CannedModel({TITLE: [prose("Looks fine to me."), prose("Still fine.")]})
        result = await make_judge(model).grade(VARIABLES)
        assert result == JudgeResult(
            verdict="ungraded",
            reasoning="",
            judge_model=JUDGE_MODEL,
            usage=(row(), row()),
            cost_usd=0.0024,
            latency_ms=0.0,
            attempts=2,
            ungraded_reason="the judge reply held no verdict that could be parsed",
        )
        assert result.passed is False
        assert [r.schema for r in model.requests] == [VERDICT_SCHEMA, None]

    async def test_given_an_unparseable_reply_then_a_clear_one_when_graded_then_both_are_paid_for(
        self,
    ) -> None:
        text = '```json\n{"reasoning": "no", "verdict": "fail"}\n```'
        model = CannedModel({TITLE: [prose("Hmm."), prose(text)]})
        result = await make_judge(model).grade(VARIABLES)
        assert (result.verdict, result.reasoning, result.attempts) == ("fail", "no", 2)
        assert (result.usage, result.cost_usd) == ((row(), row()), 0.0024)

    async def test_given_a_call_that_raises_and_one_that_reports_an_error_when_graded_then_ungraded(
        self,
    ) -> None:
        refused = JudgeReply(usage=row(900, 0), error="the reply ended with refusal")
        model = CannedModel({TITLE: [RuntimeError("overloaded"), refused]})
        result = await make_judge(model).grade(VARIABLES)
        assert (result.verdict, result.attempts, result.usage) == ("ungraded", 1, (row(900, 0),))
        assert result.cost_usd == 0.0009
        assert result.ungraded_reason == "the judge call failed: the reply ended with refusal"

    async def test_given_a_missing_prompt_variable_when_graded_then_it_is_an_error(self) -> None:
        with pytest.raises(BenchmarkError, match="needs a variable not supplied"):
            await make_judge().grade({"task_description": "T", "agent_output": "x"})


class TestCostCeiling:
    async def test_given_a_ceiling_below_one_calls_worst_case_when_graded_then_no_call_is_made(
        self,
    ) -> None:
        model = CannedModel()
        judge = make_judge(model)
        worst = judge.worst_case_usd(len(RUBRIC_CRITERION_PROMPT.format(**VARIABLES)))
        ceiling = CostCeiling(worst - 0.0001)
        result = await judge.grade(VARIABLES, ceiling)
        assert (result.verdict, result.attempts, result.cost_usd) == ("ungraded", 0, 0.0)
        assert result.ungraded_reason == "the cost ceiling was reached before this call"
        assert (model.requests, ceiling.spent_usd) == ([], 0.0)

    async def test_given_a_ceiling_for_one_call_when_two_are_graded_then_the_second_is_not_made(
        self,
    ) -> None:
        model = CannedModel(default=reply("pass", tokens=(1500, 800)))
        judge = make_judge(model)
        ceiling = CostCeiling(0.005)
        first = await judge.grade(VARIABLES, ceiling)
        second = await judge.grade(VARIABLES, ceiling)
        assert (first.verdict, first.cost_usd) == ("pass", 0.0031)
        assert (second.verdict, second.attempts) == ("ungraded", 0)
        assert (len(model.requests), ceiling.spent_usd) == (1, 0.0031)

    def test_given_a_held_amount_when_given_back_then_the_true_cost_replaces_it(self) -> None:
        ceiling = CostCeiling(1.0)
        assert ceiling.take(0.6) is True
        assert ceiling.take(0.6) is False
        ceiling.give(0.6, 0.1)
        assert ceiling.take(0.6) is True
        assert ceiling.spent_usd == 0.1

    def test_given_no_ceiling_when_taken_then_every_call_fits(self) -> None:
        assert CostCeiling(None).take(1e9) is True


class TestJudgeIdentity:
    def test_given_the_same_config_when_hashed_twice_then_the_hash_is_stable(self) -> None:
        assert CONFIG.identity() == JudgeConfig(judge_model=JUDGE_MODEL, max_tokens=1000).identity()
        assert len(CONFIG.identity()) == 64

    @pytest.mark.parametrize(
        "changed",
        [
            replace(CONFIG, judge_model="another-judge"),
            replace(CONFIG, prompt=RUBRIC_CRITERION_PROMPT.replace("legal AI agent", "agent")),
            replace(CONFIG, effort="high"),
            replace(CONFIG, max_tokens=2000),
            replace(CONFIG, max_attempts=3),
        ],
        ids=["model", "prompt", "effort", "max_tokens", "max_attempts"],
    )
    def test_given_a_changed_judge_when_hashed_then_the_hash_changes(
        self, changed: JudgeConfig
    ) -> None:
        assert changed.identity() != CONFIG.identity()

    def test_given_the_prompt_read_from_its_markdown_file_when_hashed_then_both_hashes_are_pinned(
        self,
    ) -> None:
        """The prompt moved from a Python string to ``prompts/rubric_criterion.md``: the text
        and every judge id (so every scorer hash and stored replay) are the ones from before."""
        assert hashlib.sha256(RUBRIC_CRITERION_PROMPT.encode("utf-8")).hexdigest() == (
            "755e627f9d2253cc72779d0c5094bf1478d1c9907bd9f8ffd671845aab9e7aaf"
        )
        assert JudgeConfig(judge_model="claude-sonnet-5-5").identity() == (
            "93815c8ab6be655b0ca70f5d24907726be778776f9516a97b5c5d51152d72c48"
        )
        assert PROMPTS.text("rubric_criterion.md") == RUBRIC_CRITERION_PROMPT
        assert not RUBRIC_CRITERION_PROMPT.endswith("\n")

    def test_given_the_schema_when_read_then_reasoning_comes_before_the_verdict(self) -> None:
        assert list(VERDICT_SCHEMA["properties"]) == ["reasoning", "verdict"]
        assert json.dumps(VERDICT_SCHEMA["properties"]["verdict"]) == (
            '{"type": "string", "enum": ["pass", "fail"]}'
        )
