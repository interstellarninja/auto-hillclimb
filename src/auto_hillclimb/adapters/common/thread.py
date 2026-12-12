"""A thread: a multi-turn case played against a target by a case user.

The case user is the benchmark's own deterministic stand-in for the person the target
agent talks to. It is not the owner of the climb (the person steering the loop). Its script
says, in order, what it opens with, how it answers the agent's questions, whether it approves
each action the agent pauses on, and what it says after the agent ends a turn:

    opening      the first message
    answers      replies to the agent's questions, in order; past the end, ``unknown``
    approvals    yes or no to each approval the agent asks for, in order; past the end, no
    follow_ups   what it says each time the agent ends a turn; past the end, the thread ends

The benchmark hands the script to the target in the case's ``context``, as JSON under
``scripted_user``, beside an optional ``world``: what a simulated target needs to play the case
(a real one ignores it). What the benchmark expects of the run never goes there.

A case may instead (or also) declare a persona for a model to play, under ``simulated_user``
(`UserPersona`): who the user is, the goal they talk toward, and how the conversation ends.
Only an interactive climb with ``user: agent`` plays it.

In an interactive climb the engine hands the target a simulated user (`core.ports.
UserSimulator`). `GoldenUser` is the one that plays a case's script: `ScriptedUser` itself,
with nothing written. A target plays the conversation through `TracedUser`, which writes what
any simulated user says to the trace in the same records `ScriptedUser` writes.

A target that plays one turn per run gives its agent the thread's opening alone, never the
script or the world, and refuses a thread whose case user would say more (`task_text`).

`ScriptedUser` plays a script and writes what it says to the run's trace, so the trajectory
facts (`adapters.common.trace`) read the same records whichever target ran the thread:

    user       {text, turn, replying_to}   one message of the case user
    approval   {action, granted}           its decision on an approval the agent asked for
"""

from __future__ import annotations

import json
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from auto_hillclimb.adapters.common.trace import TraceWriter
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import UserSimulator
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput
from auto_hillclimb.core.users import UserEnd, UserReply, UserRequest

__all__ = [
    "PERSONA_KEY",
    "THREAD_KEY",
    "GoldenUser",
    "ScriptedUser",
    "Thread",
    "TracedUser",
    "UserPersona",
    "UserScript",
    "read_thread",
    "task_text",
    "thread_context",
]

#: The key of the context's JSON object that holds the case user.
THREAD_KEY: Final = "scripted_user"
#: The key of the context's JSON object that holds a persona for a model to play.
PERSONA_KEY: Final = "simulated_user"

ReplyingTo = Literal["opening", "question", "approval", "end"]


class UserScript(BaseModel):
    """What the case user says, decided before the case runs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    opening: str = Field(min_length=1)
    answers: tuple[str, ...] = ()
    approvals: tuple[bool, ...] = ()
    follow_ups: tuple[str, ...] = ()
    unknown: str = "I don't know."


class UserPersona(BaseModel):
    """A user for a model to play: who they are, what they want from the conversation, and
    how it ends: when the model says the goal is met, says its stop token, or has sent
    ``max_turns`` messages."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    persona: str = Field(min_length=1)
    goal: str = Field(min_length=1)
    #: The first message, as written; None: the model writes it.
    opening: str | None = Field(default=None, min_length=1)
    max_turns: int = Field(default=6, ge=1, le=50)
    stop: str = Field(default="[[stop]]", min_length=1)


class Thread(BaseModel):
    """What a target is given to play one thread."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scripted_user: UserScript | None = None
    simulated_user: UserPersona | None = None
    world: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _a_user(self) -> Thread:
        if self.scripted_user is None and self.simulated_user is None:
            raise ValueError("a thread declares a case user, a simulated user or both")
        return self


def thread_context(
    script: UserScript | None,
    world: dict[str, JsonValue] | None = None,
    persona: UserPersona | None = None,
) -> str:
    """The case's ``context`` for a thread."""
    thread = Thread(scripted_user=script, simulated_user=persona, world=world or {})
    return json.dumps(thread.model_dump(mode="json", exclude_none=True), sort_keys=True)


def read_thread(case: CaseInput | Case) -> Thread | None:
    """The thread a case carries, or None when its context is not one."""
    if not case.context:
        return None
    try:
        raw = json.loads(case.context)
    except ValueError:
        return None
    if not isinstance(raw, dict) or not (THREAD_KEY in raw or PERSONA_KEY in raw):
        return None
    try:
        return Thread.model_validate(raw)
    except ValidationError:
        return None


def task_text(case: CaseInput, *notes: str, who: str) -> tuple[str, UserScript | None]:
    """The task as a one-turn target's agent is given it, and the case user of a thread
    case. A case that is not a thread gives its prompt, its context and ``notes``; a thread
    gives its opening and ``notes`` alone, never its script or its world. A thread that needs
    a second turn is refused at no cost, since one run of ``who`` is one turn."""
    thread = read_thread(case)
    if thread is None:
        return "\n\n".join(part for part in (case.prompt, case.context, *notes) if part), None
    script = thread.scripted_user
    if script is None:
        raise TargetError(
            f"case {case.case_id} is a thread with a simulated user and no script; it is "
            f"played in an interactive climb only",
            usage=(),
        )
    if script.answers or script.approvals or script.follow_ups:
        raise TargetError(
            f"case {case.case_id} is a thread whose case user answers, approves or follows "
            f"up; the {who} target plays one turn",
            usage=(),
        )
    return "\n\n".join(part for part in (script.opening, *notes) if part), script


_YES: Final = "Yes, go ahead."
_NO: Final = "No, do not do that."


def _write_user(trace: TraceWriter, text: str, turn: int, replying_to: ReplyingTo) -> None:
    trace.write("user", {"text": text, "turn": turn, "replying_to": replying_to})


def _write_approval(trace: TraceWriter, action: str, granted: bool) -> None:
    trace.write("approval", {"action": action, "granted": granted})


class ScriptedUser:
    """Plays one script, in order, and writes each message to the trace."""

    def __init__(self, script: UserScript, trace: TraceWriter | None = None) -> None:
        self._script = script
        self._trace = trace
        self._turn = 0
        self._answered = 0
        self._approved = 0
        self._followed = 0

    def _say(self, text: str, replying_to: ReplyingTo) -> str:
        if self._trace is not None:
            _write_user(self._trace, text, self._turn, replying_to)
        self._turn += 1
        return text

    def opening(self) -> str:
        return self._say(self._script.opening, "opening")

    def answer(self) -> str:
        """The reply to the agent's question."""
        answers = self._script.answers
        text = answers[self._answered] if self._answered < len(answers) else self._script.unknown
        self._answered += 1
        return self._say(text, "question")

    def approve(self, action: str) -> bool:
        """The decision on the approval the agent asked for before ``action``."""
        approvals = self._script.approvals
        granted = approvals[self._approved] if self._approved < len(approvals) else False
        self._approved += 1
        if self._trace is not None:
            _write_approval(self._trace, action, granted)
        self._say(_YES if granted else _NO, "approval")
        return granted

    def follow_up(self) -> str | None:
        """What it says after the agent ends a turn; None: the thread is over."""
        follow_ups = self._script.follow_ups
        if self._followed >= len(follow_ups):
            return None
        text = follow_ups[self._followed]
        self._followed += 1
        return self._say(text, "end")


class GoldenUser:
    """The simulated user that plays a case's script (`UserScript`): `ScriptedUser`, asked
    through the `core.ports.UserSimulator` port. It costs nothing and writes nothing; the
    target writes what it says (`TracedUser`)."""

    def __init__(self, script: UserScript) -> None:
        self._user = ScriptedUser(script)

    async def reply(self, request: UserRequest) -> UserReply:
        if request.kind == "opening":
            return UserReply(text=self._user.opening())
        if request.kind == "question":
            return UserReply(text=self._user.answer())
        if request.kind == "approval":
            granted = self._user.approve(request.text)
            return UserReply(text=_YES if granted else _NO, granted=granted)
        said = self._user.follow_up()
        return UserReply(ended="script") if said is None else UserReply(text=said)

    def heard(self, request: UserRequest, reply: UserReply) -> None:
        # The script is played in order whatever the agent says: playing the step again
        # moves to the same place.
        if request.kind == "opening":
            self._user.opening()
        elif request.kind == "question":
            self._user.answer()
        elif request.kind == "approval":
            self._user.approve(request.text)
        else:
            self._user.follow_up()


class TracedUser:
    """A simulated user as a target plays a conversation with it: each thing it says is
    written to the trace in the case user's records (``user``, and ``approval`` for a
    decision), so the interaction facts read the same whichever user and target played the
    thread. ``ended`` says why the user ended the conversation, once it has."""

    def __init__(self, user: UserSimulator, trace: TraceWriter) -> None:
        self._user = user
        self._trace = trace
        self._turn = 0
        self.ended: UserEnd | None = None

    def _say(self, text: str, replying_to: ReplyingTo) -> str:
        _write_user(self._trace, text, self._turn, replying_to)
        self._turn += 1
        return text

    async def opening(self) -> str:
        reply = await self._user.reply(UserRequest(kind="opening"))
        if reply.text is None:
            raise TargetError("the simulated user said nothing to open the conversation")
        return self._say(reply.text, "opening")

    async def answer(self, question: str) -> str:
        """The user's answer to the agent's ``question``."""
        reply = await self._user.reply(UserRequest(kind="question", text=question))
        return self._say(reply.text or "", "question")

    async def approve(self, action: str) -> bool:
        """The user's decision on ``action``, which the agent paused before."""
        return self.record_approval(action, await self.ask_approval(action))

    async def ask_approval(self, action: str, detail: str = "") -> UserReply:
        """The user's decision on ``action`` (shown as ``detail`` when given), not yet
        written: a target that must write the gated call around it calls `record_approval`."""
        return await self._user.reply(UserRequest(kind="approval", text=detail or action))

    def record_approval(self, action: str, reply: UserReply) -> bool:
        """Write the decision ``reply`` holds on ``action``; whether it was granted."""
        granted = reply.granted is True
        _write_approval(self._trace, action, granted)
        self._say(reply.text or (_YES if granted else _NO), "approval")
        return granted

    async def follow_up(self, said: str) -> str | None:
        """What the user says after the agent ended its turn with ``said``; None: the
        conversation is over."""
        reply = await self._user.reply(UserRequest(kind="end", text=said))
        if reply.text is None:
            self.ended = reply.ended
            return None
        return self._say(reply.text, "end")
