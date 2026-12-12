"""`Climb.reflect`: after an epoch is recorded, one metered call reads it and writes a reading per
arm and at most one lesson to ``lessons.jsonl``; a later proposer is shown a lesson only when
its arm was kept and the held-out set confirmed it."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.proposers.fake import FakeProposer
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import (
    PROPOSER_KEY,
    CellRef,
    Climb,
    Lesson,
    LessonRecord,
    PartReading,
    ProposerBrief,
    ProposerResult,
    ReflectBrief,
    Reflection,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.priors import priors_note
from tests.support import CITES, CONCISE, Killed, SpyProposer, make_climb, run_climb

SCRIPT = [[CITES, CONCISE]]

READINGS = (
    PartReading(arm_id="e1-a1", reading="helped", why="cites passed on c2 and c3"),
    PartReading(arm_id="e1-a2", reading="no_observed_effect"),
    PartReading(arm_id="e9-a1", reading="hurt"),
)


def lesson(
    arm_id: str = "e1-a1",
    evidence: tuple[CellRef, ...] = (CellRef(arm_id="e1-a1", case_id="c2", trial=0),),
) -> Lesson:
    return Lesson(
        arm_id=arm_id,
        cue="answers that state figures",
        lesson="ask for a source for each figure",
        evidence=evidence,
        confidence=0.7,
    )


class Reflecting(FakeProposer):
    """The fake proposer that counts its reflect calls and can die in one."""

    def __init__(self, reflections: tuple[Reflection, ...], *, die_in_reflect: bool = False):
        super().__init__(SCRIPT, reflections=reflections)
        self.reflected: list[ReflectBrief] = []
        self._die = die_in_reflect

    async def reflect(self, workcopy: Path, brief: ReflectBrief) -> Reflection:
        self.reflected.append(brief)
        if self._die:
            self._die = False
            raise Killed
        assert (workcopy / "feedback" / "epoch.md").is_file()
        assert not (workcopy / "arms").exists() or list((workcopy / "arms").iterdir()) == []
        return await super().reflect(workcopy, brief)


def _climb(tmp: Path) -> Climb:
    return make_climb(tmp, max_epochs=1).model_copy(update={"reflect": True})


class TestReflect:
    async def test_given_reflect_when_a_epoch_is_recorded_then_its_readings_and_lesson_are_kept(
        self, tmp_path: Path
    ) -> None:
        proposer = Reflecting((Reflection(readings=READINGS, lesson=lesson()),))
        terminal = await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        assert terminal.winner_id == "e1-a1"
        assert [b.arm_ids for b in proposer.reflected] == [("e1-a1", "e1-a2")]
        assert ledger.lessons() == [
            LessonRecord(
                epoch=1,
                arm_ids=("e1-a1", "e1-a2"),
                winner_id="e1-a1",
                readings=READINGS[:2],
                lesson=lesson(),
            )
        ]
        row = next(r for r in ledger.rows() if r.stage == "reflect")
        assert (row.arm_id, row.kind, row.status, row.changes) == (
            "e1-reflector",
            "proposer",
            "proposed",
            "2 part reading(s); a lesson from e1-a1",
        )
        assert [e["epoch"] for e in ledger.events() if e["event"] == "reflect"] == [1]
        assert ledger.load_state().selections[0].winner_id == "e1-a1"

    @pytest.mark.parametrize(
        ("offered", "refused"),
        [
            (
                lesson(evidence=(CellRef(arm_id="e1-a1", case_id="c2", trial=3),)),
                "its evidence names a cell that is not a recorded search cell: e1-a1 c2#3",
            ),
            (
                lesson(evidence=(CellRef(arm_id="e1-a1", case_id="h1", trial=0),)),
                "its evidence names a cell that is not a recorded search cell: e1-a1 h1#0",
            ),
            (lesson(arm_id="base"), "its arm base is not one of the epoch's arms"),
        ],
    )
    async def test_given_a_lesson_without_recorded_evidence_when_checked_then_it_is_refused(
        self, tmp_path: Path, offered: Lesson, refused: str
    ) -> None:
        proposer = Reflecting((Reflection(lesson=offered),))
        await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        (record,) = ledger.lessons()
        assert (record.lesson, record.refused) == (offered, refused)
        row = next(r for r in ledger.rows() if r.stage == "reflect")
        assert row.changes == f"0 part reading(s); lesson refused: {refused}"
        _, text = priors_note(tmp_path / "other", ledger.load_state().base_hash or "")
        assert "- kept: e1-a1: a change" in text
        assert "- lesson:" not in text

    async def test_given_reflect_off_when_the_climb_runs_then_nothing_is_reflected(
        self, tmp_path: Path
    ) -> None:
        proposer = Reflecting((Reflection(readings=READINGS, lesson=lesson()),))
        climb = make_climb(tmp_path, max_epochs=1)
        await run_climb(climb, tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        assert proposer.reflected == []
        assert not (tmp_path / "run" / "lessons.jsonl").exists()
        assert [r for r in ledger.rows() if r.stage == "reflect"] == []

    async def test_given_a_proposer_that_cannot_reflect_when_reflect_is_declared_then_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="its proposer cannot reflect"):
            await run_climb(_climb(tmp_path), tmp_path / "run", proposer=SpyProposer(SCRIPT))

    async def test_given_a_reflect_call_over_the_cap_when_settled_then_the_climb_stops(
        self, tmp_path: Path
    ) -> None:
        proposer = Reflecting((Reflection(readings=READINGS, cost_usd=5.0),))
        terminal = await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        assert terminal.kind == "stopped"
        assert terminal.reason.startswith("the spend cap was passed by the epoch 1 reflect call")
        assert FileLedger(tmp_path / "run").lessons()[0].cost_usd == 5.0


class TestReflectResume:
    async def test_given_a_climb_killed_in_reflect_when_resumed_then_it_is_asked_once_more(
        self, tmp_path: Path
    ) -> None:
        reflections = (Reflection(readings=READINGS[:1]),)
        proposer = Reflecting(reflections, die_in_reflect=True)
        with pytest.raises(Killed):
            await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        ledger = FileLedger(tmp_path / "run")
        assert ledger.lessons() == []
        await run_climb(_climb(tmp_path), tmp_path / "run", proposer=proposer)
        assert len(proposer.reflected) == 2
        assert len(ledger.lessons()) == 1
        lost = [e for e in ledger.reservations() if e.event == "lost"]
        assert [e.key for e in lost] == [(PROPOSER_KEY, "reflect-1", 0)]

    async def test_given_a_recorded_reflect_when_the_climb_resumes_then_it_is_not_asked_again(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=2).model_copy(update={"reflect": True})
        killer = _DiesInEpochTwo((Reflection(readings=READINGS[:1]),))
        with pytest.raises(Killed):
            await run_climb(climb, tmp_path / "run", proposer=killer)
        ledger = FileLedger(tmp_path / "run")
        assert len(ledger.lessons()) == 1
        await run_climb(climb, tmp_path / "run", proposer=killer)
        assert [b.epoch for b in killer.reflected] == [1, 2]
        assert [r.epoch for r in ledger.lessons()] == [1, 2]
        assert [r.arm_id for r in ledger.rows() if r.stage == "reflect"] == [
            "e1-reflector",
            "e2-reflector",
        ]


class _DiesInEpochTwo(Reflecting):
    """Dies at its first epoch 2 proposer call, after epoch 1 was reflected."""

    def __init__(self, reflections: tuple[Reflection, ...]) -> None:
        super().__init__(reflections)
        self._epochs = ((CITES, CONCISE), (CONCISE,))
        self._died = False

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        if brief.epoch == 2 and not self._died:
            self._died = True
            raise Killed
        return await super().propose(workcopy, brief, n)


class TestLessonsInPriors:
    async def test_given_a_confirmed_winner_when_a_later_climb_reads_priors_then_its_lesson_shows(
        self, tmp_path: Path
    ) -> None:
        proposer = Reflecting((Reflection(readings=READINGS, lesson=lesson()),))
        run = tmp_path / "runs" / "earlier"
        await run_climb(_climb(tmp_path), run, proposer=proposer)
        state = FileLedger(run).load_state()
        assert state.terminal is not None and state.terminal.winner_id == "e1-a1"
        assert "e1-a1" in state.held_out
        count, text = priors_note(tmp_path / "runs" / "now", state.base_hash or "")
        assert count == 1
        assert text.endswith(
            "- kept: e1-a1: a change\n"
            "- lesson: e1-a1 (confidence 0.70): when answers that state figures: "
            "ask for a source for each figure\n"
        )

    async def test_given_a_lesson_from_an_arm_not_kept_when_priors_are_read_then_it_is_not_shown(
        self, tmp_path: Path
    ) -> None:
        proposer = Reflecting(
            (
                Reflection(
                    lesson=lesson(
                        arm_id="e1-a2", evidence=(CellRef(arm_id="e1-a2", case_id="c2", trial=0),)
                    )
                ),
            )
        )
        run = tmp_path / "runs" / "earlier"
        await run_climb(_climb(tmp_path), run, proposer=proposer)
        ledger = FileLedger(run)
        assert ledger.lessons()[0].refused == ""
        _, text = priors_note(tmp_path / "runs" / "now", ledger.load_state().base_hash or "")
        assert "- lesson:" not in text
        assert "- kept: e1-a1: a change" in text
