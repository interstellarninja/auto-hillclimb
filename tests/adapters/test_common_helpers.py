"""The helpers every target shares: building a variant, the key, the sandbox option, the
deadlines, the error ladder, usage readers and option readers."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest

from auto_hillclimb.adapters.common import process
from auto_hillclimb.adapters.common.deliverables import (
    OUTPUT_DIR,
    Collected,
    collect,
    temp_parent,
    throwaway_root,
)
from auto_hillclimb.adapters.common.keys import KEY_ENV, is_secret_name, require_key
from auto_hillclimb.adapters.common.options import (
    CACHE_DIR,
    choice_option,
    text_option,
    tool_path,
)
from auto_hillclimb.adapters.common.process import (
    SANDBOX_EXEC,
    ChildExit,
    confine,
    deadlines,
    exit_error,
    program_roots,
    read_guard,
    sandbox_option,
    stop_word,
    use_sandbox,
)
from auto_hillclimb.adapters.common.usage import (
    camel_row,
    content_text,
    cost_ceiling,
    count,
    failed_usage,
    openai_row,
    over_ceiling,
    spent,
    totals,
)
from auto_hillclimb.adapters.common.variant import apply_arm, refuse_unless_base
from auto_hillclimb.adapters.targets.hermes import usage as hermes_usage
from auto_hillclimb.adapters.targets.pi import usage as pi_usage
from auto_hillclimb.core.errors import ArmRefused, ClimbRefused, TargetError
from auto_hillclimb.core.types import Arm, FileChange, Limits, UsageRow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing


def arm(kind: Literal["base", "control", "candidate"], *changes: FileChange) -> Arm:
    return Arm(id="a1", kind=kind, fingerprint="f", files=changes)


class TestApplyArm:
    def test_given_a_parent_and_an_arm_when_applied_then_changes_land_and_deletes_go(
        self, tmp_path: Path
    ) -> None:
        base = tmp_path / "base"
        base.mkdir()
        (base / "keep.md").write_text("keep\n", "utf-8")
        (base / "drop.md").write_text("drop\n", "utf-8")
        dest = tmp_path / "dest"
        dest.mkdir()
        (dest / "stale.md").write_text("from an earlier build\n", "utf-8")
        apply_arm(
            base,
            arm(
                "candidate",
                FileChange(path="sub/new.md", content="new\n"),
                FileChange(path="drop.md", content=None),
            ),
            dest,
        )
        assert sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*.md")) == [
            "keep.md",
            "sub/new.md",
        ]
        assert (dest / "sub" / "new.md").read_text("utf-8") == "new\n"

    def test_given_a_failing_check_when_an_arm_then_refused_and_when_the_base_then_raised(
        self,
    ) -> None:
        def check() -> str:
            raise TargetError("says too much")

        with pytest.raises(ArmRefused, match=r"^says too much$"):
            refuse_unless_base(arm("candidate"), check)
        with pytest.raises(TargetError, match=r"^says too much$") as caught:
            refuse_unless_base(arm("base"), check)
        assert not isinstance(caught.value, ArmRefused)
        assert refuse_unless_base(arm("candidate"), lambda: "fine") == "fine"


class TestRequireKey:
    def test_given_a_key_when_required_then_the_environment_and_the_key_come_back(
        self,
    ) -> None:
        environ = {KEY_ENV: "sk-0123456789"}
        assert require_key(environ, KEY_ENV, "pi") == (environ, "sk-0123456789")

    def test_given_a_short_key_when_required_then_refused_at_no_cost(self) -> None:
        with pytest.raises(TargetError) as caught:
            require_key({KEY_ENV: "short"}, KEY_ENV, "pi")
        assert str(caught.value) == f"{KEY_ENV} is not set: the pi agent has no provider key"
        assert caught.value.usage == ()

    def test_given_names_when_asked_then_credentials_are_named_by_suffix(self) -> None:
        assert [is_secret_name(n) for n in ("X_API_KEY", "gh_token", "PATH")] == [
            True,
            True,
            False,
        ]


class TestSandbox:
    def test_given_options_when_read_then_only_a_mode_passes(self) -> None:
        assert sandbox_option({}) == "auto"
        assert sandbox_option({"sandbox": "none"}) == "none"
        with pytest.raises(
            ClimbRefused, match=r"^target_options\.sandbox is auto, seatbelt or none$"
        ):
            sandbox_option({"sandbox": "docker"})

    def test_given_no_sandbox_exec_when_asked_then_auto_runs_free_and_seatbelt_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(process, "seatbelt_available", lambda: False)
        assert use_sandbox("auto") is False
        assert use_sandbox("none") is False
        with pytest.raises(TargetError, match="sandbox was asked for"):
            use_sandbox("seatbelt")

    def test_given_an_argv_when_confined_then_the_profile_is_written_and_named(
        self, tmp_path: Path
    ) -> None:
        argv = confine(
            ["prog", "x"], tmp_path, writable=[tmp_path], readable=[tmp_path / "missing"]
        )
        assert argv == [SANDBOX_EXEC, "-f", str(tmp_path / "profile.sb"), "prog", "x"]
        assert "missing" not in (tmp_path / "profile.sb").read_text("utf-8")

    def test_given_a_linked_program_when_rooted_then_both_installs_are_named(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "real" / "bin").mkdir(parents=True)
        (tmp_path / "real" / "bin" / "node").write_text("", "utf-8")
        (tmp_path / "link" / "bin").mkdir(parents=True)
        (tmp_path / "link" / "bin" / "node").symlink_to(tmp_path / "real" / "bin" / "node")
        assert program_roots(tmp_path / "link" / "bin" / "node") == [
            tmp_path / "link",
            (tmp_path / "real").resolve(),
        ]


class TestEndOfRun:
    def test_given_a_timeout_when_measured_then_the_kill_and_the_budget_sit_under_it(
        self,
    ) -> None:
        assert deadlines(105.0) == (100.0, 90.0)
        assert deadlines(2000.0) == (1995.0, 1935.0)
        assert deadlines(3.0) == (1.0, 0.9)

    def test_given_each_ending_when_read_then_the_stop_word_and_error_follow_the_ladder(
        self,
    ) -> None:
        ended = ChildExit(0, False, "", ())
        timed = ChildExit(None, True, "", ())
        stopped = ChildExit(None, False, "cost_ceiling: 2 of 1 USD", ())
        assert [stop_word(e) for e in (ended, timed, stopped)] == [
            "ended",
            "timeout",
            "cost_ceiling: 2 of 1 USD",
        ]
        assert exit_error(timed, ["launchctl list"], 9.0) == (
            "the agent's process tried to run: launchctl list"
        )
        assert exit_error(timed, [], 9.0) == "killed at its deadline of 9s"
        assert exit_error(stopped, [], 9.0) == ""
        assert exit_error(ended, [], 9.0) is None

    def test_given_no_guard_log_when_read_then_nothing_was_tripped(self, tmp_path: Path) -> None:
        assert read_guard(tmp_path / "none.log") == []
        (tmp_path / "t.log").write_text("open x\nlaunchctl y\n", "utf-8")
        assert read_guard(tmp_path / "t.log") == ["open x", "launchctl y"]


def write(markdown: str, path: Path) -> None:
    path.write_text(markdown, "utf-8")


class TestRoots:
    def test_given_no_parent_when_asked_then_the_system_temp_folder(self, tmp_path: Path) -> None:
        assert temp_parent(tmp_path) == tmp_path.resolve()
        assert temp_parent(None).is_dir()

    def test_given_a_root_in_the_case_folder_when_made_then_refused_with_the_usage_given(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        variant = run / "variants" / "base"
        variant.mkdir(parents=True)
        with pytest.raises(TargetError) as caught:
            throwaway_root(run / "work", "ahc-t-", variant_root=str(variant), workdir=tmp_path)
        assert caught.value.usage == ()
        with pytest.raises(TargetError) as unknown:
            throwaway_root(
                run / "work", "ahc-t-", variant_root=str(variant), workdir=tmp_path, usage=None
            )
        assert unknown.value.usage is None

    def test_given_a_finished_run_when_collected_then_rendered_scrubbed_and_listed(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / OUTPUT_DIR).mkdir()
        (tmp_path / OUTPUT_DIR / "m.docx.md").write_text("key sk-secret-1\n", "utf-8")
        got = collect(tmp_path, write, ("sk-secret-1",))
        assert got == Collected(
            converted=["output/m.docx"],
            scrubbed=["output/m.docx", "sources/m.docx.md"],
            written=("output/m.docx",),
        )


class TestUsage:
    def test_given_values_of_every_shape_when_counted_then_only_positive_whole_numbers_count(
        self,
    ) -> None:
        assert [count(v) for v in (7, 0, -3, True, 2.0, "5", None)] == [7, 0, 0, 0, 0, 0, 0]
        assert hermes_usage.count is count
        assert pi_usage.count is count

    def test_given_camel_usage_when_read_then_a_row_with_cache_split_out(self) -> None:
        row = camel_row("m", {"input": 4, "output": 2, "cacheRead": 9, "cacheWrite": 1.0})
        assert row == UsageRow(
            model="m", input_tokens=4, output_tokens=2, cached_input_tokens=9, cache_write_tokens=0
        )
        assert spent(row) is True
        assert spent(camel_row("m", None)) is False

    def test_given_responses_usage_when_read_then_fresh_input_is_the_total_less_the_cache(
        self,
    ) -> None:
        usage = {
            "input_tokens": 1_000,
            "output_tokens": 300,
            "input_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 100},
            "output_tokens_details": {"reasoning_tokens": 120},
        }
        assert openai_row("gpt-6.2-sol", usage) == UsageRow(
            model="gpt-6.2-sol",
            input_tokens=300,
            output_tokens=300,
            cached_input_tokens=600,
            cache_write_tokens=100,
        )

    def test_given_chat_completions_usage_when_read_then_it_is_the_same_split(self) -> None:
        usage = {
            "prompt_tokens": 800,
            "completion_tokens": 90,
            "prompt_tokens_details": {"cached_tokens": 500},
            "completion_tokens_details": {"reasoning_tokens": 40},
        }
        assert openai_row("gpt-5.4", usage) == UsageRow(
            model="gpt-5.4", input_tokens=300, output_tokens=90, cached_input_tokens=500
        )

    def test_given_odd_openai_usage_when_read_then_nothing_is_counted_below_zero(self) -> None:
        assert openai_row("m", None) == UsageRow(model="m")
        assert openai_row(
            "m", {"input_tokens": 10, "input_tokens_details": {"cached_tokens": 50}}
        ) == UsageRow(model="m", input_tokens=0, cached_input_tokens=50)

    def test_given_content_when_read_then_only_text_blocks_join(self) -> None:
        blocks = [{"type": "text", "text": "a"}, {"type": "image"}, {"type": "text", "text": "b"}]
        assert [content_text(c) for c in ("s", blocks, 3)] == ["s", "ab", ""]

    def test_given_two_ceilings_when_combined_then_the_lower_holds_and_watching_stops_over_it(
        self,
    ) -> None:
        assert cost_ceiling(Limits(timeout_s=1, max_cost_usd=0.5), 0.2) == 0.2
        assert cost_ceiling(Limits(timeout_s=1), None) is None
        meter = PriceTableMeter({"m": Pricing(1.0, 1.0, 0.0, 0.0)})
        rows = [UsageRow(model="m", input_tokens=300_000, output_tokens=0)]
        assert over_ceiling(meter, 0.2, lambda: rows) == "cost_ceiling: 0.3000 of 0.2000 USD"
        assert over_ceiling(meter, 0.5, lambda: rows) == ""
        assert over_ceiling(meter, None, lambda: pytest.fail("read with no ceiling")) == ""


class TestChargingAFailedRun:
    def test_given_what_a_failed_run_was_seen_to_spend_when_charged_then_that_or_the_reservation(
        self,
    ) -> None:
        row = UsageRow(model="m", input_tokens=5, cached_input_tokens=7)
        assert failed_usage([row]) == (row,)
        assert failed_usage(()) is None
        assert totals([row, row]) == {
            "input_tokens": 10,
            "output_tokens": 0,
            "cache_read_tokens": 14,
            "cache_write_tokens": 0,
        }


class TestOptions:
    def test_given_an_environment_when_a_tool_is_found_then_the_variable_wins(self) -> None:
        assert tool_path({"X_NODE": "/opt/node"}, "X_NODE", ("n",)) == Path("/opt/node")
        assert tool_path({}, "X_NODE", ("pi-node", "bin", "node")) == (
            CACHE_DIR / "pi-node" / "bin" / "node"
        )

    def test_given_options_when_text_or_a_choice_is_read_then_others_are_refused(self) -> None:
        assert text_option({"model": "m"}, "model", "no") == "m"
        with pytest.raises(ClimbRefused, match=r"^model please$"):
            text_option({"model": ""}, "model", "model please")
        assert choice_option({}, "runs_in", ("host", "container"), "host", "no") == "host"
        with pytest.raises(ClimbRefused, match=r"^host or container$"):
            choice_option(
                {"runs_in": "x"}, "runs_in", ("host", "container"), "host", "host or container"
            )
