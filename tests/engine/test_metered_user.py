"""`MeteredUser`: a simulated user's replies in an interactive cell are priced, charged to the
cell and recorded; a cell run again after an interruption is given the recorded replies and
asks for none of them again. And the refusal at declare of an interactive climb whose user
cannot play its cases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import UserSimulator
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, Limits, RunMode, RunOutcome, UsageRow, Variant
from auto_hillclimb.core.users import USER_CALLS_FILE, UserCall, UserReply, UserRequest
from auto_hillclimb.engine.runner import MeteredUser
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter
from auto_hillclimb.steering.workflow import run_workflow
from tests.core.test_modes import Plays
from tests.support import METER, cases_path, clock, make_climb

MODEL = "claude-sonnet-5-5"


class Counting:
    """A simulated user that numbers its replies, costs one call each, and records what it
    was told it had said."""

    def __init__(self) -> None:
        self.asked: list[UserRequest] = []
        self.heard_: list[UserReply] = []

    async def reply(self, request: UserRequest) -> UserReply:
        self.asked.append(request)
        return UserReply(
            text=f"reply {len(self.asked) + len(self.heard_)}",
            usage=(UsageRow(model=MODEL, role="user", input_tokens=1_000, output_tokens=100),),
        )

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        self.heard_.append(reply)


OPENING = UserRequest(kind="opening")
QUESTION = UserRequest(kind="question", text="Which one?")


class TestMeteredUser:
    async def test_given_replies_when_asked_then_each_is_priced_charged_and_recorded(
        self, tmp_path: Path
    ) -> None:
        record = tmp_path / "cell" / USER_CALLS_FILE
        user = MeteredUser(Counting(), PriceTableMeter(), record)
        await user.reply(OPENING)
        await user.reply(QUESTION)
        # 1,000 input at USD 2 and 100 output at USD 10 per million: USD 0.003 a reply.
        assert user.cost_usd == 0.006
        assert [row.role for row in user.usage] == ["user", "user"]
        lines = [json.loads(line) for line in record.read_text("utf-8").splitlines()]
        assert [UserCall.model_validate(line) for line in lines] == [
            UserCall(
                n=0,
                request=OPENING,
                reply=UserReply(text="reply 1", usage=user.usage[:1]),
                cost_usd=0.003,
            ),
            UserCall(
                n=1,
                request=QUESTION,
                reply=UserReply(text="reply 2", usage=user.usage[1:]),
                cost_usd=0.003,
            ),
        ]

    async def test_given_a_recorded_conversation_when_run_again_then_no_reply_is_asked_twice(
        self, tmp_path: Path
    ) -> None:
        record = tmp_path / USER_CALLS_FILE
        first = MeteredUser(Counting(), PriceTableMeter(), record)
        await first.reply(OPENING)
        inner = Counting()
        again = MeteredUser(inner, PriceTableMeter(), record)
        replayed = await again.reply(OPENING)
        fresh = await again.reply(QUESTION)
        assert replayed.text == "reply 1"
        assert fresh.text == "reply 2"
        assert inner.asked == [QUESTION]
        assert [r.text for r in inner.heard_] == ["reply 1"]
        assert (again.replayed, again.cost_usd) == (1, 0.003)
        assert len(record.read_text("utf-8").splitlines()) == 2

    async def test_given_a_record_in_the_earlier_place_when_run_again_then_it_is_read_first(
        self, tmp_path: Path
    ) -> None:
        earlier = tmp_path / "cell" / USER_CALLS_FILE
        first = MeteredUser(Counting(), PriceTableMeter(), earlier)
        await first.reply(OPENING)
        before = earlier.read_text("utf-8")
        record = tmp_path / f"cell.{USER_CALLS_FILE}"
        inner = Counting()
        again = MeteredUser(inner, PriceTableMeter(), record, earlier=earlier)
        assert (await again.reply(OPENING)).text == "reply 1"
        assert (await again.reply(QUESTION)).text == "reply 2"
        assert inner.asked == [QUESTION]
        # The earlier record is read, never written; the new reply goes to ``record``.
        assert earlier.read_text("utf-8") == before
        assert [json.loads(line)["n"] for line in record.read_text("utf-8").splitlines()] == [1]
        third = MeteredUser(Counting(), PriceTableMeter(), record, earlier=earlier)
        assert [(await third.reply(r)).text for r in (OPENING, QUESTION)] == ["reply 1", "reply 2"]
        assert third.replayed == 2

    async def test_given_a_reply_with_its_own_cost_when_asked_then_that_cost_is_charged(
        self, tmp_path: Path
    ) -> None:
        class Priced(Counting):
            async def reply(self, request: UserRequest) -> UserReply:
                return UserReply(text="ok", cost_usd=0.25)

        user = MeteredUser(Priced(), PriceTableMeter(), tmp_path / USER_CALLS_FILE)
        await user.reply(OPENING)
        assert user.cost_usd == 0.25


class Converses(Plays):
    """The spy target, saying it plays interactive and holding conversations."""

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        return await FakeTarget(self.surface()).converse(variant, case, limits, user)


class Refusing:
    """A user source that cannot play case ``c2``."""

    def refusal(self, case: Case) -> str | None:
        return "it declares no case user" if case.id == "c2" else None

    def simulator(self, case: CaseInput) -> Counting:
        return Counting()


class TestUserRefusedAtDeclare:
    async def _run(self, tmp_path: Path, users: Refusing | None) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        modes: frozenset[RunMode] = frozenset({"workflow", "interactive"})
        await run_workflow(
            climb,
            run_dir=tmp_path / "run",
            target=Converses(climb, modes),
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=FakeProposer([]),
            meter=METER,
            clock=clock,
            users=users,
        )

    async def test_given_no_simulated_user_when_an_interactive_climb_runs_then_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused) as caught:
            await self._run(tmp_path, None)
        assert str(caught.value) == (
            "the climb runs mode interactive and no simulated user 'golden' was given"
        )
        assert not FileLedger(tmp_path / "run").exists()

    async def test_given_a_case_the_user_cannot_play_when_run_then_refused_naming_it(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused) as caught:
            await self._run(tmp_path, Refusing())
        assert str(caught.value) == ("user golden cannot play case c2: it declares no case user")
        assert not FileLedger(tmp_path / "run").exists()
