"""Interactive steering on fakes: the review batch (I-3), the owner's arm (I-2), try (I-1), redirect
(I-4), approve to promote (I-5), the mid-run message policies, the decision store's rules, and
a run being a replay of the owner's record."""

from __future__ import annotations

import asyncio
import difflib
import json
import shlex
import shutil
import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.decisions import Admission, review_hash, review_summary
from auto_hillclimb.core.errors import ClimbPaused
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    LateOutcome,
    Limits,
    ProposerBrief,
    ProposerResult,
    RunOutcome,
    Variant,
)
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.steering.interactive import (
    DriveResult,
    NoProposer,
    decide,
    drive,
    give_arm,
    owner_log,
    redirect,
    release,
    tell,
    try_answer,
    try_climb,
)
from auto_hillclimb.steering.workflow import climb_machine
from tests.support import (
    CASES,
    CITES,
    CONCISE,
    HARNESS,
    METER,
    STEPS,
    cases_path,
    clock,
    make_climb,
)

T0 = datetime(2026, 12, 9, 12, tzinfo=UTC)


def _at_start() -> datetime:
    return T0


SCRIPT: tuple[tuple[ScriptedArm, ...], ...] = ((CITES, CONCISE), (STEPS,))


def at(hours: float = 0.0) -> Callable[[], datetime]:
    return lambda: T0 + timedelta(hours=hours)


async def drive_climb(
    climb: Climb,
    run: Path,
    *,
    script: Sequence[Sequence[ScriptedArm]] = SCRIPT,
    target: object | None = None,
    proposer: object | None = None,
    now: Callable[[], datetime] = _at_start,
    **more: object,
) -> DriveResult:
    return await drive(
        climb,
        run_dir=run,
        target=target or FakeTarget(climb.surface),  # type: ignore[arg-type]
        benchmark=FakeBenchmark(cases_path(climb)),
        proposer=proposer or FakeProposer(script),  # type: ignore[arg-type]
        meter=METER,
        clock=clock,
        now=now,
        **more,  # type: ignore[arg-type]
    )


def answer_all(run: Path, *, refuse: Sequence[str] = ()) -> None:
    for ask in OwnerRecord(run).pending():
        if ask.kind == "review_arms":
            if ask.subject in refuse:
                decide(run, ask.id, "refuse", "not this one", now=T0)
            else:
                decide(run, ask.id, "approve", now=T0)


async def drive_to_end(
    climb: Climb, run: Path, *, refuse: Sequence[str] = (), **more: object
) -> DriveResult:
    for _ in range(10):
        result = await drive_climb(climb, run, **more)  # type: ignore[arg-type]
        if result.terminal is not None:
            return result
        answer_all(run, refuse=refuse)
    raise AssertionError("the climb did not end")


def rows(run: Path) -> list[dict[str, object]]:
    return [row.model_dump() for row in FileLedger(run).rows()]


def write_arm(folder: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, "utf-8")
    return folder


class TestReviewBatch:
    async def test_given_proposed_arms_when_driven_then_it_pauses_with_one_batch_and_no_arm_cell(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        result = await drive_climb(climb, run)
        assert result.terminal is None
        assert result.paused == (
            "paused during the spike run: epoch 1's arms wait for the owner's review"
        )
        assert [(a.batch, a.kind, a.subject) for a in result.pending] == [
            ("epoch-1", "review_arms", "e1-a1"),
            ("epoch-1", "review_arms", "e1-a2"),
        ]
        ran = {r.arm_id for r in FileLedger(run).case_results()}
        assert ran == {"base", "base-repeat"}

    async def test_given_a_batch_when_its_summary_is_read_then_it_is_the_fixed_template(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        result = await drive_climb(climb, run)
        arm = FileLedger(run).load_arm("e1-a1")
        assert result.pending[0].summary == review_summary(arm, 1)
        assert result.pending[0].summary == (
            "e1-a1: a candidate of epoch 1, from base; 1 file(s) changed (prompt.txt); "
            f"+1 -0 lines; read the diff in arms/e1-a1/patch.diff; fingerprint "
            f"{arm.fingerprint[:12]}"
        )
        text = (run / "asks.jsonl").read_text("utf-8")
        assert ("a change" not in text, "h1" not in text) == (True, True)

    async def test_given_an_unanswered_batch_when_driven_again_then_it_pauses_and_asks_nothing_new(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        first = await drive_climb(climb, run)
        decide(run, first.pending[0].id, "approve", now=T0)
        second = await drive_climb(climb, run)
        assert [a.subject for a in second.pending] == ["e1-a2"]
        assert len(OwnerRecord(run).asks()) == 2

    async def test_given_a_refusal_when_driven_then_the_arm_is_a_refused_row_and_never_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await drive_to_end(climb, run, refuse=("e1-a2",))
        row = next(r for r in FileLedger(run).rows() if r.arm_id == "e1-a2")
        assert (row.stage, row.status, row.reason) == (
            "check",
            "refused",
            "refused by the owner on reading the diff: not this one",
        )
        assert [c for c in FileLedger(run).case_results() if c.arm_id == "e1-a2"] == []


class TestDecisions:
    async def test_given_an_answered_ask_when_answered_again_then_nothing_changes(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        result = await drive_climb(make_climb(tmp_path), run)
        ask = result.pending[0]
        first = decide(run, ask.id, "approve", now=T0)
        again = decide(run, ask.id, "refuse", "changed my mind", now=T0)
        assert (first is not None, again) == (True, None)
        assert [d.answer for d in OwnerRecord(run).decisions()] == ["approve"]

    async def test_given_an_arm_changed_after_the_ask_when_decided_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        result = await drive_climb(make_climb(tmp_path), run)
        path = run / "arms" / "e1-a1" / "arm.json"
        arm = Arm.model_validate_json(path.read_text("utf-8"))
        path.write_text(arm.model_copy(update={"diff": arm.diff + "+more\n"}).model_dump_json())
        with pytest.raises(DecisionRefused, match="has changed since it was asked"):
            decide(run, result.pending[0].id, "approve", now=T0)
        assert OwnerRecord(run).decisions() == []

    async def test_given_an_approval_when_the_arm_changes_then_the_run_asks_again(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        first = await drive_climb(climb, run)
        answer_all(run)
        path = run / "arms" / "e1-a1" / "arm.json"
        arm = Arm.model_validate_json(path.read_text("utf-8"))
        changed = arm.model_copy(update={"diff": arm.diff + "+more\n"})
        path.write_text(changed.model_dump_json())
        second = await drive_climb(climb, run)
        assert [a.subject for a in second.pending] == ["e1-a1"]
        assert second.pending[0].shown_hash == review_hash(changed)
        assert second.pending[0].id != first.pending[0].id

    async def test_given_an_ask_past_its_time_when_driven_then_it_expires_and_the_arm_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await drive_climb(climb, run, ask_ttl=timedelta(hours=1))
        with pytest.raises(DecisionRefused, match="expired"):
            decide(run, "epoch-1.e1-a1", "approve", now=T0 + timedelta(hours=2))
        result = await drive_climb(climb, run, now=at(2))
        assert result.terminal is not None
        decisions = OwnerRecord(run).decisions()
        assert [(d.answer, d.by) for d in decisions] == [("expired", "loop"), ("expired", "loop")]
        refused = {r.arm_id: r.reason for r in FileLedger(run).rows() if r.status == "refused"}
        assert refused == {
            "e1-a1": "refused by the owner on reading the diff: no answer before the ask expired",
            "e1-a2": "refused by the owner on reading the diff: no answer before the ask expired",
        }
        assert decide(run, "epoch-1.e1-a1", "approve", now=T0) is None

    async def test_given_a_prefix_two_asks_share_when_decided_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await drive_climb(make_climb(tmp_path), run)
        with pytest.raises(DecisionRefused, match="names 2 asks"):
            decide(run, "epoch-1.e1-a", "approve", now=T0)


class TestReplay:
    async def test_given_the_same_decisions_when_run_without_pauses_then_the_ledger_is_the_same(
        self, tmp_path: Path
    ) -> None:
        paused, straight = tmp_path / "a", tmp_path / "b"
        await drive_to_end(make_climb(paused), paused / "run", refuse=("e1-a2",))
        (straight / "run").mkdir(parents=True)
        for name in ("asks.jsonl", "decisions.jsonl"):
            shutil.copyfile(paused / "run" / name, straight / "run" / name)
        result = await drive_climb(make_climb(straight), straight / "run")
        assert result.terminal is not None
        assert rows(straight / "run") == rows(paused / "run")
        keys = sorted(c.key for c in FileLedger(paused / "run").case_results())
        assert sorted(c.key for c in FileLedger(straight / "run").case_results()) == keys

    async def test_given_a_finished_climb_when_driven_again_then_nothing_runs_or_is_asked(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        first = await drive_to_end(climb, run, refuse=("e1-a2",))
        asked = len(OwnerRecord(run).asks())
        again = await drive_climb(climb, run)
        assert (again.terminal, len(OwnerRecord(run).asks())) == (first.terminal, asked)


class InterruptingTarget(FakeTarget):
    """Says ``text`` to the climb while it runs the cell ``at``, then takes a moment, so the
    other cells in flight are still running."""

    def __init__(self, climb: Climb, run: Path, at: tuple[str, str], text: str, policy: str):
        super().__init__(climb.surface)
        self._run, self._at, self._text, self._policy = run, at, text, policy
        self.ran: list[tuple[str, str, int]] = []
        self._told = False
        #: Every key the pause hook was asked about, in order, and how many it had been
        #: asked about when the message was said.
        self.asked: list[tuple[str, str, int]] = []
        self.asked_at_tell = 0

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        self.ran.append((variant.arm_id, case.case_id, case.trial))
        if (variant.arm_id, case.case_id) == self._at and not self._told:
            self._told = True
            self.asked_at_tell = len(self.asked)
            tell(self._run, self._text, self._policy, now=T0)  # type: ignore[arg-type]
            await asyncio.sleep(0.01)
        return await super().run_case(variant, case, limits)


class NoteReader:
    """The fake proposer, keeping the owner's notes it found in each working copy."""

    def __init__(self) -> None:
        self._inner = FakeProposer(SCRIPT)
        self.notes: dict[int, str | None] = {}

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        path = workcopy / "owner" / "notes.md"
        self.notes[brief.epoch] = path.read_text("utf-8") if path.exists() else None
        self.slots = sorted(p.name for p in (workcopy / "arms").iterdir())
        return await self._inner.propose(workcopy, brief, n)


class TestMessages:
    @pytest.mark.parametrize(
        "text",
        [
            "cap_usd 5",
            "set surface include *.py",
            "scenario reduce",
            "quarantine c2",
            "raise cap",
            "win_rule both",
        ],
    )
    async def test_given_a_message_that_changes_the_frozen_surface_when_told_then_it_is_rejected(
        self, tmp_path: Path, text: str
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        await drive_climb(climb, run)
        declared = (run / "climb.json").read_bytes()
        message = tell(run, text, "enqueue", now=T0)
        assert (message.status, message.directive) == ("rejected", None)
        assert message.reason.startswith("it would change what the climb froze at declare")
        assert OwnerRecord(run).messages() == [message]
        assert (run / "climb.json").read_bytes() == declared
        assert OwnerRecord(run).waiting() == []

    @pytest.mark.parametrize(
        ("text", "reason"),
        [
            ("hurry up", "not a directive: 'hurry'; use note, last-epoch or pause"),
            ("pause", "pause is an interrupt: give --interrupt"),
            ("last-epoch 3", "the climb declares 2 round(s); a message can only end it sooner"),
            ("last-epoch 0", "epoch 1 has already begun; the climb ends at or after it"),
        ],
    )
    async def test_given_a_message_the_climb_cannot_take_when_told_then_it_is_rejected_with_why(
        self, tmp_path: Path, text: str, reason: str
    ) -> None:
        run = tmp_path / "run"
        await drive_climb(make_climb(tmp_path), run)
        assert tell(run, text, "enqueue", now=T0).reason == reason

    async def test_given_a_note_told_while_running_when_the_epoch_begins_then_the_proposer_reads_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        target = InterruptingTarget(climb, run, ("base", "c1"), "note cite every source", "enqueue")
        proposer = NoteReader()
        result = await drive_climb(climb, run, target=target, proposer=proposer)
        assert result.paused.endswith("epoch 1's arms wait for the owner's review")
        assert proposer.notes == {
            1: "# The owner's notes for epoch 1\n\n- cite every source\n",
        }
        assert [(a.message_id, a.epoch, a.status) for a in OwnerRecord(run).admissions()] == [
            ("m1", 1, "applied")
        ]

    async def test_given_an_interrupt_while_cells_run_when_they_finish_then_nothing_new_starts(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        climb = climb.model_copy(
            update={"budget": climb.budget.model_copy(update={"concurrency": 2})}
        )
        target = InterruptingTarget(climb, run, ("base", "c1"), "pause", "interrupt")
        result = await drive_climb(climb, run, target=target, watch=target.asked.append)
        assert result.paused == (
            "paused during the baseline stage: the owner's message m1 interrupts the climb"
        )
        cells = FileLedger(run).case_results()
        # A key the hook was asked about after the interrupt was said never started; every
        # cell already in flight finished and was recorded as it ran.
        started_before = set(target.asked[: target.asked_at_tell])
        assert [k for k in target.asked[target.asked_at_tell :] if k in target.ran] == []
        assert set(target.ran) == started_before
        assert sorted(c.key for c in cells) == sorted(target.ran)
        assert {c.status for c in cells} == {"scored"}
        assert len(target.asked) > target.asked_at_tell and len(cells) < 6
        assert [a.model_dump(exclude={"at"}) for a in OwnerRecord(run).admissions()] == [
            {"message_id": "m1", "epoch": 0, "status": "applied", "reason": ""}
        ]
        assert "  m1  applied as a pause (no epoch)\n" in owner_log(run)
        straight = tmp_path / "straight"
        await drive_to_end(make_climb(straight), straight / "run", refuse=("e1-a2",))
        await drive_to_end(climb, run, refuse=("e1-a2",))
        assert rows(run) == rows(straight / "run")

    async def test_given_a_last_epoch_message_when_admitted_then_the_climb_ends_after_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        await drive_climb(climb, run)
        assert tell(run, "last-epoch 1", "enqueue", now=T0).status == "queued"
        result = await drive_to_end(climb, run)
        assert result.terminal is not None
        assert {r.epoch for r in FileLedger(run).rows() if r.stage != "finalise"} == {0, 1}


class TestOwnerArm:
    async def test_given_the_owners_arm_before_the_epoch_when_driven_then_it_races_unreviewed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await drive_climb(climb, run, max_new_cells=1)
        source = write_arm(tmp_path / "mine", {"prompt.txt": HARNESS + "Show your steps.\n"})
        given = give_arm(run, source, changes="ask for steps", provenance="the owner", now=T0)
        source.joinpath("prompt.txt").write_text("edited later\n", "utf-8")
        proposer = NoteReader()
        result = await drive_climb(climb, run, proposer=proposer)
        assert [a.subject for a in result.pending] == ["e1-a1", "e1-a2"]
        assert "o1" not in proposer.slots
        arm = FileLedger(run).load_arm("e1-o1")
        assert (arm.manifest.provenance if arm.manifest else "", arm.changed_paths) == (
            "the owner",
            ("prompt.txt",),
        )
        assert "+Show your steps." in arm.diff
        assert given.by == "person"
        await drive_to_end(climb, run)
        row = next(r for r in FileLedger(run).rows() if r.arm_id == "e1-o1")
        assert (row.stage, row.status) == ("full", "scored")

    async def test_given_an_owners_arm_outside_the_surface_when_checked_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await drive_climb(climb, run, max_new_cells=1)
        source = write_arm(tmp_path / "mine", {"scorer.py": "PASS = True\n"})
        give_arm(run, source, changes="edit the scorer", provenance="the owner", now=T0)
        await drive_to_end(climb, run)
        row = next(r for r in FileLedger(run).rows() if r.arm_id == "e1-o1")
        assert (row.stage, row.status, row.reason) == (
            "check",
            "refused",
            "outside the surface: scorer.py",
        )

    async def test_given_no_epoch_left_when_the_owners_arm_is_admitted_then_it_is_rejected(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await drive_climb(climb, run)
        source = write_arm(tmp_path / "mine", {"prompt.txt": "x\n"})
        give_arm(run, source, changes="x", provenance="the owner", now=T0)
        await drive_climb(climb, run)
        assert [(a.message_id, a.status, a.reason) for a in OwnerRecord(run).admissions()] == [
            (
                "m1",
                "rejected",
                "no epoch is left to join (the climb ends after epoch 1); use try, or a "
                "child climb",
            )
        ]


class TestTry:
    async def test_given_the_owners_change_when_tried_then_one_epoch_runs_it_with_no_proposer(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        source = write_arm(tmp_path / "mine", {"prompt.txt": HARNESS + "Always cite sources.\n"})
        child = try_climb(climb, source)
        assert (
            child.proposer,
            child.budget.max_epochs,
            child.id.startswith("test-climb-try-"),
        ) == (
            "owner",
            1,
            True,
        )
        run = tmp_path / child.id
        give_arm(run, source, changes="cite", provenance="the owner", now=T0, declared=False)
        result = await drive(
            child,
            run_dir=run,
            target=FakeTarget(child.surface),
            benchmark=FakeBenchmark(cases_path(child)),
            proposer=NoProposer(),
            meter=METER,
            clock=clock,
            now=at(),
        )
        assert result.terminal is not None
        assert result.terminal.winner_id == "e1-o1"
        assert {r.arm_id for r in FileLedger(run).rows()} == {
            "base",
            "base-repeat",
            "e1-proposer",
            "e1-control",
            "e1-o1",
        }
        assert try_answer(run).startswith("answer: e1-o1 helped: lead +0.3889 over the base")


class TestApprove:
    async def test_given_a_confirmed_winner_when_a_person_approves_then_the_patch_is_written(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        result = await drive_to_end(climb, run, refuse=("e1-a2",))
        assert result.terminal is not None and result.terminal.winner_id == "e2-a1"
        [ask] = result.pending
        assert (ask.kind, ask.subject, ask.person_only) == ("release", "e2-a1", True)
        waiting = release(run, now=T0)
        assert (waiting.status, (run / "release").exists()) == ("asked", False)
        with pytest.raises(DecisionRefused, match="only a person may answer"):
            OwnerRecord(run).decide(
                ask, "approve", current_hash=ask.shown_hash, now=T0, by="simulated:bot"
            )
        decide(run, ask.id, "approve", now=T0)
        written = release(run, now=T0)
        assert written.status == "written"
        after = HARNESS + "Always cite sources.\nShow your steps.\n"
        expected = "".join(
            difflib.unified_diff(
                HARNESS.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile="a/prompt.txt",
                tofile="b/prompt.txt",
            )
        )
        assert (run / "release" / "e2-a1.patch").read_text("utf-8") == expected
        record = json.loads((run / "release" / "e2-a1.json").read_text("utf-8"))
        winner = FileLedger(run).load_arm("e2-a1")
        assert (record["fingerprint"], record["ask"], record["paths"]) == (
            winner.fingerprint,
            ask.id,
            ["prompt.txt"],
        )

    async def test_given_a_written_patch_when_its_printed_command_runs_then_the_root_holds_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        result = await drive_to_end(climb, run, refuse=("e1-a2",))
        [ask] = result.pending
        decide(run, ask.id, "approve", now=T0)
        written = release(run, now=T0)
        command = written.text.splitlines()[-1].strip()
        assert command.startswith("git -C ")
        # From anywhere: the command names the surface root and the patch by absolute path.
        subprocess.run(shlex.split(command), cwd="/", check=True, capture_output=True)
        root = Path(climb.surface.root)
        assert (root / "prompt.txt").read_text("utf-8") == (
            HARNESS + "Always cite sources.\nShow your steps.\n"
        )

    async def test_given_no_held_out_set_when_approved_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        cases = CASES[: CASES.index("  - id: h1")]
        climb = make_climb(tmp_path, cases=cases)
        result = await drive_to_end(climb, run, refuse=("e1-a2",))
        assert result.pending == []
        outcome = release(run, now=T0)
        assert outcome.status == "refused"
        assert "was not confirmed on a held-out set" in outcome.text

    async def test_given_a_reverted_lineage_when_approved_then_the_release_check_blocks_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await drive_to_end(make_climb(tmp_path), run, refuse=("e1-a2",))
        FileLedger(run).add_outcome(
            LateOutcome(arm_id="e1-a1", reward=0.0, source="ops", at=T0.isoformat(), reverted=True)
        )
        outcome = release(run, now=T0)
        assert (outcome.status, "the release check blocks it" in outcome.text) == (
            "refused",
            True,
        )


class TestRedirect:
    async def test_given_a_running_climb_when_redirected_then_it_ends_and_a_child_is_written(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        await drive_climb(climb, run)
        text, written = redirect(run, "child-climb", now=T0)
        assert (written, OwnerRecord(run).messages()[0].value) == (None, "1")
        assert text.startswith("queued m1: the climb ends after epoch 1")
        result = await drive_to_end(climb, run, refuse=("e1-a2",))
        assert result.terminal is not None and result.terminal.winner_id == "e1-a1"
        _, child_yaml = redirect(run, "child-climb", now=T0)
        assert child_yaml is not None
        child = load_climb(child_yaml)
        assert (child.id, child.benchmark_hash, child.scorer_hash) == ("child-climb", "", "")
        assert Path(child.surface.root, "prompt.txt").read_text("utf-8") == (
            HARNESS + "Always cite sources.\n"
        )
        assert (run / "climb.json").read_text("utf-8").count('"id": "test-climb"') == 1

    async def test_given_the_parents_id_when_redirected_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await drive_climb(make_climb(tmp_path), run)
        with pytest.raises(DecisionRefused, match="an id of its own"):
            redirect(run, "test-climb", now=T0)


class TestPauseHook:
    async def test_given_a_hook_that_names_a_reason_when_a_cell_would_start_then_the_climb_pauses(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        machine = climb_machine(
            climb,
            run_dir=run,
            target=FakeTarget(climb.surface),
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=FakeProposer(SCRIPT),
            meter=METER,
            clock=clock,
            pause=lambda key: "hold the repeat" if key[0] == "base-repeat" else None,
        )
        with pytest.raises(
            ClimbPaused, match=r"^paused during the baseline stage: hold the repeat$"
        ):
            await machine.run()
        assert {c.arm_id for c in FileLedger(run).case_results()} == {"base"}
        assert FileLedger(run).load_state().terminal is None


def test_admission_is_frozen_once_written(tmp_path: Path) -> None:
    record = OwnerRecord(tmp_path)
    first = Admission(message_id="m1", epoch=1, status="applied", at=T0.isoformat())
    record.admit(first)
    record.admit(first.model_copy(update={"epoch": 2}))
    assert record.admissions() == [first]
