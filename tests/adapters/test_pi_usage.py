"""pi's event stream and session file read into usage rows, and the pi factory's refusals."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.trace import TraceWriter, read_trace
from auto_hillclimb.adapters.targets.pi import PI_EXPORT_ENV, PI_NODE_ENV, create, pi_command
from auto_hillclimb.adapters.targets.pi.usage import StreamReader, session_usage, usage_row
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import Climb, UsageRow
from auto_hillclimb.services.metering import PriceTableMeter

MODEL = "claude-sonnet-5-5"


def write_session(folder: Path, *entries: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    lines = [entry if isinstance(entry, str) else json.dumps(entry) for entry in entries]
    (folder / "s.jsonl").write_text("\n".join(lines) + "\n", "utf-8")


class TestUsageRow:
    def test_given_pi_usage_when_read_then_fresh_input_and_cache_are_kept_apart(self) -> None:
        usage = {"input": 10, "output": 5, "cacheRead": 700, "cacheWrite": 30, "cacheWrite1h": 3}
        assert usage_row(MODEL, usage) == UsageRow(
            model=MODEL,
            input_tokens=10,
            output_tokens=5,
            cached_input_tokens=700,
            cache_write_tokens=30,
        )

    def test_given_missing_or_odd_numbers_when_read_then_they_count_as_zero(self) -> None:
        assert usage_row(MODEL, {"input": -3, "output": True, "cacheRead": "9"}) == UsageRow(
            model=MODEL
        )
        assert usage_row(MODEL, None) == UsageRow(model=MODEL)


class TestSessionUsage:
    def test_given_no_session_file_when_read_then_there_is_none(self, tmp_path: Path) -> None:
        assert session_usage(tmp_path / "absent", MODEL) is None
        assert session_usage(tmp_path, MODEL) is None

    def test_given_a_session_when_read_then_each_assistant_call_and_usage_entry_is_a_row(
        self, tmp_path: Path
    ) -> None:
        write_session(
            tmp_path,
            {"type": "session", "id": "s"},
            {"type": "message", "message": {"role": "user", "content": "hi"}},
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "model": "claude-haiku-5-5",
                    "usage": {"input": 3, "output": 4},
                },
            },
            "not json",
            {"type": "message", "message": {"role": "assistant", "usage": {"input": 0}}},
            {"type": "usage", "kind": "cache_warm", "usage": {"cacheRead": 90}},
        )
        assert session_usage(tmp_path, MODEL) == (
            UsageRow(model="claude-haiku-5-5", input_tokens=3, output_tokens=4),
            UsageRow(model=MODEL, cached_input_tokens=90),
        )


def system_records(tmp_path: Path, *messages: Mapping[str, object]) -> list[dict[str, object]]:
    """The ``system`` trace records pi's stream leaves for these system messages."""
    writer = TraceWriter(tmp_path / "t.trace.jsonl", ())
    reader = StreamReader(writer, MODEL)
    for message in messages:
        reader(json.dumps({"type": "message_end", "message": {"role": "system", **message}}))
    writer.close()
    return [
        {key: value for key, value in record.items() if key not in ("seq", "t", "kind")}
        for record in read_trace(tmp_path / "t.trace.jsonl")
        if record["kind"] == "system"
    ]


class TestSystemRecord:
    def test_given_a_prompt_in_sections_when_read_then_the_record_holds_the_text_pi_sent(
        self, tmp_path: Path
    ) -> None:
        # What pi 2026.12 writes: the prompt is in named sections, `content` is "".
        sections = {"identity": "You are pi.", "tools": "<tools>\n- read\n</tools>"}
        assert system_records(tmp_path, {"content": "", "sections": sections}) == [
            {"text": "You are pi.\n\n<tools>\n- read\n</tools>"}
        ]

    def test_given_content_and_sections_when_read_then_content_comes_first(
        self, tmp_path: Path
    ) -> None:
        message = {"content": [{"type": "text", "text": "base"}], "sections": {"a": "addendum"}}
        assert system_records(tmp_path, message) == [{"text": "base\n\naddendum"}]

    def test_given_content_alone_when_read_then_the_record_is_as_before(
        self, tmp_path: Path
    ) -> None:
        assert system_records(tmp_path, {"content": "stock prompt"}, {"content": ""}) == [
            {"text": "stock prompt"},
            {"text": ""},
        ]

    def test_given_a_later_message_that_removes_a_section_when_read_then_it_is_named(
        self, tmp_path: Path
    ) -> None:
        assert system_records(tmp_path, {"content": "", "sections": {"docs": None}}) == [
            {"text": "", "removed_sections": ["docs"]}
        ]


def climb(**options: object) -> Climb:
    return Climb.model_validate(
        {
            "id": "c",
            "target": "pi",
            "benchmark": "fake",
            "proposer": "fake",
            "reward_id": "criterion_pass_rate",
            "arms_per_epoch": 1,
            "surface": {
                "kind": "pi_agent_folder",
                "root": "home",
                "include": options.pop("include", ["APPEND_SYSTEM.md", "settings.json"]),
            },
            "budget": {
                "cap_usd": 1.0,
                "max_epochs": 1,
                "case_timeout_s": 60,
                "trials": 1,
                "cell_estimate_usd": 0.1,
            },
            "target_options": options,
        }
    )


class TestFactory:
    @pytest.fixture
    def installed(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        node = tmp_path / "node"
        node.write_text("", "utf-8")
        export = tmp_path / "pi-src"
        cli = export / "packages" / "coding-agent" / "src" / "cli.ts"
        cli.parent.mkdir(parents=True)
        cli.write_text("", "utf-8")
        monkeypatch.setenv(PI_NODE_ENV, str(node))
        monkeypatch.setenv(PI_EXPORT_ENV, str(export))
        return tmp_path

    @pytest.mark.parametrize(
        ("options", "reason"),
        [
            ({"model": MODEL, "runs_in": "container"}, "unknown target_options for pi: runs_in"),
            ({}, "target_options.model names the model"),
            ({"model": MODEL, "sandbox": "docker"}, "sandbox is auto, seatbelt or none"),
            ({"model": MODEL, "include": ["models.json"]}, "not: models.json"),
        ],
    )
    def test_given_a_declaration_it_cannot_run_when_created_then_it_is_refused(
        self, installed: Path, options: dict[str, object], reason: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=reason):
            create(climb(**options), PriceTableMeter())

    def test_given_no_node_when_created_then_it_is_refused_with_where_to_say(
        self, installed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(PI_NODE_ENV, str(installed / "absent"))
        with pytest.raises(ClimbRefused, match=PI_NODE_ENV):
            create(climb(model=MODEL), PriceTableMeter())

    def test_given_an_export_without_a_bundle_when_created_then_pi_runs_from_its_source(
        self, installed: Path
    ) -> None:
        export = installed / "pi-src"
        assert create(climb(model=MODEL), PriceTableMeter()).surface().include == (
            "APPEND_SYSTEM.md",
            "settings.json",
        )
        assert pi_command(installed / "node", export) == [
            str(installed / "node"),
            "--disable-warning=ExperimentalWarning",
            "--import",
            str(export / "packages/coding-agent/src/experimental/source-resolver.ts"),
            str(export / "packages/coding-agent/src/cli.ts"),
        ]
        bundle = export / "packages/coding-agent/dist/bundle/cli.js"
        bundle.parent.mkdir(parents=True)
        bundle.write_text("", "utf-8")
        assert pi_command(installed / "node", export) == [str(installed / "node"), str(bundle)]
