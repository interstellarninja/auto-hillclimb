"""The owner's record in a run directory: asks, decisions, messages and their admissions.
Every file is append-only; nothing here is ever rewritten.

<run>/asks.jsonl            one `Ask` per line; an ask with an id already there is not added
<run>/decisions.jsonl       one `Decision` per line; the first for an ask is the one that counts
<run>/messages.jsonl        one `Message` per line, queued or rejected
<run>/admissions.jsonl      one `Admission` per line: when a queued message took effect
<run>/invalid-answers.jsonl one `InvalidAnswer` per line: a simulated owner's answer the audit
                            refused; never a decision
<run>/owner-calls.jsonl     one `OwnerCall` per line: a simulated owner's turn that called a
                            model, with what it cost; given again, not asked, on resume
<run>/owner/arms/<id>/      the owner's arm a message brought: tree/ and manifest.json, copied
                            when it was given, so a later edit of the source changes nothing
<run>/release/<arm>.patch   the approved winner's change against the base, for a person to apply
<run>/release/<arm>.json    what the patch was approved on: the ask, the fingerprint, the hashes
<run>/redirect/<id>/        a child climb's declaration and the surface it starts from

A decision is refused, and nothing is written, when the ask is unknown, already answered,
expired, or when what it showed no longer hashes the same.
"""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from auto_hillclimb.core.decisions import (
    PERSON,
    Admission,
    Answer,
    Ask,
    Decision,
    InvalidAnswer,
    Message,
    OwnerCall,
)
from auto_hillclimb.core.errors import AutoHillclimbError
from auto_hillclimb.core.legacy import either_file
from auto_hillclimb.services.ledger import append_line, line, whole_lines

__all__ = ["DecisionRefused", "OwnerRecord", "copy_tree", "iso"]

M = TypeVar("M", bound=BaseModel)


class DecisionRefused(AutoHillclimbError):
    """An answer, a message or an owner's arm the record does not take. Nothing is written
    but the rejected message itself."""


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def copy_tree(source: Path, dest: Path) -> None:
    """Copy ``source`` over ``dest`` file by file; a symlink is copied as a symlink, so the
    arm check sees it and refuses the arm. A file already at ``dest`` is replaced."""
    for folder, dirnames, filenames in os.walk(source, followlinks=False):
        here = Path(folder)
        rel = here.relative_to(source)
        (dest / rel).mkdir(parents=True, exist_ok=True)
        for name in [*dirnames, *filenames]:
            path, target = here / name, dest / rel / name
            if path.is_symlink():
                if target.is_symlink() or target.is_file():
                    target.unlink()
                target.symlink_to(os.readlink(path))
            elif path.is_file():
                if target.is_symlink():
                    target.unlink()
                shutil.copyfile(path, target)


class OwnerRecord:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _read(self, name: str, model: type[M]) -> list[M]:
        path = self.root / name
        if not path.exists():
            return []
        return [model.model_validate_json(line) for line in whole_lines(path)]

    # Asks and decisions.

    def asks(self) -> list[Ask]:
        return self._read("asks.jsonl", Ask)

    def decisions(self) -> list[Decision]:
        return self._read("decisions.jsonl", Decision)

    def ask(self, ask: Ask) -> bool:
        """Add ``ask`` unless one with its id is there. True when it was added."""
        if any(a.id == ask.id for a in self.asks()):
            return False
        append_line(self.root / "asks.jsonl", ask.model_dump_json())
        return True

    def decision(self, ask_id: str) -> Decision | None:
        """The answer that counts: the first one recorded."""
        return next((d for d in self.decisions() if d.ask_id == ask_id), None)

    def pending(self) -> list[Ask]:
        """Asks with no answer yet, in the order asked."""
        answered = {d.ask_id for d in self.decisions()}
        return [a for a in self.asks() if a.id not in answered]

    def find(self, given: str) -> Ask:
        """The ask named by its id, or by a prefix only one ask has."""
        asks = self.asks()
        exact = [a for a in asks if a.id == given]
        if exact:
            return exact[0]
        matches = [a for a in asks if a.id.startswith(given)]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise DecisionRefused(f"no ask {given!r} in {self.root}")
        raise DecisionRefused(
            f"{given!r} names {len(matches)} asks: {', '.join(a.id for a in matches)}"
        )

    def decide(
        self,
        ask: Ask,
        answer: Answer,
        *,
        current_hash: str,
        reason: str = "",
        now: datetime,
        by: str = PERSON,
        request_id: str | None = None,
    ) -> Decision | None:
        """Record the answer to ``ask``. None, with nothing written, when it was already
        answered: a second decision is a no-op. Refused when the ask has expired or what it
        showed has changed since (``current_hash``)."""
        if not self.check_decision(
            ask, answer, current_hash=current_hash, reason=reason, now=now, by=by
        ):
            return None
        made = Decision(
            ask_id=ask.id,
            shown_hash=ask.shown_hash,
            answer=answer,
            reason=reason.strip(),
            at=iso(now),
            by=by,
            request_id=request_id,
        )
        append_line(self.root / "decisions.jsonl", line(made))
        return made

    def check_decision(
        self,
        ask: Ask,
        answer: Answer,
        *,
        current_hash: str,
        reason: str = "",
        now: datetime,
        by: str = PERSON,
    ) -> bool:
        """What `decide` would do, with nothing written: False when ``ask`` was already
        answered; raises `DecisionRefused` when it would be refused."""
        if self.decision(ask.id) is not None:
            return False
        if answer == "expired":
            raise DecisionRefused("only the loop records an ask as expired")
        if ask.person_only and by != PERSON:
            raise DecisionRefused(f"only a person may answer {ask.id}, not {by}")
        if answer == "refuse" and not reason.strip():
            raise DecisionRefused("a refusal needs a reason")
        if ask.expires_at is not None and now >= datetime.fromisoformat(ask.expires_at):
            raise DecisionRefused(f"the ask {ask.id} expired at {ask.expires_at}")
        if current_hash != ask.shown_hash:
            raise DecisionRefused(
                f"what the ask {ask.id} showed has changed since it was asked: it hashes to "
                f"{current_hash[:12]} now, {ask.shown_hash[:12]} then; it must be asked again"
            )
        return True

    def expire(self, now: datetime) -> list[Decision]:
        """Record ``expired`` for every unanswered ask whose time is up, once each."""
        made: list[Decision] = []
        for ask in self.pending():
            if ask.expires_at is not None and now >= datetime.fromisoformat(ask.expires_at):
                decision = Decision(
                    ask_id=ask.id,
                    shown_hash=ask.shown_hash,
                    answer="expired",
                    reason="no answer before the ask expired",
                    at=iso(now),
                    by="loop",
                )
                append_line(self.root / "decisions.jsonl", line(decision))
                made.append(decision)
        return made

    # Messages and admissions.

    def messages(self) -> list[Message]:
        return self._read("messages.jsonl", Message)

    def admissions(self) -> list[Admission]:
        return self._read(either_file(self.root, "admissions.jsonl").name, Admission)

    def next_message_id(self) -> str:
        return f"m{len(self.messages()) + 1}"

    def tell(self, message: Message) -> Message:
        append_line(self.root / "messages.jsonl", line(message))
        return message

    def by_request(self, request_id: str) -> tuple[list[Message], list[Decision]]:
        """The messages and decisions an operator's ``--request-id`` already wrote."""
        return (
            [m for m in self.messages() if m.request_id == request_id],
            [d for d in self.decisions() if d.request_id == request_id],
        )

    def waiting(self) -> list[Message]:
        """Queued messages that have not taken effect yet, in the order given."""
        admitted = {a.message_id for a in self.admissions()}
        return [m for m in self.messages() if m.status == "queued" and m.id not in admitted]

    def admit(self, admission: Admission) -> None:
        if any(a.message_id == admission.message_id for a in self.admissions()):
            return
        append_line(either_file(self.root, "admissions.jsonl"), admission.model_dump_json())

    def invalid(self) -> list[InvalidAnswer]:
        return self._read("invalid-answers.jsonl", InvalidAnswer)

    def record_invalid(self, entry: InvalidAnswer) -> None:
        append_line(self.root / "invalid-answers.jsonl", entry.model_dump_json())

    # A simulated owner's metered turns.

    def owner_calls(self) -> list[OwnerCall]:
        return self._read("owner-calls.jsonl", OwnerCall)

    def record_owner_call(self, call: OwnerCall) -> None:
        append_line(self.root / "owner-calls.jsonl", call.model_dump_json())

    def owner_arm_dir(self, message_id: str) -> Path:
        return self.root / "owner" / "arms" / message_id
