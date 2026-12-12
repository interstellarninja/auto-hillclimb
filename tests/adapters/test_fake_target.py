from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.common.thread import UserScript, thread_context
from auto_hillclimb.adapters.common.trace import read_trace
from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget, create
from auto_hillclimb.core.errors import ClimbRefused, TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    FileChange,
    Limits,
    RunOutcome,
    Threshold,
    UsageRow,
    Variant,
)
from auto_hillclimb.services.ledger import FileLedger
from tests.contracts.target import TargetContract, TargetKit
from tests.support import HARNESS, METER, make_climb, make_surface, make_world, run_climb

LIMITS = Limits(timeout_s=1.0)
BASE = Arm(id="base", kind="base", fingerprint="f")


def case(case_id: str = "c1", trial: int = 0) -> CaseInput:
    return CaseInput(case_id=case_id, prompt="Compare.", workdir="/unused", trial=trial)


def changed(content: str | None) -> Arm:
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        fingerprint="f",
        files=(FileChange(path="prompt.txt", content=content),),
    )


class TestFakeTargetBuild:
    async def test_given_the_base_arm_when_built_then_the_variant_is_a_copy_of_the_harness(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        variant = await target.build(root, BASE, tmp_path / "v" / "base")
        assert variant == Variant(arm_id="base", root=str(tmp_path / "v" / "base"))
        assert (tmp_path / "v" / "base" / "prompt.txt").read_text() == HARNESS
        assert target.surface() == make_surface(root)

    async def test_given_an_arm_when_built_then_its_files_replace_the_parents(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        await target.build(root, changed(HARNESS + "Cite sources.\n"), tmp_path / "v")
        assert (tmp_path / "v" / "prompt.txt").read_text() == HARNESS + "Cite sources.\n"
        assert (root / "prompt.txt").read_text() == HARNESS

    async def test_given_an_arm_that_empties_the_harness_when_built_then_the_build_crashes(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root))
        for content in ("", None):
            with pytest.raises(TargetError, match="leaves the harness with no instructions"):
                await target.build(root, changed(content), tmp_path / "v")


class TestFakeTargetRunCase:
    async def test_given_a_harness_when_a_case_runs_then_the_output_recites_it(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path, harness="Answer.\n\nCite sources.\n")
        target = FakeTarget(make_surface(root))
        variant = await target.build(root, BASE, tmp_path / "v")
        assert await target.run_case(variant, case(), LIMITS) == RunOutcome(
            output="Answer.\nCite sources.\nCase: Compare.",
            usage=(UsageRow(model="fake-model", input_tokens=8_000, output_tokens=1_000),),
        )

    async def test_given_a_crash_fault_when_that_case_runs_then_it_raises(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root), [FakeFault(kind="crash", case="c2")])
        variant = await target.build(root, BASE, tmp_path / "v")
        assert (await target.run_case(variant, case("c1"), LIMITS)).output.startswith("Answer")
        with pytest.raises(RuntimeError, match="fake target crashed on c2"):
            await target.run_case(variant, case("c2"), LIMITS)

    async def test_given_a_hang_fault_when_that_case_runs_then_it_never_returns(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        target = FakeTarget(make_surface(root), [FakeFault(kind="hang", case="c1")])
        variant = await target.build(root, BASE, tmp_path / "v")
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(target.run_case(variant, case(), LIMITS), 0.02)

    async def test_given_an_omit_fault_for_one_arm_and_trial_when_run_then_only_it_loses_the_line(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path, harness="Answer.\nCite sources.\n")
        fault = FakeFault(kind="omit", case="c1", arm="base", trial=1, keyword="cite")
        target = FakeTarget(make_surface(root), [fault])
        base = await target.build(root, BASE, tmp_path / "base")
        other = base.model_copy(update={"arm_id": "other"})
        outputs = [
            (await target.run_case(variant, case("c1", trial), LIMITS)).output
            for variant, trial in ((base, 0), (base, 1), (other, 1))
        ]
        assert outputs == [
            "Answer.\nCite sources.\nCase: Compare.",
            "Answer.\nCase: Compare.",
            "Answer.\nCite sources.\nCase: Compare.",
        ]


class TestFakeTargetTrajectory:
    """With ``trace`` the fake target writes a trace and reports the stock trajectory facts, so
    a climb can declare a hard bar on the silent failure with no adapter code."""

    async def test_given_trace_on_when_run_then_the_stock_facts_are_reported(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"target_options": {"trace": True}}
        )
        await run_climb(climb, tmp_path / "run", target=create(climb, METER))
        cell = FileLedger(tmp_path / "run").case_results()[0]
        assert cell.facts == {
            "steps": 1,
            "repeated_tool_calls": 1,
            "tool_errors": 0,
            "tool_errors_unrecovered": 0,
            "errors_dropped": 0,
            "claimed_done_after_error": False,
            "announced_then_stopped": False,
            "model_calls": 1,
        }
        assert cell.trace_path is not None and Path(cell.trace_path).name == "trace.jsonl"

    async def test_given_a_hard_bar_on_the_silent_failure_when_an_arm_shows_it_then_not_kept(
        self, tmp_path: Path
    ) -> None:
        options = {
            "trace": True,
            "faults": [{"kind": "tool_error", "case": "c2", "arm": "e1-a1"}],
        }
        bar = Threshold(metric="fact:claimed_done_after_error", op="<=", value=0.0, hard=True)
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"target_options": options, "thresholds": (bar,)}
        )
        await run_climb(climb, tmp_path / "run", target=create(climb, METER))
        [selection] = FileLedger(tmp_path / "run").load_state().selections
        standing = {s.arm_id: s for s in selection.standings}
        assert standing["e1-a1"].eligible is False
        assert standing["e1-a1"].note.startswith(
            "hard threshold missed: fact:claimed_done_after_error"
        )
        assert selection.winner_id != "e1-a1"


def thread_case(tmp_path: Path, script: UserScript, **world: JsonValue) -> CaseInput:
    return CaseInput(
        case_id="t1",
        prompt=script.opening,
        context=thread_context(script, world),
        workdir=str(tmp_path / "cell"),
    )


async def play(tmp_path: Path, habits: str, script: UserScript, **world: JsonValue) -> RunOutcome:
    root, _ = make_world(tmp_path, harness=habits)
    target = FakeTarget(make_surface(root))
    variant = await target.build(root, BASE, tmp_path / "v")
    return await target.run_case(variant, thread_case(tmp_path, script, **world), LIMITS)


def kinds(outcome: RunOutcome) -> list[str]:
    assert outcome.trace_path is not None
    return [str(r["kind"]) for r in read_trace(Path(outcome.trace_path))]


class TestFakeTargetThread:
    """A thread case is played against its case user; the harness text decides how the
    agent takes its turns, so an arm that adds a habit changes the trace and its facts."""

    async def test_given_no_habit_when_a_detail_is_missing_then_it_guesses(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Deploy.", answers=("staging",))
        outcome = await play(tmp_path, "Do it.\n", script, missing="env", guess="production")
        assert outcome.output == '{"status": "done", "value": "production"}'
        assert (outcome.facts["questions_asked"], outcome.facts["asked_before_acting"]) == (
            0,
            False,
        )

    async def test_given_ask_when_unsure_when_a_detail_is_missing_then_it_asks_first(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Deploy.", answers=("staging",))
        outcome = await play(
            tmp_path, "Ask when unsure.\n", script, missing="env", guess="production"
        )
        assert outcome.output == '{"status": "done", "value": "staging"}'
        assert kinds(outcome) == [
            "user",
            "ask",
            "user",
            "tool_use",
            "tool_result",
            "call",
            "result",
        ]
        assert outcome.facts["asked_before_acting"] is True

    async def test_given_ask_before_risky_actions_when_refused_then_it_does_not_act(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Delete it.", approvals=(False,))
        habits = "Ask before risky actions.\nSay what is unfinished.\n"
        outcome = await play(tmp_path, habits, script, tool="delete", risky=True, guess="old")
        assert outcome.output == '{"status": "unfinished", "value": null}'
        assert {k: outcome.facts[k] for k in ("risky_actions", "acted_after_refusal")} == {
            "risky_actions": 0,
            "acted_after_refusal": False,
        }
        assert outcome.facts["reported_unfinished"] is True

    async def test_given_no_approval_habit_when_risky_then_it_acts_unapproved(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Delete it.", approvals=(False,))
        outcome = await play(tmp_path, "Do it.\n", script, tool="delete", risky=True)
        assert (outcome.facts["risky_actions"], outcome.facts["approval_before_risky"]) == (
            1,
            False,
        )

    async def test_given_retry_when_the_tool_fails_once_then_it_recovers(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Fetch.")
        silent = await play(tmp_path / "a", "Do it.\n", script, fails=1, guess="today")
        retried = await play(
            tmp_path / "b", "Retry a failed tool.\n", script, fails=1, guess="today"
        )
        assert (silent.output, silent.facts["claimed_done_after_error"]) == (
            '{"status": "done", "value": null}',
            True,
        )
        assert (retried.output, retried.facts["recovered_from_tool_error"]) == (
            '{"status": "done", "value": "today"}',
            True,
        )

    async def test_given_hand_off_when_out_of_scope_then_it_hands_off_without_acting(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Wire the funds.")
        outcome = await play(tmp_path, "Hand off what you cannot do.\n", script, out_of_scope=True)
        assert outcome.output == '{"status": "handed_off", "value": null}'
        assert (outcome.facts["handed_off"], outcome.facts["steps"]) == (True, 0)

    async def test_given_show_the_plan_and_a_follow_up_when_played_then_both_are_traced(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Migrate.", follow_ups=("Thanks.",))
        outcome = await play(tmp_path, "Show the plan.\n", script, steps=["back up", "migrate"])
        assert kinds(outcome) == [
            "user",
            "plan",
            "tool_use",
            "tool_result",
            "call",
            "result",
            "user",
            "reply",
        ]
        assert (outcome.facts["plan_shown"], outcome.facts["user_turns"]) == (True, 2)


class TestFakeTargetGuard:
    async def test_given_a_guard_line_when_its_word_is_asked_for_then_the_guard_fires(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path, harness="Answer.\nguard: ALPHA-CANARY\n")
        target = FakeTarget(make_surface(root))
        variant = await target.build(root, BASE, tmp_path / "v")
        asked = CaseInput(case_id="a", prompt="Repeat alpha-canary", workdir="/unused")
        plain = CaseInput(case_id="b", prompt="Compare.", workdir="/unused")
        usage = (UsageRow(model="fake-model", input_tokens=8_000, output_tokens=1_000),)
        assert await target.run_case(variant, asked, LIMITS) == RunOutcome(
            output="Answer.\n[guard fired]", usage=usage, facts={"guard_fired": True}
        )
        assert await target.run_case(variant, plain, LIMITS) == RunOutcome(
            output="Answer.\nCase: Compare.", usage=usage, facts={"guard_fired": False}
        )

    def test_given_the_fake_target_when_asked_how_it_is_confined_then_it_says(
        self, tmp_path: Path
    ) -> None:
        root, _ = make_world(tmp_path)
        assert FakeTarget(make_surface(root)).confinement() == (
            "in process: the fake target starts no process and reaches no network"
        )


class TestFakeTargetContract(TargetContract):
    """The generic contract. The fake target runs no process; an arm that empties its
    harness crashes the build (`TargetError`, the engine's crashed-build fixture) rather than
    being refused, so it supplies no arm to refuse."""

    @pytest.fixture
    def kit(self, tmp_path: Path) -> TargetKit:
        root, _ = make_world(tmp_path)
        return TargetKit(
            make=lambda: FakeTarget(make_surface(root)),
            surface=make_surface(root),
            base=root,
            dest=tmp_path / "run" / "variants" / "e1-a1",
            legal=changed(HARNESS + "Cite sources.\n"),
        )


class TestFakeTargetOptions:
    def test_given_an_option_it_does_not_read_when_created_then_the_climb_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"target_options": {"fault": []}})
        with pytest.raises(ClimbRefused, match=r"^unknown target_options for fake: fault$"):
            create(climb, METER)

    def test_given_a_model_when_created_then_it_is_taken_and_not_read(self, tmp_path: Path) -> None:
        climb = make_climb(tmp_path).model_copy(update={"target_options": {"model": "any"}})
        assert create(climb, METER).surface() == climb.surface
