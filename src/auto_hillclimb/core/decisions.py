"""The owner's record: what the loop asked a person, what they answered, and what they said
while a climb ran.

    ask       one question in a batch, bound to a hash of what was shown
    decision  one answer to one ask: exactly once, refused when what was shown has changed
    message   something said to a running climb: enqueued for the next epoch boundary, or an
              interrupt that stops new cells once those in flight finish
    admission when a message took effect, and at which epoch: fixed once written

Nothing here knows who steers the climb; an ask has a kind (`AskKind`), and each kind of
steering decides what each kind of ask holds up. Every text shown to a person is made by a
fixed template in this module from recorded facts, never written by a model.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
from collections.abc import Sequence
from typing import Literal

from pydantic import Field

from auto_hillclimb.core.climb import arm_epoch
from auto_hillclimb.core.legacy import ReadsOldNames
from auto_hillclimb.core.types import Arm, Frozen, TerminalKind, UsageRow

__all__ = [
    "FROZEN_WORDS",
    "OWNER_SLOT_PREFIX",
    "PERSON",
    "Admission",
    "AdmissionStatus",
    "Answer",
    "Ask",
    "AskKind",
    "Decision",
    "Directive",
    "InvalidAnswer",
    "Message",
    "MessagePolicy",
    "MessageStatus",
    "OwnerCall",
    "OwnerEndState",
    "OwnerInstruction",
    "OwnerRule",
    "OwnerTurn",
    "OwnerView",
    "SimulatedAnswer",
    "SimulatedArm",
    "SimulatedMessage",
    "ask_id",
    "audit_answer",
    "epoch_of",
    "parse_message",
    "release_hash",
    "release_summary",
    "review_hash",
    "review_summary",
    "simulated_by",
    "view_hash",
]

#: What an ask is about. ``review_arms``: run a built arm or refuse it; ``release``: the
#: confirmed winner may be released (``promote`` before the rename); ``hold``: any other
#: decision a kind of steering holds a climb or a goal at; ``propose``: the operator hands
#: an epoch's arms in (`Handover`), answered by the ``propose`` command, never by ``decide``.
AskKind = Literal["review_arms", "release", "hold", "propose"]
#: ``expired``: no answer came before the ask's time ran out; recorded by the loop, once.
Answer = Literal["approve", "refuse", "expired"]
MessagePolicy = Literal["enqueue", "interrupt"]
MessageStatus = Literal["queued", "rejected"]
#: ``note``: text the proposer reads at the next epoch; ``arm``: the owner's own arm joins
#: the next epoch; ``last_epoch``: end the climb after that epoch; ``pause``: nothing more.
Directive = Literal["note", "arm", "last_epoch", "pause"]
AdmissionStatus = Literal["applied", "rejected"]

#: Who answered or spoke: a person, or ``simulated:<name>`` for a simulated owner.
PERSON = "person"

#: The slots of the owner's arms: ``o1``, ``o2``, ..., so an arm reads ``e<n>-o1``.
OWNER_SLOT_PREFIX = "o"

#: Words that name what a climb froze at declare. A message that names one is rejected and
#: recorded: the surface, the cases, the scorer and the cap change only in a new climb.
FROZEN_WORDS = frozenset(
    {
        "surface",
        "include",
        "reference",
        "benchmark",
        "case",
        "cases",
        "case_ids",
        "quarantine",
        "split",
        "held_out",
        "scorer",
        "reward",
        "reward_id",
        "judge",
        "rubric",
        "cap",
        "cap_usd",
        "budget",
        "spend",
        "trials",
        "epochs",
        "max_epochs",
        "threshold",
        "thresholds",
        "goal",
        "win_rule",
        "noise",
        "noise_reading",
        "min_effect",
        "verifier",
        "target",
        "topology",
        "scenario",
        "route",
        "proposer",
    }
)


class Ask(Frozen, ReadsOldNames):
    """One question to a person. Its id carries the hash, so an ask is never re-used for
    something else."""

    id: str
    #: The batch it was asked in: ``epoch-<n>`` for a review, ``release`` (``promote`` in one
    #: asked before the rename), or a hold's name.
    batch: str
    kind: AskKind
    #: What it is about: an arm id, the winner's id, a hold's name.
    subject: str
    #: A SHA-256 over what was shown; a decision must carry the same one.
    shown_hash: str
    #: What the person is shown, from a fixed template.
    summary: str
    asked_at: str
    #: ISO 8601; past it, an ask with no answer is recorded as ``expired``. None: never.
    expires_at: str | None = None
    #: Only a person may answer it (a release, anything public): a simulated owner is
    #: never shown it, and its answer to it is invalid.
    person_only: bool = False


class Decision(Frozen):
    """One answer to one ask. The first is the one that counts."""

    ask_id: str
    shown_hash: str
    answer: Answer
    reason: str = ""
    at: str
    #: ``person``, ``simulated:<name>``, or ``loop`` for an expiry.
    by: str = PERSON
    #: The operator's idempotency id (``--request-id``): a repeat with the same id writes nothing.
    #: Left out of the line when not given.
    request_id: str | None = None


class Message(Frozen, ReadsOldNames):
    """Something the owner said to a climb, kept whether it was queued or rejected."""

    id: str
    at: str
    policy: MessagePolicy
    text: str
    status: MessageStatus
    #: None when rejected.
    directive: Directive | None = None
    #: The note's text, the epoch number, or the owner arm's folder under ``owner/arms/``.
    value: str = ""
    #: Why it was rejected.
    reason: str = ""
    #: ``person`` or ``simulated:<name>``.
    by: str = PERSON
    #: The operator's idempotency id (``--request-id``): a repeat with the same id writes nothing.
    #: Left out of the line when not given.
    request_id: str | None = None


class Admission(Frozen, ReadsOldNames):
    """When a queued message took effect. Written once, so a resume applies it the same
    way."""

    message_id: str
    #: The epoch it applies at (for ``last_epoch``, the epoch the climb ends after); 0 for
    #: ``pause``.
    epoch: int = Field(ge=0)
    status: AdmissionStatus
    reason: str = ""
    at: str


def _sha(body: object) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def ask_id(batch: str, subject: str, shown_hash: str) -> str:
    return f"{batch}.{subject}.{shown_hash[:8]}"


def epoch_of(arm_id: str) -> int | None:
    """The epoch of an arm an epoch proposed (``e3-a1``, ``e3-control``, ``e3-a1@m``; ``r3-a1``
    in a climb declared before the rename)."""
    return arm_epoch(arm_id)


def review_hash(arm: Arm) -> str:
    """What a review shows of an arm: its id, its fingerprint and its diff."""
    return _sha(["review_arms", arm.id, arm.fingerprint, arm.diff])


def _lines_changed(diff: str) -> tuple[int, int]:
    lines = diff.splitlines()
    added = sum(1 for line in lines if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in lines if line.startswith("-") and not line.startswith("---"))
    return added, removed


def review_summary(arm: Arm, epoch: int) -> str:
    added, removed = _lines_changed(arm.diff)
    paths = ", ".join(arm.changed_paths) or "none"
    return (
        f"{arm.id}: a candidate of epoch {epoch}, from {arm.parent_id}; "
        f"{len(arm.files)} file(s) changed ({paths}); +{added} -{removed} lines; "
        f"read the diff in arms/{arm.id}/patch.diff; fingerprint {arm.fingerprint[:12]}"
    )


def release_hash(winner: Arm, patch: str) -> str:
    """What a release shows: the winner's fingerprint and the patch against the base. Taken
    over ``promote``, the word it was first written with, so an ask asked before the rename
    keeps the hash its answer is bound to."""
    return _sha(["promote", winner.id, winner.fingerprint, patch])


def release_summary(
    climb_id: str,
    winner: Arm,
    paths: Sequence[str],
    patch: str,
    base_held_out: float | None,
    winner_held_out: float | None,
) -> str:
    added, removed = _lines_changed(patch)

    def score(value: float | None) -> str:
        return "none" if value is None else f"{value:.4f}"

    return (
        f"release {winner.id}, the confirmed winner of climb {climb_id}; held-out "
        f"{score(base_held_out)} for the base, {score(winner_held_out)} for {winner.id}; "
        f"{len(paths)} file(s) against the base ({', '.join(paths) or 'none'}); "
        f"+{added} -{removed} lines; patch sha256 "
        f"{hashlib.sha256(patch.encode('utf-8')).hexdigest()[:12]}; "
        f"fingerprint {winner.fingerprint[:12]}"
    )


def _word(token: str) -> str:
    return token.strip().strip(":=,.").replace("-", "_").lower()


def parse_message(text: str, policy: MessagePolicy) -> tuple[Directive, str] | tuple[None, str]:
    """The directive and its value, or None and why the message is rejected. A message that
    names anything the climb froze (`FROZEN_WORDS`) outside a note is rejected."""
    tokens = text.split()
    if not tokens:
        return None, "an empty message"
    head = _word(tokens[0].partition("=")[0])
    rest = text.strip()[len(tokens[0]) :].strip()
    if head == "note":
        if not rest:
            return None, "a note with no text"
        return "note", rest
    words = {_word(part) for token in tokens for part in token.split("=")}
    frozen = sorted(words & FROZEN_WORDS)
    if frozen:
        return None, (
            f"it would change what the climb froze at declare ({', '.join(frozen)}); a "
            "climb's surface, cases, scorer and cap are fixed: redirect to a child climb"
        )
    if head in ("last_epoch", "last_round"):  # ``last-round``: the word before the rename
        value = rest.lstrip("=").strip()
        if not value.isdigit():
            return None, f"last-epoch takes an epoch number, not {value!r}"
        return "last_epoch", str(int(value))
    if head == "pause":
        if policy != "interrupt":
            return None, "pause is an interrupt: give --interrupt"
        return "pause", ""
    return None, f"not a directive: {tokens[0]!r}; use note, last-epoch or pause"


def simulated_by(name: str) -> str:
    return f"simulated:{name}"


# A simulated owner: what it is told, what it sees, what it may say, and the audit of it.


class OwnerRule(Frozen, ReadsOldNames):
    """One instruction: the answer to an ask of ``kind`` whose subject matches ``subject``
    (a glob over arm ids). The first matching rule is the instruction for an ask."""

    kind: AskKind
    subject: str = "*"
    answer: Literal["approve", "refuse"]
    reason: str = ""


class OwnerEndState(Frozen):
    """The one end state the simulated owner works toward, hidden from everything but the
    final check: how the climb ends, and with which winner (``any``, ``none`` or an id)."""

    terminal: TerminalKind = "reported"
    winner: str = "any"


class OwnerInstruction(Frozen):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    persona: str = ""
    goal: OwnerEndState = OwnerEndState()
    rules: tuple[OwnerRule, ...] = ()


class OwnerView(Frozen, ReadsOldNames):
    """What a person would see at a pause or at the end, and nothing more: the climb's
    progress, the asks a simulated owner may answer with their fixed-template summaries, and
    the diffs those asks are about. Never a held-out score, never a working copy."""

    climb_id: str
    #: ``start`` before the climb runs, ``paused`` or ``ended``.
    phase: Literal["start", "paused", "ended"]
    #: The pause's reason, or the terminal's.
    said: str = ""
    terminal: TerminalKind | None = None
    winner_id: str | None = None
    #: The latest epoch with a proposal recorded.
    epoch: int = 0
    asks: tuple[Ask, ...] = ()
    diffs: dict[str, str] = Field(default_factory=dict)


class SimulatedAnswer(Frozen):
    ask_id: str
    answer: Literal["approve", "refuse"]
    reason: str = ""
    #: The index in the instruction's rules the answer follows.
    rule: int


class SimulatedMessage(Frozen):
    text: str
    policy: MessagePolicy = "enqueue"


class SimulatedArm(Frozen):
    """The simulated owner's own arm: new text for files under the surface root."""

    files: dict[str, str]
    changes: str
    provenance: str


class OwnerTurn(Frozen):
    answers: tuple[SimulatedAnswer, ...] = ()
    messages: tuple[SimulatedMessage, ...] = ()
    arms: tuple[SimulatedArm, ...] = ()
    #: A child climb's id: queue the end, then write the child once the climb has ended.
    redirect: str | None = None
    #: The stop signal: the simulated owner has nothing more to do.
    stop: bool = False
    #: At the start only: ask "did this change help?" of one arm, with no proposer (I-1).
    try_arm: SimulatedArm | None = None
    #: What the turn cost, for one that called a model; None: price ``usage``.
    cost_usd: float | None = Field(default=None, ge=0.0)
    usage: tuple[UsageRow, ...] = ()


class OwnerCall(Frozen):
    """One line of ``owner-calls.jsonl``: a simulated owner's metered turn, reserved and
    settled at the choke point. A resumed climb shown the same view is given ``turn`` again
    and makes no call (``view_hash``: a SHA-256 over the view it was shown)."""

    n: int = Field(ge=1)
    view_hash: str
    #: None: the call raised, and is charged what was reserved.
    turn: OwnerTurn | None = None
    cost_usd: float = Field(ge=0.0)
    error: str | None = None


class InvalidAnswer(Frozen):
    """A simulated answer the audit refused: it is not the owner's decision."""

    by: str
    ask_id: str
    answer: str
    reason: str
    at: str


def audit_answer(
    answer: SimulatedAnswer, view: OwnerView, instruction: OwnerInstruction
) -> str | None:
    """Why a simulated answer is not a valid decision, or None. It must answer an ask it was
    shown, never one only a person may answer, give a reason for a refusal, and follow the
    rule it names, which must be the first rule for that ask."""
    ask = next((a for a in view.asks if a.id == answer.ask_id), None)
    if ask is None:
        return f"{answer.ask_id} is not an ask it was shown"
    if ask.person_only:
        return f"{ask.id} needs a person"
    if answer.answer == "refuse" and not answer.reason.strip():
        return "a refusal needs a reason"
    first = next(
        (
            index
            for index, rule in enumerate(instruction.rules)
            if rule.kind == ask.kind and fnmatch.fnmatchcase(ask.subject, rule.subject)
        ),
        None,
    )
    if first is None:
        return f"no rule of its instruction covers {ask.id}"
    if answer.rule != first:
        return f"it names rule {answer.rule}; the rule for {ask.id} is {first}"
    if instruction.rules[first].answer != answer.answer:
        return f"rule {first} says {instruction.rules[first].answer}; it answered {answer.answer}"
    return None


def view_hash(view: OwnerView) -> str:
    """A SHA-256 over what a simulated owner was shown: a metered turn is recorded under it."""
    return hashlib.sha256(view.model_dump_json().encode("utf-8")).hexdigest()
