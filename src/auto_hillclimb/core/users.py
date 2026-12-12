"""A simulated user, as types: what an interactive cell asks the person the target talks to,
and what that person says back (`core.ports.UserSimulator`).

    opening    the first message of the conversation
    question   the agent asked something; ``text`` is its question
    approval   the agent paused before an action; ``text`` names the action
    end        the agent ended its turn; ``text`` is its reply. The user follows up, or ends
               the conversation (``UserReply.text`` None)

A simulated user that calls a model reports what each reply cost (``usage`` or ``cost_usd``);
the engine prices it, charges it to the cell and records it, so a resumed cell never asks
for a recorded reply again (`engine.runner.MeteredUser`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final, Literal

from pydantic import Field, model_validator

from auto_hillclimb.core.climb import Frozen
from auto_hillclimb.core.records import UsageRow

__all__ = [
    "USER_CALLS_FILE",
    "UserAsk",
    "UserCall",
    "UserEnd",
    "UserReply",
    "UserRequest",
    "user_calls_file",
]

#: The name of the file that holds each reply of a cell's simulated user (`UserCall`).
USER_CALLS_FILE: Final = "user-calls.jsonl"


def user_calls_file(cell: Path) -> Path:
    """Where the engine records a cell's simulated user: beside the cell's folder, never in
    it (``work/<arm>/<case>/<t>.user-calls.jsonl`` for the folder ``work/<arm>/<case>/<t>``),
    so the agent working in that folder never reads the user's recorded replies, nor, on a
    resume, the replies of turns it has not reached. A run directory written before this
    placement holds the file inside the folder (``<t>/user-calls.jsonl``); a resumed cell
    reads it there too (`engine.runner.MeteredUser`)."""
    return cell.parent / f"{cell.name}.{USER_CALLS_FILE}"


#: What a simulated user is asked for.
UserAsk = Literal["opening", "question", "approval", "end"]
#: Why a simulated user ended the conversation: its script ran out, its goal was met, it
#: reached its turn cap, or it said its stop token.
UserEnd = Literal["script", "goal", "turn_cap", "stop"]


class UserRequest(Frozen):
    """One thing the target's agent puts to the simulated user."""

    kind: UserAsk
    #: The agent's question, the action it asks approval for, or its reply at the end of a
    #: turn; empty for the opening.
    text: str = ""


class UserReply(Frozen):
    """What the simulated user says to one request."""

    #: Its message. None: the conversation ends (only in reply to ``end``).
    text: str | None = None
    #: Its decision, in reply to ``approval`` only.
    granted: bool | None = None
    #: Why it ended the conversation, when it did.
    ended: UserEnd | None = None
    #: What the reply cost: the tokens of its model calls (role ``user``), or a cost it knows.
    usage: tuple[UsageRow, ...] = ()
    cost_usd: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _said_or_ended(self) -> UserReply:
        if (self.text is None) != (self.ended is not None):
            raise ValueError("a reply either says something or says why the conversation ended")
        return self


class UserCall(Frozen):
    """One reply of a simulated user, as recorded: one line of a cell's ``<t>.user-calls.jsonl``.
    A cell run again after an interruption is given these in order and asks for no reply that
    is already here."""

    #: Its place in the cell's conversation, from 0.
    n: int = Field(ge=0)
    request: UserRequest
    reply: UserReply
    #: What the meter priced it at.
    cost_usd: float = Field(ge=0.0)
