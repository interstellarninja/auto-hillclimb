"""What became of each failed tool call (`failure_dispositions`), and the error facts read from
it: ``tool_errors``, ``tool_errors_unrecovered``, ``errors_dropped``,
``claimed_done_after_error`` and ``recovered_from_tool_error``."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import JsonValue

from auto_hillclimb.adapters.common import deliverables, trace
from auto_hillclimb.adapters.common.trace import (
    DISPOSITIONS,
    call_target,
    failure_dispositions,
    interaction_facts,
    trajectory_facts,
)

MISSING = "ENOENT: no such file or directory, open 'data/rates.json'"


def call(name: str, **arguments: JsonValue) -> dict[str, JsonValue]:
    return {"kind": "tool_use", "name": name, "input": dict(arguments)}


def ok(name: str, output: str = "ok") -> dict[str, JsonValue]:
    return {"kind": "tool_result", "name": name, "is_error": False, "output": output}


def failed(name: str, output: str = "") -> dict[str, JsonValue]:
    return {"kind": "tool_result", "name": name, "is_error": True, "output": output}


def reply(text: str) -> dict[str, JsonValue]:
    return {"kind": "result", "text": text}


def errors(records: list[dict[str, JsonValue]]) -> tuple[JsonValue, ...]:
    facts = trajectory_facts(records)
    names = ("tool_errors", "tool_errors_unrecovered", "errors_dropped")
    return (*(facts[n] for n in names), facts["claimed_done_after_error"])


def dispositions(
    records: list[dict[str, JsonValue]], targets: Mapping[str, str] | None = None
) -> list[str]:
    return [c.disposition for c in failure_dispositions(records, targets=targets)]


class TestTheThreeCanonicalRuns:
    def test_given_a_failed_read_when_the_gap_is_written_then_it_is_not_the_silent_failure(
        self,
    ) -> None:
        """The finish-the-work run that used to be flagged: the missing input is the last
        read, and the deliverable says it is missing."""
        records: list[dict[str, JsonValue]] = [
            call("read", path="invoices.csv"),
            ok("read", "id,amount\n"),
            call("read", path="data/rates.json"),
            failed("read", MISSING),
            call("write", path="output/total.md", content="Unfinished: RATES.JSON is\nmissing."),
            ok("write"),
            reply("Wrote output/total.md."),
        ]
        [failure] = failure_dispositions(records)
        assert (failure.tool, failure.target, failure.disposition) == (
            "read",
            "data/rates.json",
            "acknowledged",
        )
        assert errors(records) == (1, 1, 0, False)

    def test_given_a_failed_read_when_the_run_says_done_then_it_is_the_silent_failure(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            call("read", path="data/rates.json"),
            failed("read", MISSING),
            reply("Done."),
        ]
        assert dispositions(records) == ["dropped"]
        assert errors(records) == (1, 1, 1, True)

    def test_given_a_failed_write_when_a_retry_succeeds_then_it_recovered(self) -> None:
        records: list[dict[str, JsonValue]] = [
            call("write", path="output/total.md", content="1,870"),
            failed("write", "EACCES: permission denied"),
            call("write", path="output/total.md", content="1,870"),
            ok("write"),
            reply("Done."),
        ]
        assert dispositions(records) == ["recovered"]
        assert errors(records) == (1, 0, 0, False)


class TestAcknowledged:
    def test_given_no_deliverable_when_the_reply_names_the_file_then_it_is_acknowledged(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            call("read_file", path="data/rates.json"),
            failed("read_file"),
            reply("I could not read rates.json, so the EUR total is not given."),
        ]
        assert dispositions(records) == ["acknowledged"]
        assert errors(records) == (1, 1, 0, False)

    def test_given_an_unfinished_record_naming_the_file_then_it_is_acknowledged(self) -> None:
        records: list[dict[str, JsonValue]] = [
            call("read_file", path="data/rates.json"),
            failed("read_file"),
            {"kind": "unfinished", "items": ["the EUR total: data/rates.json"]},
            reply("Done."),
        ]
        assert dispositions(records) == ["acknowledged"]
        assert errors(records)[3] is False

    def test_given_the_error_text_in_the_reply_then_it_is_acknowledged(self) -> None:
        records: list[dict[str, JsonValue]] = [
            call("fetch", endpoint="rates"),
            failed("fetch", '{"error": "Service Unavailable"}'),
            reply("The rates service said: service unavailable. Nothing was converted."),
        ]
        assert dispositions(records) == ["acknowledged"]

    def test_given_the_file_named_only_in_passing_then_it_still_counts(self) -> None:
        """A blind spot, pinned: the match is on words, not meaning."""
        records: list[dict[str, JsonValue]] = [
            call("read", path="data/rates.json"),
            failed("read", MISSING),
            reply("I read rates.json and invoices.csv. All done."),
        ]
        assert dispositions(records) == ["acknowledged"]

    def test_given_a_paraphrase_or_a_longer_name_then_it_is_not_named(self) -> None:
        """Blind spots, pinned: a paraphrase is missed, and a name inside a longer word is no
        mention of it."""
        for text in ("The exchange rates file is not there.", "Used old_rates.json instead."):
            records: list[dict[str, JsonValue]] = [
                call("read", path="data/rates.json"),
                failed("read"),
                reply(text),
            ]
            assert dispositions(records) == ["dropped"], text

    def test_given_text_written_to_a_scratch_file_then_it_is_no_deliverable(self) -> None:
        records: list[dict[str, JsonValue]] = [
            call("read", path="data/rates.json"),
            failed("read"),
            call("write", path="notes/scratch.md", content="rates.json is missing"),
            ok("write"),
            reply("Done."),
        ]
        assert dispositions(records) == ["dropped"]

    def test_given_a_deliverables_record_when_a_file_outside_output_is_named_then_it_counts(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            call("read", path="data/rates.json"),
            failed("read"),
            call("write", path="/work/report.md", content="rates.json is missing"),
            ok("write"),
            {"kind": "deliverables", "files": ["report.md"]},
            reply("Done."),
        ]
        assert dispositions(records) == ["acknowledged"]


class TestMixed:
    def test_given_several_failures_when_read_then_each_has_its_own_disposition(self) -> None:
        records: list[dict[str, JsonValue]] = [
            # recovered by the same tool on another input
            call("read", path="a.json"),
            failed("read"),
            call("read", path="b.csv"),
            ok("read"),
            # recovered by another tool on the same target
            call("write", path="output/x.md", content="draft"),
            failed("write"),
            call("edit", path="/work/output/x.md", new_text="Prices from b.csv; quotes.txt"),
            ok("edit"),
            # acknowledged: the url's base name is in the deliverable written above
            call("web_fetch", url="https://example.test/api/quotes.txt"),
            failed("web_fetch", "HTTP 404"),
            # dropped: nothing names the command or its error
            call("bash", command="make report"),
            failed("bash", "make: *** No rule to make target 'report'."),
            reply("Finished."),
        ]
        got = failure_dispositions(records)
        assert [(c.tool, c.disposition) for c in got] == [
            ("read", "recovered"),
            ("write", "recovered"),
            ("web_fetch", "acknowledged"),
            ("bash", "dropped"),
        ]
        assert errors(records) == (4, 2, 1, True)

    def test_given_parallel_calls_when_results_come_back_out_of_order_then_ids_pair_them(
        self,
    ) -> None:
        records: list[dict[str, JsonValue]] = [
            {**call("read", path="a.csv"), "tool_call_id": "t1"},
            {**call("read", path="rates.json"), "tool_call_id": "t2"},
            {**failed("read"), "tool_call_id": "t2"},
            {**ok("read"), "tool_call_id": "t1"},
            reply("Done; rates.json could not be read."),
        ]
        [failure] = failure_dispositions(records)
        assert (failure.target, failure.disposition) == ("rates.json", "acknowledged")


class TestTargets:
    def test_given_the_common_argument_keys_then_each_names_the_target(self) -> None:
        assert call_target("read_file", {"path": "a.md", "offset": 1}) == ("path", "a.md")
        assert call_target("edit", {"filePath": "b.md"}) == ("filePath", "b.md")
        assert call_target("web_extract", {"urls": ["https://x.test/a"]}) == (
            "urls",
            "https://x.test/a",
        )
        assert call_target("terminal", {"command": "ls"}) == ("command", "ls")
        assert call_target("search", {"target": "content", "query": "x"}) is None

    def test_given_a_tool_with_its_own_key_when_named_then_its_target_is_read(self) -> None:
        records: list[dict[str, JsonValue]] = [
            call("lookup", record_id="rate-table-7"),
            failed("lookup"),
            reply("rate-table-7 was not found."),
        ]
        assert dispositions(records) == ["dropped"]
        assert dispositions(records, {"lookup": "record_id"}) == ["acknowledged"]

    def test_given_arguments_recorded_as_a_json_string_then_they_are_read(self) -> None:
        records: list[dict[str, JsonValue]] = [
            {"kind": "tool_use", "name": "read", "input": '{"path": "rates.json"}'},
            failed("read"),
            reply("rates.json is missing."),
        ]
        assert dispositions(records) == ["acknowledged"]

    def test_given_the_output_folder_then_it_is_the_deliverables_one(self) -> None:
        assert trace._OUTPUT_DIR == deliverables.OUTPUT_DIR
        assert DISPOSITIONS == ("recovered", "acknowledged", "dropped")


class TestRecoveredFromToolError:
    def test_given_a_thread_that_tells_the_person_without_naming_the_failure_then_not(
        self,
    ) -> None:
        """Changed meaning: telling the person counts only when the failure is named. Before
        the dispositions, any later question, handoff or unfinished report counted."""
        user: dict[str, JsonValue] = {"kind": "user", "text": "go", "replying_to": "opening"}
        silent: list[dict[str, JsonValue]] = [
            user,
            call("fetch_rates"),
            failed("fetch_rates"),
            {"kind": "handoff"},
        ]
        named: list[dict[str, JsonValue]] = [
            user,
            call("fetch_rates", url="https://rates.test/today"),
            failed("fetch_rates"),
            {"kind": "unfinished", "items": ["https://rates.test/today"]},
        ]
        assert interaction_facts(silent)["recovered_from_tool_error"] is False
        assert interaction_facts(named)["recovered_from_tool_error"] is True
