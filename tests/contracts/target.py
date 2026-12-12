"""The target contract: what every target adapter must do, as tests any target inherits.

A target's test file proves the target by subclassing `TargetContract` and supplying a
`TargetKit` from a ``kit`` fixture. A target that runs its harness as a child process
subclasses `ProcessTargetContract` instead, and its kit carries a `ProcessWorld` (a stand-in
harness answering to the modes in `tests/adapters/standin.py`).

    class TestMyTargetContract(TargetContract):
        @pytest.fixture
        def kit(self, tmp_path: Path) -> TargetKit:
            return TargetKit(...)
"""

from __future__ import annotations

import asyncio
import os
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.lab.reading import PackageReader
from auto_hillclimb.adapters.common import process
from auto_hillclimb.adapters.common.process import GUARDED, seatbelt_available
from auto_hillclimb.adapters.common.thread import UserScript, thread_context
from auto_hillclimb.adapters.common.trace import REDACTED, TRAJECTORY_FACTS, trace_file
from auto_hillclimb.core.components import open_components, target_components
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.ports import Confined, TargetAdapter
from auto_hillclimb.core.types import Arm, CaseInput, Environment, Limits, Surface
from tests.adapters.standin import GPT_MODEL, KEY, MEMO, OPENAI_KEY, ProcessWorld, gone

__all__ = ["ProcessTargetContract", "TargetContract", "TargetKit"]


@dataclass
class TargetKit:
    """What a target's test file hands the contract."""

    #: A target as the tests build it (for a process target, on its ``ok`` stand-in).
    make: Callable[[], TargetAdapter]
    #: The surface the target was declared with; ``base`` is the tree at its root.
    surface: Surface
    base: Path
    #: Where variants are built: ``<run>/variants/<arm>``.
    dest: Path
    #: An arm the target accepts, with at least one file written.
    legal: Arm
    #: An arm whose built variant the target's own check refuses; None: it has no such check.
    illegal: Arm | None = None
    #: Makes the base say more than a variant may; None: the target cannot tell.
    over_broad: Callable[[], None] | None = None
    #: What refuses a case a benchmark staged in a container; None: the target runs it.
    host_only: str | None = None
    #: A case to run, for the container test.
    case: Callable[[], CaseInput] | None = None
    #: A process target's stand-in world.
    world: ProcessWorld | None = None
    #: The process tests' adapter-specific readings.
    crash_error: str = ""
    costly_stop: str = "cost_ceiling: 2.8000 of 0.5000 USD"
    costly_source: str | None = None
    leaked_lines: Sequence[str] = ()
    root_prefix: str = ""
    sweep: Callable[[Path], list[str]] | None = None
    extra: dict[str, object] = field(default_factory=dict)


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


BASE = Arm(id="base", kind="base", fingerprint="f")


class TargetContract:
    """Every target. Not collected on its own: a target's file subclasses it."""

    @pytest.fixture
    def kit(self, tmp_path: Path) -> TargetKit:
        raise NotImplementedError

    # surface and build

    def test_given_the_target_when_asked_then_the_surface_is_the_declared_one(
        self, kit: TargetKit
    ) -> None:
        assert kit.make().surface() == kit.surface

    # components

    def test_given_the_target_when_its_components_are_read_then_each_base_file_has_an_owner(
        self, kit: TargetKit
    ) -> None:
        components = target_components(kit.make())
        names = [c.name for c in components]
        assert len(names) == len(set(names))
        on_surface = [
            path.relative_to(kit.base).as_posix()
            for path in sorted(kit.base.rglob("*"))
            if path.is_file() and kit.surface.contains(path.relative_to(kit.base).as_posix())
        ]
        assert on_surface != []
        for path in on_surface:
            owners = [c for c in components if c.contains(path)]
            assert owners != [], f"{path} is in no component"
            if len(owners) > 1:
                # A file two components share is split by key: every one owns keys, no key twice.
                keys = [key for c in owners for key in c.arm_keys]
                assert all(c.arm_keys for c in owners), path
                assert len(keys) == len(set(keys)), path

    def test_given_each_component_when_a_surface_opens_it_by_name_or_axis_then_it_is_open(
        self, kit: TargetKit
    ) -> None:
        components = target_components(kit.make())
        for component in components:
            by_name = kit.surface.model_copy(update={"components": (component.name,)})
            assert open_components(by_name, components) == (component,)
            by_axis = kit.surface.model_copy(update={"components": (component.axis,)})
            assert component in open_components(by_axis, components)
        assert all(c.state_class != "carried" for c in components)

    async def test_given_an_arm_when_built_then_its_files_are_laid_over_the_base(
        self, kit: TargetKit
    ) -> None:
        variant = await kit.make().build(kit.base, kit.legal, kit.dest)
        assert variant.arm_id == kit.legal.id
        assert Path(variant.root) == kit.dest
        for change in kit.legal.files:
            if change.content is not None:
                assert (kit.dest / change.path).read_text("utf-8") == change.content
        assert _tree(kit.base) != _tree(kit.dest)

    async def test_given_an_arm_when_built_twice_then_the_trees_and_handles_agree(
        self, kit: TargetKit
    ) -> None:
        target = kit.make()
        first = await target.build(kit.base, kit.legal, kit.dest)
        tree = _tree(kit.dest)
        second = await target.build(kit.base, kit.legal, kit.dest)
        assert first == second
        assert _tree(kit.dest) == tree

    async def test_given_an_arm_the_target_refuses_when_built_then_it_is_arm_refused(
        self, kit: TargetKit
    ) -> None:
        if kit.illegal is None:
            pytest.skip("the target has no check of a built variant")
        with pytest.raises(ArmRefused):
            await kit.make().build(kit.base, kit.illegal, kit.dest)

    async def test_given_a_base_that_says_too_much_when_built_then_the_climb_cannot_start(
        self, kit: TargetKit
    ) -> None:
        if kit.over_broad is None:
            pytest.skip("the target cannot tell an over-broad base")
        kit.over_broad()
        with pytest.raises(TargetError) as refused:
            await kit.make().build(kit.base, BASE, kit.dest)
        assert not isinstance(refused.value, ArmRefused)

    async def test_given_any_variant_when_closed_twice_then_close_never_raises(
        self, kit: TargetKit
    ) -> None:
        target = kit.make()
        variant = await target.build(kit.base, BASE, kit.dest)
        await target.close(variant)
        await target.close(variant)
        if kit.illegal is not None:
            with pytest.raises(TargetError):
                await target.build(kit.base, kit.illegal, kit.dest.parent / "refused")
        if kit.world is not None:
            shutil.rmtree(kit.world.temp)
        await target.close(variant)

    async def test_given_a_case_in_a_container_when_run_by_a_host_target_then_refused_free(
        self, kit: TargetKit
    ) -> None:
        if kit.host_only is None or kit.case is None:
            pytest.skip("the target runs a container case, or ignores where it is staged")
        target = kit.make()
        case = kit.case().model_copy(
            update={"container": Environment(container="c1", workdir="/app")}
        )
        with pytest.raises(TargetError, match=kit.host_only) as refused:
            await target.run_case(
                await target.build(kit.base, BASE, kit.dest), case, Limits(timeout_s=60.0)
            )
        assert refused.value.usage == ()
        if kit.world is not None:
            assert not kit.world.report.exists()


class ProcessTargetContract(TargetContract):
    """A target that runs its harness as a child process, on top of the generic contract.
    Its kit carries a `ProcessWorld`."""

    @staticmethod
    def process(kit: TargetKit) -> ProcessWorld:
        assert kit.world is not None, "a process target's kit carries its ProcessWorld"
        return kit.world

    # the run's records

    async def test_given_a_run_when_traced_then_every_record_is_numbered_and_facts_are_stock(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        outcome = await world.run_case("ok")
        trace = world.trace()
        assert [r["seq"] for r in trace] == list(range(1, len(trace) + 1))
        assert all(isinstance(r["t"], float | int) and isinstance(r["kind"], str) for r in trace)
        assert (trace[0]["kind"], trace[-1]["kind"]) == ("run", "outcome")
        assert set(TRAJECTORY_FACTS[:4]) <= set(outcome.facts)
        assert outcome.trace_path == str(trace_file(world.workdir))
        assert Path(outcome.trace_path).is_file()

    async def test_given_a_run_when_the_harness_lists_its_folder_then_it_holds_no_loop_file(
        self, kit: TargetKit
    ) -> None:
        # The case folder holds the task's files (and the harness's own, where it reads them
        # from its workspace); the loop's trace is beside it, out of the child's reach.
        world = self.process(kit)
        outcome = await world.run_case("ok")
        seen = set(world.seen()["workspace"])
        assert "documents" in seen
        assert seen <= {"documents", "output", *world.HARNESS_FILES}
        assert outcome.trace_path is not None
        trace = Path(outcome.trace_path).resolve()
        assert trace.is_file()
        assert world.workdir.resolve() not in trace.parents
        assert trace.parent == world.workdir.resolve().parent

    async def test_given_a_run_that_writes_markdown_when_it_ends_then_a_word_file_is_collected(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        outcome = await world.run_case("ok")
        assert outcome.artifacts == ("output/memo.docx",)
        assert outcome.output == "Wrote the memo."
        assert outcome.cost_usd is None
        assert outcome.trace_path == str(trace_file(world.workdir))
        text = PackageReader().read_as_text(world.workdir / "output" / "memo.docx")
        assert "The ratio is 4.2x against a limit of 4.0x." in text
        assert (world.workdir / "sources" / "memo.docx.md").read_text("utf-8") == MEMO
        assert world.outcome()["converted_to_docx"] == ["output/memo.docx"]
        assert outcome.facts["deliverable_written"] is True

    async def test_given_text_written_straight_to_a_docx_name_when_it_ends_then_it_is_rendered(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        outcome = await world.run_case("plain_docx")
        assert outcome.artifacts == ("output/memo.docx",)
        assert (world.workdir / "output" / "memo.docx").read_bytes()[:4] == b"PK\x03\x04"
        assert world.outcome()["converted_to_docx"] == ["output/memo.docx"]

    async def test_given_two_records_of_spend_that_differ_when_it_ends_then_the_trace_says_so(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("mismatch")
        assert world.outcome()["usage_agrees"] is False

    async def test_given_a_run_that_ends_when_it_returns_then_the_root_is_removed(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("ok")
        assert world.roots() == []
        assert world.outcome()["home_removed"] is True
        assert world.laid_left() == []

    # confinement

    def test_given_the_sandbox_when_asked_then_confinement_is_said_only_where_it_holds(
        self, kit: TargetKit, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = self.process(kit)

        def said(sandbox: str) -> str | None:
            target = world.target("ok", sandbox=sandbox)
            assert isinstance(target, Confined)
            return target.confinement()

        assert said("none") is None
        monkeypatch.setattr(process, "seatbelt_available", lambda: True)
        confined = said("auto")
        assert confined is not None
        assert confined.startswith("seatbelt: each case runs ")
        assert said("seatbelt") == confined
        monkeypatch.setattr(process, "seatbelt_available", lambda: False)
        assert said("auto") is None
        assert said("seatbelt") is None

    # a thread

    def thread(self, world: ProcessWorld, script: UserScript) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt=script.opening,
            context=thread_context(script, {"missing": "the client"}),
            workdir=str(world.workdir),
        )

    async def test_given_a_one_turn_thread_when_run_then_the_agent_is_given_the_opening_alone(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        target = world.target("ok")
        case = self.thread(world, UserScript(opening="Draft the memo."))
        await target.run_case(await world.variant(target), case, Limits(timeout_s=60.0))
        task = world.task_seen()
        assert task.startswith("Draft the memo.\n\nYour file tools write text")
        assert "scripted_user" not in task
        assert "the client" not in task
        said = [r for r in world.trace() if r["kind"] == "user" and "replying_to" in r]
        assert [(r["text"], r["turn"], r["replying_to"]) for r in said] == [
            ("Draft the memo.", 0, "opening")
        ]

    async def test_given_a_thread_that_needs_a_second_turn_when_run_then_it_is_refused_unrun(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        target = world.target("ok")
        case = self.thread(world, UserScript(opening="Draft it.", answers=("the bank",)))
        with pytest.raises(TargetError, match="target plays one turn") as refused:
            await target.run_case(await world.variant(target), case, Limits(timeout_s=60.0))
        assert refused.value.usage == ()
        assert not world.report.exists()
        assert not trace_file(world.workdir).exists()
        assert world.roots() == []

    # stopping

    async def test_given_a_harness_that_crashes_when_it_returns_then_the_root_is_removed(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        with pytest.raises(TargetError, match=kit.crash_error):
            await world.run_case("crash")
        assert world.roots() == []
        trace = world.trace()
        assert next(r for r in trace if r["kind"] == "stderr")["tail"] == list(world.CRASH_TAIL)
        assert trace[-1]["home_removed"] is True
        assert world.laid_left() == []

    @pytest.mark.parametrize("mode", ["crash", "failed", "launchd"])
    async def test_given_a_run_that_started_and_failed_when_charged_then_never_as_free(
        self, kit: TargetKit, mode: str
    ) -> None:
        world = self.process(kit)
        with pytest.raises(TargetError) as failed:
            await world.run_case(mode)
        # What was seen spent, priced; or, with nothing seen, the reservation.
        assert failed.value.usage is None or len(failed.value.usage) > 0

    async def test_given_a_hung_run_when_the_deadline_passes_then_it_and_its_children_are_killed(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        started = time.monotonic()
        with pytest.raises(TargetError, match="killed at its deadline of 1s") as killed:
            await world.run_case("hang", timeout_s=6.0)
        assert killed.value.usage is None
        assert time.monotonic() - started < 15
        seen = world.seen()
        assert len(seen["children"]) == 2
        assert gone([seen["pid"], *seen["children"]])
        assert world.roots() == []
        assert world.outcome()["stop"] == "timeout"

    async def test_given_a_run_the_engine_cancels_when_cancelled_then_nothing_survives(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        target = world.target("hang")
        variant = await world.variant(target)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                target.run_case(variant, world.case(), Limits(timeout_s=600.0)), 1.5
            )
        seen = world.seen()
        assert gone([seen["pid"], *seen["children"]])
        assert world.roots() == []
        outcome = world.outcome()
        assert outcome == {
            "seq": outcome["seq"],
            "t": outcome["t"],
            "kind": "outcome",
            "stop": "cancelled",
            "home_removed": True,
        }
        assert world.laid_left() == []

    async def test_given_a_run_that_spends_past_its_ceiling_when_watched_then_it_is_stopped(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        outcome = await world.run_case("costly", max_agent_cost_usd=0.50)
        assert [(u.input_tokens, u.output_tokens) for u in outcome.usage] == [(900000, 100000)]
        recorded = world.outcome()
        assert recorded["stop"] == kit.costly_stop
        if kit.costly_source is not None:
            assert recorded["usage_source"] == kit.costly_source
        assert gone([world.seen()["pid"]])
        assert world.roots() == []

    def test_given_roots_of_dead_and_living_processes_when_swept_then_only_the_dead_go(
        self, kit: TargetKit, tmp_path: Path
    ) -> None:
        self.process(kit)
        assert kit.sweep is not None
        swept = tmp_path / "sweep"
        dead = swept / f"{kit.root_prefix}999999-abc"
        mine = swept / f"{kit.root_prefix}{os.getpid()}-abc"
        other = swept / "something-else"
        for folder in (dead, mine, other):
            (folder / "home").mkdir(parents=True)
        assert kit.sweep(swept) == [dead.name]
        assert sorted(p.name for p in swept.iterdir()) == sorted([mine.name, other.name])

    # the key stays in the process

    async def test_given_a_run_that_prints_the_key_when_traced_then_the_trace_never_holds_it(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("leak")
        trace = trace_file(world.workdir).read_text("utf-8")
        assert KEY not in trace
        for line in kit.leaked_lines:
            assert line.replace("{REDACTED}", REDACTED) in trace

    async def test_given_a_run_that_writes_the_key_when_it_ends_then_no_file_of_the_run_holds_it(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("leak")
        holding = [
            path.relative_to(world.tmp).as_posix()
            for folder in (world.run, world.temp)
            for path in folder.rglob("*")
            if path.is_file() and KEY.encode() in path.read_bytes()
        ]
        assert holding == []
        assert (world.workdir / "output" / "notes.md").read_text("utf-8") == (
            f"found a key: {REDACTED}\n"
        )
        assert world.outcome()["scrubbed"] == ["output/notes.md"]

    async def test_given_a_run_when_built_and_run_then_the_variant_holds_no_secret(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("ok")
        assert not any(
            KEY.encode() in p.read_bytes() for p in world.variant_dir.rglob("*") if p.is_file()
        )

    async def test_given_no_key_when_a_case_is_run_then_it_is_refused_before_anything_starts(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        with pytest.raises(TargetError, match="ANTHROPIC_API_KEY is not set") as refused:
            await world.run_case("ok", environ={})
        assert world.roots() == []
        assert not world.report.exists()
        assert refused.value.usage == ()

    async def test_given_the_default_provider_and_two_keys_when_run_then_only_anthropics_is_passed(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        await world.run_case("ok", environ={"ANTHROPIC_API_KEY": KEY, "OPENAI_API_KEY": OPENAI_KEY})
        names = set(world.seen()["env"])
        assert "ANTHROPIC_API_KEY" in names
        assert "OPENAI_API_KEY" not in names

    async def test_given_the_openai_provider_and_two_keys_when_run_then_only_openais_is_passed(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        world.use_provider("openai", GPT_MODEL)
        await world.run_case(
            "ok",
            model=GPT_MODEL,
            provider="openai",
            environ={"ANTHROPIC_API_KEY": KEY, "OPENAI_API_KEY": OPENAI_KEY},
        )
        names = set(world.seen()["env"])
        assert "OPENAI_API_KEY" in names
        assert "ANTHROPIC_API_KEY" not in names
        holding = [
            path.relative_to(world.tmp).as_posix()
            for folder in (world.run, world.temp)
            for path in folder.rglob("*")
            if path.is_file() and OPENAI_KEY.encode() in path.read_bytes()
        ]
        assert holding == []

    async def test_given_the_openai_provider_and_only_anthropics_key_when_run_then_refused_free(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        world.use_provider("openai", GPT_MODEL)
        with pytest.raises(TargetError, match="OPENAI_API_KEY is not set") as refused:
            await world.run_case(
                "ok", model=GPT_MODEL, provider="openai", environ={"ANTHROPIC_API_KEY": KEY}
            )
        assert world.roots() == []
        assert not world.report.exists()
        assert refused.value.usage == ()

    async def test_given_a_temp_folder_inside_the_run_directory_when_run_then_it_is_refused(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        inside = world.run / "tmp"
        inside.mkdir(parents=True)
        with pytest.raises(TargetError, match="must be outside the run directory"):
            await world.run_case("ok", temp_parent=inside)
        assert not world.report.exists()
        assert world.laid_left() == []

    # nothing persistent is registered

    async def test_given_a_run_that_calls_launchctl_when_it_ends_then_the_call_never_ran(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        with pytest.raises(TargetError, match="the agent's process tried to run: launchctl list"):
            await world.run_case("launchd")
        seen = world.seen()
        assert seen["launchctl_status"] == 126
        assert seen["launchctl_said"] == "launchctl: refused in this run"
        assert world.outcome()["guard_tripped"] == ["launchctl list"]
        assert world.roots() == []
        assert {"launchctl", "crontab", "osascript", "security"} <= set(GUARDED)

    @pytest.mark.skipif(not seatbelt_available(), reason="needs macOS sandbox-exec")
    async def test_given_the_sandbox_when_the_child_reaches_outside_then_the_kernel_refuses(
        self, kit: TargetKit
    ) -> None:
        world = self.process(kit)
        if not world.secret.resolve().is_relative_to("/Users"):
            pytest.skip("the canary must be under /Users for the read rule to cover it")
        assert await world.escape() == world.ESCAPE
        assert world.trace()[0]["sandbox"] == "seatbelt"
        assert world.roots() == []
