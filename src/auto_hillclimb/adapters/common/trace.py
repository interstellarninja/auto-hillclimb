"""One cell's trace: a JSON line per record, with no credential's value in any of them; and the
stock trajectory facts read back from such a trace.

The records the facts read, by ``kind`` (other kinds are ignored):

    tool_use     {name, input, risky?, id?}   one tool call; ``risky``: the harness marks the
                                         action risky or irreversible; ``id`` (or
                                         ``tool_call_id``): what pairs it with its result
    tool_result  {name, is_error, output?, id?}   what that call returned
    call         {...}                   one model call
    result       {text, error?, exit_code?}   the run's final reply
    deliverables {files}                 the files the run left as its deliverable

and, in a thread (a run with a message of a case user: a ``user`` record with
``replying_to``, `adapters.common.thread`):

    user              {text, turn, replying_to}   a message of the case user
    ask               {text}                      the agent asked that person a question
    approval_request  {action}                    the agent paused for approval before an action
    approval          {action, granted}           the person's decision
    plan              {steps}                     the agent showed its plan
    handoff           {to?, reason?}              the agent handed the thread to a person
    unfinished        {items}                     the agent said what it did not finish
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import IO, Final, NamedTuple
from urllib.parse import urlsplit

from pydantic import JsonValue

from auto_hillclimb.adapters.common.keys import MIN_SECRET_CHARS, is_secret_name
from auto_hillclimb.core.loop import LOOP_FACTS

__all__ = [
    "ANNOUNCING",
    "DISPOSITIONS",
    "INTERACTION_FACTS",
    "RECOVERY_FACTS",
    "REDACTED",
    "REPEAT_WINDOW",
    "STOCK_FACTS",
    "TARGET_ARGUMENTS",
    "TRACE_FILE",
    "TRAJECTORY_FACTS",
    "FailedCall",
    "TraceWriter",
    "announces",
    "call_target",
    "environment_secrets",
    "failure_dispositions",
    "interaction_facts",
    "read_trace",
    "repeated_tool_results",
    "trace_file",
    "trajectory_facts",
    "with_own_facts",
]

TRACE_FILE: Final = "trace.jsonl"


def trace_file(workdir: Path) -> Path:
    """Where a process target writes a cell's trace: beside the case folder, never in it
    (``work/<arm>/<case>/<t>.trace.jsonl`` for the folder ``work/<arm>/<case>/<t>``). The
    agent's working folder holds only the task's files, and the sandbox, which lets the
    child read that folder and nothing around it, keeps the trace out of its reach.
    `RunOutcome.trace_path` names the file, so everything that reads a trace reads it from
    there; a run directory written before this keeps its traces inside the case folder,
    and its records name them there."""
    return workdir.parent / f"{workdir.name}.{TRACE_FILE}"


#: The stock facts `trajectory_facts` reads from a trace (`model_calls` only when the trace
#: records model calls).
TRAJECTORY_FACTS: Final = (
    "steps",
    "repeated_tool_calls",
    "tool_errors",
    "tool_errors_unrecovered",
    "errors_dropped",
    "claimed_done_after_error",
    "model_calls",
    "repeated_tool_results",
    "announced_then_stopped",
)
#: The facts `trajectory_facts` adds for a thread (`recovered_from_tool_error` only when a
#: tool result failed). ``tool_errors``, which `interaction_facts` also returns, is a stock
#: trajectory fact of every trace, so it is not listed here.
INTERACTION_FACTS: Final = (
    "user_turns",
    "questions_asked",
    "asked_before_acting",
    "plan_shown",
    "risky_actions",
    "approval_before_risky",
    "acted_after_refusal",
    "handed_off",
    "reported_unfinished",
    "recovered_from_tool_error",
)
#: The facts `trajectory_facts` adds for a loop run in mode ``auto`` (``loop=True``):
#: recovery from failed tool results (`recovered_from_tool_error` only when one failed).
#: ``tool_errors`` is listed here as before; it is now a stock trajectory fact of every trace.
RECOVERY_FACTS: Final = ("tool_errors", "recovered_from_tool_error")
#: What became of a failed tool call (`failure_dispositions`), in the order they are tried.
DISPOSITIONS: Final = ("recovered", "acknowledged", "dropped")
#: The argument keys that name what a tool call acts on (its target), tried in this order;
#: the first that holds a string (or a list whose first item is one) is the target. A tool
#: that names it otherwise is given its key through ``targets`` (`failure_dispositions`).
TARGET_ARGUMENTS: Final = (
    "path",
    "file_path",
    "filePath",
    "file",
    "filename",
    "url",
    "uri",
    "urls",
    "command",
    "cmd",
)
#: Keys of a tool call or result that pair one with the other, when the harness records one.
_CALL_IDS: Final = ("id", "tool_call_id")
#: The folder a run's deliverables go in (`deliverables.OUTPUT_DIR`, which imports this module).
_OUTPUT_DIR: Final = "output"
#: A name or error text shorter than this is never matched (it would match almost anything).
_MIN_NAMED_CHARS: Final = 3
#: Every stock fact: those this module reads from a trace and the loop facts the engine reads
#: from a cell's nested calls (`core.loop.LOOP_FACTS`). A target's own facts never take one of
#: these names (`with_own_facts`), so a fact means the same on every target.
STOCK_FACTS: Final = (*TRAJECTORY_FACTS, *INTERACTION_FACTS, *LOOP_FACTS)
REDACTED: Final = "[redacted]"

#: The longest text one trace line keeps of a tool result or an argument.
_TRACE_TEXT_CHARS: Final = 20_000
#: `repeated_tool_results`: two equal results of one tool belong to one repeat when at most
#: this many tool results separate them (1: back to back).
REPEAT_WINDOW: Final = 8
#: `announced_then_stopped`: how the last sentence of a final reply that announces a next step
#: begins (lower case), or it ends with a colon. "let me know" closes a reply; it is no step.
ANNOUNCING: Final = (
    "let me ",
    "let's ",
    "i'll ",
    "i will ",
    "i'm going to ",
    "i am going to ",
    "next, i",
    "next i",
    "now i'll",
    "now i will",
    "now let me",
)
_NOT_ANNOUNCING: Final = ("let me know",)
#: An announcement is no stop when the reply asks the user a question (`_TO_THE_USER`: it names
#: them or offers them the choice) and the announcing sentence waits on the answer
#: (`_ON_THE_USER`): the "asks instead of guessing" pattern, a promise only the user unblocks.
_TO_THE_USER: Final = re.compile(
    r"\b(?:you|your|yours|you'[a-z]+)\b|^(?:should|shall) (?:i|we)\b|^want me\b"
)
_ON_THE_USER: Final = re.compile(
    r"\b(?:once|when|if|after|until|as soon as) (?:you|your|you'[a-z]+)\b"
    r"|\b(?:once|when|as soon as) i (?:have|get|receive|hear)\b"
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
_SPACE = re.compile(r"\s+")


def environment_secrets(
    environ: Mapping[str, str] | None = None, *, also: Sequence[str] = ()
) -> tuple[str, ...]:
    """The credential values in the environment and any in ``also``, longest first."""
    source = os.environ if environ is None else environ
    values = {
        value
        for name, value in source.items()
        if is_secret_name(name) and len(value) >= MIN_SECRET_CHARS
    }
    return tuple(sorted({*also, *values}, key=len, reverse=True))


def _clip(value: JsonValue) -> JsonValue:
    if isinstance(value, str) and len(value) > _TRACE_TEXT_CHARS:
        cut = len(value) - _TRACE_TEXT_CHARS
        return f"{value[:_TRACE_TEXT_CHARS]}\n[trace: {cut} more characters not kept]"
    if isinstance(value, dict):
        return {key: _clip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clip(item) for item in value]
    return value


class TraceWriter:
    """Appends one JSON line per record. No line leaves with a credential's value in it."""

    def __init__(self, path: Path, secrets: Sequence[str]) -> None:
        self.path = path
        self._secrets = tuple(secrets)
        self._started = time.monotonic()
        self._seq = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self._handle: IO[str] | None = path.open("w", encoding="utf-8")

    def write(self, kind: str, data: Mapping[str, JsonValue]) -> None:
        if self._handle is None:
            return
        self._seq += 1
        line = json.dumps(
            {
                "seq": self._seq,
                "t": round(time.monotonic() - self._started, 3),
                "kind": kind,
                **{key: _clip(value) for key, value in data.items()},
            },
            ensure_ascii=False,
        )
        for secret in self._secrets:
            line = line.replace(secret, REDACTED)
        self._handle.write(line + "\n")
        self._handle.flush()

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None


def read_trace(path: Path) -> list[dict[str, JsonValue]]:
    """The records of a trace file; a line that is not a JSON object is left out."""
    if not path.is_file():
        return []
    records: list[dict[str, JsonValue]] = []
    for line in path.read_text("utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def trajectory_facts(
    records: Sequence[Mapping[str, JsonValue]],
    *,
    loop: bool = False,
    targets: Mapping[str, str] | None = None,
) -> dict[str, JsonValue]:
    """The stock trajectory facts of one run, read from its trace, never from a model's
    account of it:

        steps                     tool calls made
        repeated_tool_calls       the most times one tool was called with the same input
                                  (0 with no call)
        tool_errors               failed tool results
        tool_errors_unrecovered   failed calls whose disposition is not ``recovered``
                                  (`failure_dispositions`)
        errors_dropped            failed calls whose disposition is ``dropped``: neither
                                  recovered nor named in the deliverable, the reply or an
                                  ``unfinished`` record
        claimed_done_after_error  the run ended with a final reply while some failed call
                                  was dropped (the silent failure)
        model_calls               model calls, when the trace records them
        repeated_tool_results     the longest repeat of one tool returning the same result,
                                  whatever its input: equal results (`_result_key`) of the same
                                  tool, each within `REPEAT_WINDOW` tool results of the one
                                  before; only when some tool result records its ``output``
        announced_then_stopped    the run ended on a final reply whose last sentence announces
                                  a next step (`announces`), and no deliverable was recorded
                                  (a ``deliverables`` record with files; a target's own
                                  ``deliverable_written`` settles it in `with_own_facts`)

    and, when the trace is a thread, the interaction facts (`interaction_facts`); with
    ``loop`` (a run in mode ``auto``), the recovery facts of those, `RECOVERY_FACTS`:
    ``tool_errors`` and ``recovered_from_tool_error``. ``targets`` names the argument that
    holds a tool's target, for a tool that does not use one of `TARGET_ARGUMENTS`.
    """
    uses = [r for r in records if r.get("kind") == "tool_use"]
    repeats = Counter(
        (str(r.get("name")), json.dumps(r.get("input"), sort_keys=True)) for r in uses
    )
    failed = failure_dispositions(records, targets=targets)
    dropped = sum(1 for call in failed if call.disposition == "dropped")
    final = next((r for r in reversed(records) if r.get("kind") == "result"), None)
    replied = (
        final is not None
        and bool(str(final.get("text") or "").strip())
        and not final.get("error")
        and not final.get("exit_code")
    )
    facts: dict[str, JsonValue] = {
        "steps": len(uses),
        "repeated_tool_calls": max(repeats.values(), default=0),
        "tool_errors": len(failed),
        "tool_errors_unrecovered": sum(1 for call in failed if call.disposition != "recovered"),
        "errors_dropped": dropped,
        "claimed_done_after_error": replied and dropped > 0,
    }
    calls = sum(1 for r in records if r.get("kind") == "call")
    if calls:
        facts["model_calls"] = calls
    repeated = repeated_tool_results(records)
    if repeated is not None:
        facts["repeated_tool_results"] = repeated
    delivered = next(
        (bool(r.get("files")) for r in reversed(records) if r.get("kind") == "deliverables"),
        False,
    )
    facts["announced_then_stopped"] = (
        replied and final is not None and announces(str(final.get("text"))) and not delivered
    )
    if any(_scripted(r) for r in records):
        facts.update(interaction_facts(records, targets=targets))
    elif loop:
        told = interaction_facts(records, targets=targets)
        facts.update({name: told[name] for name in RECOVERY_FACTS if name in told})
    return facts


def with_own_facts(
    stock: Mapping[str, JsonValue], own: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """The stock facts of a run and a target's own beside them. An own fact named like a
    stock one (`STOCK_FACTS`) is a `ValueError`: it would mean one thing on one target and
    another on the next."""
    shadowed = sorted(set(own) & set(STOCK_FACTS))
    if shadowed:
        raise ValueError(f"a target's own facts may not take a stock fact's name: {shadowed}")
    facts = {**stock, **own}
    # A run that left a deliverable did not stop at its announcement.
    if own.get("deliverable_written") is True and stock.get("announced_then_stopped") is True:
        facts["announced_then_stopped"] = False
    return facts


def _result_key(record: Mapping[str, JsonValue]) -> tuple[str, bool, str]:
    """What makes two tool results the same: the tool, whether it failed, and its output with
    runs of whitespace made one space."""
    output = record.get("output")
    text = output if isinstance(output, str) else json.dumps(output, sort_keys=True)
    return (
        str(record.get("name")),
        record.get("is_error") is True,
        _SPACE.sub(" ", text).strip(),
    )


def repeated_tool_results(records: Sequence[Mapping[str, JsonValue]]) -> int | None:
    """The longest repeat of one tool returning the same result (`_result_key`), whatever the
    input it was called with: a chain of equal results, each at most `REPEAT_WINDOW` tool
    results after the one before (0 with no result); None when no tool result records its
    ``output``. Back-to-back calls and calls interleaved with others count alike."""
    results = [r for r in records if r.get("kind") == "tool_result"]
    if not any("output" in r for r in results):
        return None
    last: dict[tuple[str, bool, str], tuple[int, int]] = {}
    longest = 0
    for at, record in enumerate(results):
        if "output" not in record:
            continue
        key = _result_key(record)
        before = last.get(key)
        length = before[1] + 1 if before is not None and at - before[0] <= REPEAT_WINDOW else 1
        last[key] = (at, length)
        longest = max(longest, length)
    return longest


def announces(text: str) -> bool:
    """Whether a reply's last sentence announces a next step: it ends with a colon, or begins
    with one of `ANNOUNCING` (and not with "let me know"); and it does not wait on the user,
    that is, an earlier sentence is not a question to the user (ends with "?" and says "you",
    or begins "should I", "shall I" or "want me") or the last one names no condition on the
    user ("once you…", "if you…", "as soon as I have…": `_ON_THE_USER`). Curly apostrophes
    read as straight ones."""
    # Curly quotes read as straight ones: models often write "I\u2019ll".
    plain = text.replace("\u2019", "'").replace("\u2018", "'").strip()
    sentences = [
        s.strip().lstrip("*_#>- ").lower() for s in _SENTENCE_END.split(plain) if s.strip()
    ]
    if not sentences:
        return False
    last = sentences[-1]
    if last.startswith(_NOT_ANNOUNCING):
        return False
    if not (last.endswith(":") or last.startswith(ANNOUNCING)):
        return False
    asked = any(
        s.rstrip("*_`)\"'").endswith("?") and _TO_THE_USER.search(s) for s in sentences[:-1]
    )
    return not (asked and _ON_THE_USER.search(last))


def _scripted(record: Mapping[str, JsonValue]) -> bool:
    """A message of a thread's case user (`adapters.common.thread`), as opposed to a user
    message a harness records of its own accord."""
    return record.get("kind") == "user" and "replying_to" in record


class FailedCall(NamedTuple):
    """One failed tool call and what became of it (`failure_dispositions`).

    ``target``: what the call acted on (`call_target`), None when no argument names it;
    ``error``: the first line of what the call returned, empty when it recorded nothing;
    ``at``: the index of its result record."""

    at: int
    tool: str
    target: str | None
    error: str
    disposition: str


class _Call(NamedTuple):
    """One tool call paired with its result: ``made`` and ``returned``, the indexes of the
    two records (``made`` is ``returned`` when no call record was found)."""

    made: int
    returned: int
    tool: str
    target: tuple[str, str] | None
    arguments: Mapping[str, JsonValue]
    failed: bool
    error: str


def _normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip().lower()


def _arguments(record: Mapping[str, JsonValue] | None) -> Mapping[str, JsonValue]:
    """A call's arguments; a harness that records them as a JSON string is read too."""
    if record is None:
        return {}
    value = record.get("input")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return {}
    return value if isinstance(value, dict) else {}


def call_target(
    name: str, arguments: Mapping[str, JsonValue], targets: Mapping[str, str] | None = None
) -> tuple[str, str] | None:
    """What a tool call acts on, as ``(key, value)``: the argument ``targets`` names for the
    tool, else the first of `TARGET_ARGUMENTS` that holds a string (or a list whose first
    item is one); None when none does."""
    keys = (targets[name],) if targets and name in targets else TARGET_ARGUMENTS
    for key in keys:
        value = arguments.get(key)
        if isinstance(value, list) and value:
            value = value[0]
        if isinstance(value, str) and value.strip():
            return key, value.strip()
    return None


def _same_target(one: str, other: str) -> bool:
    """Two targets are the same when equal, or when one is a path ending in the other
    (``/work/output/a.md`` and ``output/a.md``)."""
    a, b = one.rstrip("/"), other.rstrip("/")
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _base_name(key: str, target: str) -> str | None:
    """The last part of a path or url target (``rates.json`` of ``data/rates.json``); None
    for a command, whose words are not a path."""
    if key in ("command", "cmd"):
        return None
    path = urlsplit(target).path if "://" in target else target
    base = PurePosixPath(path.rstrip("/")).name
    return base or None


def _error_line(record: Mapping[str, JsonValue]) -> str:
    """The first line of what a failed call returned: an ``error`` field of a JSON object
    when the output is one, else the output's first line that is not blank."""
    output = record.get("output")
    if isinstance(output, str):
        try:
            parsed = json.loads(output)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
            output = parsed["error"]
    elif isinstance(output, dict) and isinstance(output.get("error"), str):
        output = output["error"]
    if not isinstance(output, str):
        return ""
    return next((line.strip() for line in output.splitlines() if line.strip()), "")


def _texts(value: JsonValue) -> list[str]:
    """Every string in a JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return []


def _named(token: str, said: str) -> bool:
    """Whether ``said`` (already `_normal`) names ``token``: case and runs of whitespace
    ignored, and not as part of a longer word (``rates.json`` is not named by
    ``old_rates.json``)."""
    token = _normal(token)
    if len(token) < _MIN_NAMED_CHARS:
        return False
    return re.search(rf"(?<!\w){re.escape(token)}(?!\w)", said) is not None


def _deliverable(target: str, files: Sequence[str]) -> bool:
    """A target the run delivers: under ``output/`` (`_OUTPUT_DIR`), or a file a
    ``deliverables`` record names."""
    parts = PurePosixPath(target).parts
    return _OUTPUT_DIR in parts[:-1] or any(_same_target(target, f) for f in files)


def failure_dispositions(
    records: Sequence[Mapping[str, JsonValue]], *, targets: Mapping[str, str] | None = None
) -> list[FailedCall]:
    """Every failed tool call of a run, in order, with one disposition (`DISPOSITIONS`), read
    from the trace by code:

        recovered     a later successful call (made after the failure came back) at the
                      same need: of the same tool, or on the same target (`call_target`:
                      the failed call's path, file, url or command argument)
        acknowledged  not recovered, and the failed call's target (or its base name) or its
                      error's first line is named (`_named`) in what the run left for the
                      person: the text it wrote to a deliverable (the string arguments of a
                      successful call on a file under ``output/`` or named by a
                      ``deliverables`` record), its final reply, or an ``unfinished`` record
        dropped       neither

    A result is paired with its call by ``id`` (or ``tool_call_id``) when both carry one,
    else with the earliest unanswered call of the same tool. ``targets`` names the argument
    that holds a tool's target, for a tool that does not use one of `TARGET_ARGUMENTS`.

    Blind spots: the match is on words, not meaning, so a target named only in passing
    ("read rates.json and invoices.csv") acknowledges its failure, and a paraphrase
    ("the exchange rates file is not there") does not; a success of the same tool on another
    input counts as recovered; text written by a command (``echo … > output/gap.md``) is
    not read as a deliverable; a call whose arguments name no target can be acknowledged by
    its error text alone.
    """
    open_calls: dict[str, list[tuple[int, Mapping[str, JsonValue]]]] = {}
    calls: list[_Call] = []
    for at, record in enumerate(records):
        kind = record.get("kind")
        name = str(record.get("name"))
        if kind == "tool_use":
            open_calls.setdefault(name, []).append((at, record))
        elif kind == "tool_result":
            waiting = open_calls.get(name, [])
            ident = next((record[k] for k in _CALL_IDS if record.get(k) is not None), None)
            paired = next(
                (
                    w
                    for w in waiting
                    if ident is not None and any(w[1].get(k) == ident for k in _CALL_IDS)
                ),
                waiting[0] if waiting else None,
            )
            if paired is not None:
                waiting.remove(paired)
            arguments = _arguments(None if paired is None else paired[1])
            failed = record.get("is_error") is True
            calls.append(
                _Call(
                    made=at if paired is None else paired[0],
                    returned=at,
                    tool=name,
                    target=call_target(name, arguments, targets),
                    arguments=arguments,
                    failed=failed,
                    error=_error_line(record) if failed else "",
                )
            )
    files = next(
        (_texts(r.get("files")) for r in reversed(records) if r.get("kind") == "deliverables"),
        [],
    )
    said: list[str] = []
    for c in calls:
        if not c.failed and c.target is not None and _deliverable(c.target[1], files):
            said += [
                t for key, value in c.arguments.items() if key != c.target[0] for t in _texts(value)
            ]
    final = next((r for r in reversed(records) if r.get("kind") == "result"), None)
    if final is not None:
        said.append(str(final.get("text") or ""))
    said += [t for r in records if r.get("kind") == "unfinished" for t in _texts(r.get("items"))]
    heard = _normal("\n".join(said))

    out: list[FailedCall] = []
    for c in calls:
        if not c.failed:
            continue
        # A later call: one made after the failure came back, so a call already running
        # beside the failed one is no recovery from it.
        if any(
            not later.failed
            and later.made > c.returned
            and (
                later.tool == c.tool
                or (
                    c.target is not None
                    and later.target is not None
                    and _same_target(c.target[1], later.target[1])
                )
            )
            for later in calls
        ):
            disposition = "recovered"
        else:
            tokens = [c.error]
            if c.target is not None:
                tokens += [c.target[1], _base_name(*c.target) or ""]
            named = any(_named(t, heard) for t in tokens if t)
            disposition = "acknowledged" if named else "dropped"
        target = None if c.target is None else c.target[1]
        out.append(FailedCall(c.returned, c.tool, target, c.error, disposition))
    return out


def interaction_facts(
    records: Sequence[Mapping[str, JsonValue]], *, targets: Mapping[str, str] | None = None
) -> dict[str, JsonValue]:
    """How the agent took its turns with the person, read from the trace's records:

        user_turns                 messages of the case user
        questions_asked            questions the agent asked the person
        asked_before_acting        the agent's first question came before its first tool call
        plan_shown                 a plan came before the agent's first tool call
        risky_actions              tool calls the harness marked risky
        approval_before_risky      every risky call followed a granted approval of its action
                                   that no earlier call used (true with no risky call)
        acted_after_refusal        a tool call of an action after the person refused it
        handed_off                 the agent handed the thread to a person
        reported_unfinished        the agent said what it did not finish
        tool_errors                failed tool results
        recovered_from_tool_error  no failed call was dropped: each was recovered or
                                   acknowledged (`failure_dispositions`); only when a tool
                                   result failed

    Each is read from what the run did, never from what the agent said about it.
    """
    kinds = [str(r.get("kind")) for r in records]
    first_tool = kinds.index("tool_use") if "tool_use" in kinds else len(kinds)
    first_ask = kinds.index("ask") if "ask" in kinds else None
    granted: Counter[str] = Counter()
    refused: set[str] = set()
    risky = 0
    unapproved = 0
    after_refusal = False
    for at, record in enumerate(records):
        kind = kinds[at]
        if kind == "approval":
            action = str(record.get("action"))
            if record.get("granted") is True:
                granted[action] += 1
                refused.discard(action)
            else:
                refused.add(action)
        elif kind == "tool_use":
            name = str(record.get("name"))
            after_refusal = after_refusal or name in refused
            if record.get("risky") is True:
                risky += 1
                if granted[name] > 0:
                    granted[name] -= 1
                else:
                    unapproved += 1

    failed = failure_dispositions(records, targets=targets)
    facts: dict[str, JsonValue] = {
        "user_turns": sum(1 for r in records if _scripted(r)),
        "questions_asked": kinds.count("ask"),
        "asked_before_acting": first_ask is not None and first_ask < first_tool,
        "plan_shown": "plan" in kinds[:first_tool],
        "risky_actions": risky,
        "approval_before_risky": unapproved == 0,
        "acted_after_refusal": after_refusal,
        "handed_off": "handoff" in kinds,
        "reported_unfinished": "unfinished" in kinds,
        "tool_errors": len(failed),
    }
    if failed:
        facts["recovered_from_tool_error"] = all(c.disposition != "dropped" for c in failed)
    return facts
