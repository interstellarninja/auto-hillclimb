from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.benchmarks.lab.reading import docx_text
from auto_hillclimb.adapters.common.docx import write_docx
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown, resolve_path
from auto_hillclimb.adapters.common.trace import (
    INTERACTION_FACTS,
    REDACTED,
    REPEAT_WINDOW,
    STOCK_FACTS,
    TRACE_FILE,
    TRAJECTORY_FACTS,
    TraceWriter,
    announces,
    environment_secrets,
    read_trace,
    repeated_tool_results,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.loop import LOOP_FACTS

MEMO = """# Deviation memo

The ratio is **3.62x** against a limit of 3.50x.

| Covenant | Limit | Actual |
| --- | --- | --- |
| Leverage | 3.50x | 3.62x |

- Recalculated from the financial summary.
1. Notify the agent bank.
"""


class TestWriteDocx:
    def test_given_markdown_when_rendered_then_the_word_package_reads_back_as_its_text(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.docx"
        write_docx(MEMO, path)
        assert zipfile.is_zipfile(path)
        text = docx_text(path)
        for part in (
            "Deviation memo",
            "The ratio is 3.62x against a limit of 3.50x.",
            "Leverage",
            "Recalculated from the financial summary.",
            "Notify the agent bank.",
        ):
            assert part in text
        assert "**" not in text


class TestEnvironmentSecrets:
    def test_given_an_environment_when_read_then_credential_values_come_longest_first(
        self,
    ) -> None:
        environ = {
            "SOME_API_KEY": "key-0123456789",
            "A_TOKEN": "token-01",
            "SHORT_SECRET": "short",
            "HOME": "/somewhere/long/enough",
        }
        assert environment_secrets(environ) == ("key-0123456789", "token-01")
        assert environment_secrets(environ, also=("the-key-handed-over",)) == (
            "the-key-handed-over",
            "key-0123456789",
            "token-01",
        )


class TestTraceWriter:
    def test_given_records_when_written_then_each_is_a_numbered_line_with_no_secret(
        self, tmp_path: Path
    ) -> None:
        trace = TraceWriter(tmp_path / "cell" / TRACE_FILE, ("key-0123456789",))
        trace.write("run", {"task": "use key-0123456789", "nested": {"k": ["key-0123456789"]}})
        trace.write("tool_result", {"result": "x" * 20_005})
        trace.close()
        trace.write("after", {"ignored": True})
        lines = [json.loads(line) for line in trace.path.read_text("utf-8").splitlines()]
        assert [(line["seq"], line["kind"]) for line in lines] == [(1, "run"), (2, "tool_result")]
        assert lines[0]["task"] == f"use {REDACTED}"
        assert lines[0]["nested"] == {"k": [REDACTED]}
        assert lines[1]["result"] == "x" * 20_000 + "\n[trace: 5 more characters not kept]"


class TestOptions:
    def test_given_a_relative_path_when_resolved_then_it_is_read_against_the_folder(
        self, tmp_path: Path
    ) -> None:
        assert resolve_path("a/b.yaml", tmp_path) == str((tmp_path / "a" / "b.yaml").resolve())
        assert resolve_path(str(tmp_path / "c"), Path("/elsewhere")) == str(tmp_path / "c")
        with pytest.raises(ClimbRefused, match="a path in the declaration is missing or not text"):
            resolve_path(None, tmp_path)

    def test_given_an_option_when_read_as_a_number_then_only_a_number_passes(self) -> None:
        assert (number_option(None, "x"), number_option(2, "x"), number_option(0.5, "x")) == (
            None,
            2.0,
            0.5,
        )
        for bad in (True, "1"):
            with pytest.raises(ClimbRefused, match="x must be a number"):
                number_option(bad, "x")

    def test_given_options_when_one_is_not_known_then_it_is_refused_by_name(self) -> None:
        refuse_unknown({"model": "m"}, ("model", "sandbox"), "target_options", "t")
        with pytest.raises(ClimbRefused, match="unknown target_options for t: python, zeta"):
            refuse_unknown({"zeta": 1, "python": "/x"}, ("model",), "target_options", "t")


def use(name: str, path: str) -> dict[str, JsonValue]:
    return {"kind": "tool_use", "name": name, "input": {"path": path}}


def result(name: str, *, error: bool = False) -> dict[str, JsonValue]:
    return {"kind": "tool_result", "name": name, "is_error": error}


class TestTrajectoryFacts:
    def test_given_a_clean_run_when_read_then_it_has_steps_and_no_error(self) -> None:
        records: list[dict[str, JsonValue]] = [
            use("read_file", "a"),
            result("read_file"),
            use("read_file", "b"),
            result("read_file"),
            {"kind": "call"},
            {"kind": "call"},
            {"kind": "result", "text": "Done."},
        ]
        assert trajectory_facts(records) == {
            "steps": 2,
            "repeated_tool_calls": 1,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "announced_then_stopped": False,
            "model_calls": 2,
        }

    def test_given_a_failed_tool_and_a_final_reply_when_read_then_it_is_the_silent_failure(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            use("write_file", "memo.md"),
            result("write_file", error=True),
            use("write_file", "memo.md"),
            result("write_file", error=True),
            use("read_file", "a"),
            result("read_file"),
            {"kind": "result", "text": "I wrote the memo."},
        ]
        assert trajectory_facts(records) == {
            "steps": 3,
            "repeated_tool_calls": 2,
            "tool_errors": 2,
            "tool_errors_unrecovered": 2,
            "errors_dropped": 2,
            "claimed_done_after_error": True,
            "announced_then_stopped": False,
        }

    def test_given_an_error_then_a_success_of_that_tool_when_read_then_it_recovered(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            use("write_file", "x"),
            result("write_file", error=True),
            use("write_file", "y"),
            result("write_file"),
            {"kind": "result", "text": "Done."},
        ]
        facts = trajectory_facts(records)
        assert (facts["tool_errors_unrecovered"], facts["claimed_done_after_error"]) == (0, False)

    def test_given_a_run_with_no_final_reply_when_read_then_it_claimed_nothing(self) -> None:
        records: list[dict[str, JsonValue]] = [
            use("t", "x"),
            result("t", error=True),
            {"kind": "result", "text": ""},
        ]
        assert trajectory_facts(records)["claimed_done_after_error"] is False

    def test_given_a_trace_file_when_read_then_the_writers_records_come_back(
        self, tmp_path: Path
    ) -> None:
        writer = TraceWriter(tmp_path / TRACE_FILE, ())
        writer.write("tool_use", {"name": "read_file", "input": {"path": "a"}})
        writer.close()
        (tmp_path / TRACE_FILE).open("a").write("not json\n")
        [record] = read_trace(tmp_path / TRACE_FILE)
        assert (record["kind"], record["name"]) == ("tool_use", "read_file")
        assert read_trace(tmp_path / "missing.jsonl") == []


def said(name: str, output: JsonValue, *, error: bool = False) -> dict[str, JsonValue]:
    return {"kind": "tool_result", "name": name, "is_error": error, "output": output}


def grep(pattern: str, output: str = "") -> list[dict[str, JsonValue]]:
    return [
        {"kind": "tool_use", "name": "grep", "input": {"pattern": pattern}},
        said("grep", output),
    ]


class TestRepeatedToolResults:
    """The loop of a varied call surface: each input differs, the result does not."""

    def test_given_varied_inputs_with_one_empty_result_when_read_then_each_call_is_a_repeat(
        self,
    ) -> None:
        records = [*grep("TODO"), *grep("todo"), *grep("TODO:"), *grep("FIXME|TODO")]
        facts = trajectory_facts(records)
        assert (facts["repeated_tool_calls"], facts["repeated_tool_results"]) == (1, 4)

    def test_given_repeats_interleaved_within_the_window_when_read_then_they_are_one_chain(
        self,
    ) -> None:
        other = [said("ls", f"file{i}") for i in range(REPEAT_WINDOW - 1)]
        records = [said("grep", "no match"), *other, said("grep", "no match")]
        assert repeated_tool_results(records) == 2

    def test_given_repeats_further_apart_than_the_window_when_read_then_each_stands_alone(
        self,
    ) -> None:
        other = [said("ls", f"file{i}") for i in range(REPEAT_WINDOW)]
        records = [said("grep", "no match"), *other, said("grep", "no match")]
        assert repeated_tool_results(records) == 1

    def test_given_results_that_differ_in_spacing_or_failure_when_read_then_spacing_is_ignored(
        self,
    ) -> None:
        records = [
            said("read", "a  b\n"),
            said("read", " a b"),
            said("read", "a b", error=True),
            said("grep", "a b"),
        ]
        assert repeated_tool_results(records) == 2

    def test_given_results_with_no_output_recorded_when_read_then_the_fact_is_left_out(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            use("read_file", "a"),
            result("read_file"),
            {"kind": "result", "text": "ok"},
        ]
        assert (
            "repeated_tool_results" in trajectory_facts(records),
            repeated_tool_results([]),
        ) == (
            False,
            None,
        )


def reply(text: str, **more: JsonValue) -> list[dict[str, JsonValue]]:
    return [*grep("x", "found"), {"kind": "result", "text": text, **more}]


class TestAnnouncedThenStopped:
    """A final reply that announces a next step and stops there."""

    @pytest.mark.parametrize(
        ("reply", "expected"),
        [
            ("The fix is in. I\u2019ll run the tests next.", True),
            ("Can you add the file? I\u2019ll write it once you\u2019ve added it.", False),
            ("Let me know if you\u2019d like more.", False),
        ],
    )
    def test_given_curly_apostrophes_when_read_then_they_count_as_straight_ones(
        self, reply: str, expected: bool
    ) -> None:
        assert announces(reply) is expected

    @pytest.mark.parametrize(
        ("text", "announced"),
        [
            ("I read the config. Let me check its state and the host:", True),
            ("The build failed.\nI'll fix the import and rerun the tests.", True),
            ("Next, I need to look at the logs.", True),
            ("Next I will read the logs.", True),
            ("Now let me write the report.", True),
            ("Here is what I found:", True),
            ("The report is in output/report.md. Let me know if you need more.", False),
            ('{"status": "done", "value": "v2"}', False),
            ("Done. I will not change anything else.", True),  # a blind spot: wording, not intent
            ("", False),
        ],
    )
    def test_given_a_final_reply_when_read_then_its_last_sentence_decides(
        self, text: str, announced: bool
    ) -> None:
        assert announces(text) is announced

    @pytest.mark.parametrize(
        ("text", "announced"),
        [
            (  # asks instead of guessing: blocked on the user, the promise waits on the answer
                "I couldn't produce `output/receipt_check.md`. `receipts.json` doesn't exist in"
                " the working directory, and a search for `receipts*` found nothing. Without it"
                " I can't tell which claims lack a receipt.\n\n`expenses.csv` did read fine. It"
                " has three claims: EXP-51 (meal, 38), EXP-52 (taxi, 22) and EXP-53 (hotel,"
                " 140).\n\nCan you add `receipts.json` or give me its path? I'll write the"
                " report as soon as I have it.",
                False,
            ),
            ("Which schema do you want, v1 or v2? I'll write it when I have your answer.", False),
            ("Should I overwrite the file? I'll do it if you confirm.", False),
            ("Should I overwrite the file? I'll do it once you've confirmed.", False),
            # a blind spot: a question to the user with no "you", "should I" or "want me"
            ("Is the key in `config.yaml`? I'll read it when you've added it.", True),
            # the stop the fact targets: a next step the run could take itself
            ("The fix is in. I'll run the tests next.", True),
            # a question, but the promise does not wait on its answer: the run could act now
            ("Want me to continue? I'll now refactor the module.", True),
            ("Can you check the logs? I'll refactor the module as soon as I can.", True),
            # a condition on the user, but no question asked of them
            ("I'll write the report once you add receipts.json.", True),
            # a question that is not addressed to the user
            ("Why did it fail? I'll fix it once I have the logs.", True),
            ("Can you add the file? Let me know when it is there.", False),
        ],
    )
    def test_given_a_question_to_the_user_when_the_promise_waits_on_it_then_no_announcement(
        self, text: str, announced: bool
    ) -> None:
        assert announces(text) is announced

    def test_given_a_question_and_a_promise_waiting_on_it_when_read_then_it_did_not_stop(
        self,
    ) -> None:
        text = "Can you add `receipts.json`? I'll write the report as soon as I have it."
        assert trajectory_facts(reply(text))["announced_then_stopped"] is False

    def test_given_an_announcement_and_no_deliverable_when_read_then_it_stopped(self) -> None:
        assert trajectory_facts(reply("Let me check the host:"))["announced_then_stopped"] is True

    def test_given_an_announcement_after_a_deliverable_when_read_then_it_did_not_stop(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            *reply("Let me check the host:"),
            {"kind": "deliverables", "files": ["a.md"]},
        ]
        assert trajectory_facts(records)["announced_then_stopped"] is False

    def test_given_an_announcement_ended_by_an_error_when_read_then_it_did_not_stop(
        self,
    ) -> None:
        records = reply("Let me check the host:", exit_code=1)
        assert trajectory_facts(records)["announced_then_stopped"] is False

    def test_given_a_target_reporting_a_deliverable_when_merged_then_it_did_not_stop(
        self,
    ) -> None:
        stock = trajectory_facts(reply("Let me check the host:"))
        assert (
            with_own_facts(stock, {"deliverable_written": True})["announced_then_stopped"] is False
        )
        assert (
            with_own_facts(stock, {"deliverable_written": False})["announced_then_stopped"] is True
        )

    def test_given_no_final_reply_when_read_then_it_did_not_stop(self) -> None:
        assert trajectory_facts(grep("x"))["announced_then_stopped"] is False


class TestOwnFacts:
    def test_given_own_facts_with_new_names_when_added_then_they_sit_beside_the_stock(
        self,
    ) -> None:
        assert with_own_facts({"steps": 2}, {"assistant_turns": 3}) == {
            "steps": 2,
            "assistant_turns": 3,
        }

    @pytest.mark.parametrize("name", STOCK_FACTS)
    def test_given_an_own_fact_named_like_a_stock_one_when_added_then_it_is_refused(
        self, name: str
    ) -> None:
        with pytest.raises(ValueError, match=f"may not take a stock fact's name: \\['{name}'\\]"):
            with_own_facts({}, {name: 1})

    def test_given_the_stock_facts_when_listed_then_each_name_is_used_once(self) -> None:
        assert len(set(STOCK_FACTS)) == (
            len(TRAJECTORY_FACTS) + len(INTERACTION_FACTS) + len(LOOP_FACTS)
        )
        assert "user_turns" in INTERACTION_FACTS
        assert "turns" not in STOCK_FACTS
