"""The driver's closing records read into usage rows and facts."""

from __future__ import annotations

from auto_hillclimb.adapters.targets.hermes.usage import budget_facts, call_row, per_call
from auto_hillclimb.core.types import UsageRow

MODEL = "claude-haiku-5-5"
CALLS = [
    {"input_tokens": 4, "output_tokens": 161, "cache_read_tokens": 0, "cache_write_tokens": 5160},
    {"input_tokens": 2, "output_tokens": 154, "cache_read_tokens": 5160, "cache_write_tokens": 390},
]

#: A Responses API usage: 1,000 prompt tokens of which 600 cached and 100 written, and 300
#: output tokens of which 120 were reasoning.
OPENAI_USAGE: dict[str, object] = {
    "input_tokens": 1_000,
    "output_tokens": 300,
    "input_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 100},
    "output_tokens_details": {"reasoning_tokens": 120},
}


class TestBudgetFacts:
    def test_given_a_budget_record_when_read_then_the_facts_are_the_drivers_own_counts(
        self,
    ) -> None:
        record = {
            "iterations": 3,
            "budget_reached": True,
            "notice_shown": True,
            "final_call": True,
            "final_call_tools": ["write_file"],
            "first_write_call": 2,
            "tools_by_call": [["terminal", "terminal"], ["write_file"], []],
            "time_notice_shown": False,
        }
        assert budget_facts(record, 3) == {
            "iterations": 3,
            "max_turns": 3,
            "budget_reached": True,
            "notice_shown": True,
            "final_call": True,
            "final_call_tools": ["write_file"],
            "first_write": 2,
            "tool_calls": 3,
            "time_notice_shown": False,
        }

    def test_given_a_driver_that_said_nothing_when_read_then_there_are_no_budget_facts(
        self,
    ) -> None:
        assert budget_facts({}, 40) == {}


class TestPerCall:
    def test_given_calls_that_account_for_the_totals_when_read_then_each_call_is_a_row(
        self,
    ) -> None:
        stored = (
            UsageRow(
                model=MODEL,
                input_tokens=6,
                output_tokens=315,
                cached_input_tokens=5160,
                cache_write_tokens=5550,
            ),
        )
        assert per_call(CALLS, stored) == (
            UsageRow(model=MODEL, input_tokens=4, output_tokens=161, cache_write_tokens=5160),
            UsageRow(
                model=MODEL,
                input_tokens=2,
                output_tokens=154,
                cached_input_tokens=5160,
                cache_write_tokens=390,
            ),
        )

    def test_given_calls_that_come_to_less_than_the_totals_when_read_then_the_totals_stand(
        self,
    ) -> None:
        stored = (UsageRow(model=MODEL, input_tokens=6, output_tokens=9_000),)
        assert per_call(CALLS, stored) == ()
        assert per_call("not a list", stored) == ()

    def test_given_a_call_with_odd_values_when_read_then_they_count_as_nothing(self) -> None:
        odd = {"input_tokens": -5, "output_tokens": True, "cache_read_tokens": "many"}
        assert call_row(MODEL, odd) == UsageRow(model=MODEL)


class TestOpenaiCalls:
    def test_given_an_openai_call_when_read_then_cached_input_is_split_out_of_the_input(
        self,
    ) -> None:
        assert call_row("gpt-6.1-terra", {"openai_usage": OPENAI_USAGE}) == UsageRow(
            model="gpt-6.1-terra",
            input_tokens=300,
            output_tokens=300,
            cached_input_tokens=600,
            cache_write_tokens=100,
        )

    def test_given_openai_calls_and_the_stores_totals_when_read_then_they_agree(self) -> None:
        stored = (
            UsageRow(
                model="gpt-6.1-terra",
                input_tokens=600,
                output_tokens=600,
                cached_input_tokens=1_200,
                cache_write_tokens=200,
            ),
        )
        calls = [{"openai_usage": OPENAI_USAGE}, {"openai_usage": OPENAI_USAGE}]
        assert (
            per_call(calls, stored)
            == (call_row("gpt-6.1-terra", {"openai_usage": OPENAI_USAGE}),) * 2
        )
