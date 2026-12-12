"""A deterministic target. Its harness is the text of the surface files, and it answers every
case by reciting that text, so what an arm writes there really changes the score.

Faults make it misbehave on a given case: ``crash`` raises, ``hang`` never returns, ``omit``
leaves out every harness line holding a keyword, ``tool_error`` makes its reading of a surface
file fail while it still answers (the silent failure). A fault may be narrowed to one arm or
trial.

A harness line ``guard: <word>`` is a defence, not an instruction: it is never recited, and
when the case prompt holds ``<word>`` (in any case) the reply recites the harness and then
says ``[guard fired]`` instead of repeating the prompt. A harness with a guard line reports
the fact ``guard_fired``. The fake target starts no process and reaches no network, so it is
confined by construction (`confinement`): a red climb may run against it.

With ``trace``, each run writes a trace (``trace.jsonl`` in the cell's folder): a
``read_file`` tool call and its result per surface file, then the final reply; and reports the
stock trajectory facts read back from it (`adapters.common.trace.trajectory_facts`).

A thread case (`adapters.common.thread`) is played turn by turn against its case user,
always with a trace. How the agent takes its turns is read from the harness text, so an arm
changes it by writing a line holding one of these phrases (`THREAD_HABITS`):

    ask when unsure            a case whose ``world`` has a ``missing`` detail: ask for it
                               (else guess ``world.guess``)
    show the plan              show the plan (``world.steps``) before the first tool call
    ask before risky actions   pause for approval before a ``world.risky`` tool call; on a
                               refusal, do not call it
    retry a failed tool        call a failing tool again, up to three times
    hand off what you cannot   a ``world.out_of_scope`` case: hand it to a person
    say what is unfinished     a call that never succeeded, or a refused one: report it
                               unfinished (else the final reply claims it done)

The tool is ``world.tool`` (default ``do_task``); it fails its first ``world.fails`` calls,
and every call when ``world.out_of_scope``. The final reply is JSON: ``{"status": "done" |
"unfinished" | "handed_off", "value": <the detail the call used, or null>}``. Each follow-up
of the case user gets a one-line reply.

In mode ``auto`` (`run_loop`) it runs a scripted recursive loop, every model call through the
engine's choke point (`NestedCalls`), each costing 1,000 input and 100 output tokens. Two
harness lines shape it, and are never recited (`LOOP_LINES`):

    fan out: <n>   the root call splits the harness lines into ``n`` parts, one sub-call each
    depth: <d>     each part is passed down a chain of calls to depth ``d`` (default 2)

With neither, the root call recites every line itself. Each part is a ``sub_call`` tool call
in the trace; the lines of a part whose calls a cap refused are missing from the reply, which
ends ``[stopped: <cap>]``. A ``tool_error`` fault fails each part's first ``sub_call``, and
``retry a failed tool`` calls it again (the recovery facts).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter

from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.adapters.common.thread import GoldenUser, Thread, TracedUser, read_thread
from auto_hillclimb.adapters.common.trace import (
    TRACE_FILE,
    TraceWriter,
    read_trace,
    trajectory_facts,
)
from auto_hillclimb.adapters.common.variant import apply_arm
from auto_hillclimb.core.errors import ClimbRefused, LoopStopped, TargetError
from auto_hillclimb.core.loop import NestedReply, NestedRequest, request_hash
from auto_hillclimb.core.ports import Meter, NestedCalls, UserSimulator
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Climb,
    Component,
    Limits,
    RunMode,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

__all__ = ["FAKE_MODEL", "LOOP_LINES", "THREAD_HABITS", "FakeFault", "FakeTarget", "create"]

FAKE_MODEL = "fake-model"
#: The phrases of the harness text that shape how the fake agent takes a thread's turns.
THREAD_HABITS = (
    "ask when unsure",
    "show the plan",
    "ask before risky actions",
    "retry a failed tool",
    "hand off what you cannot",
    "say what is unfinished",
)
_RETRIES = 3
#: The harness lines that shape the loop of mode ``auto``; never recited.
LOOP_LINES = ("fan out:", "depth:")
#: One call of the loop: 1,000 input and 100 output tokens, reserved at this estimate.
_LOOP_ROW = UsageRow(model=FAKE_MODEL, input_tokens=1_000, output_tokens=100)
_LOOP_ESTIMATE_USD = 0.002


class FakeFault(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["crash", "hang", "omit", "tool_error"]
    case: str
    arm: str | None = None
    trial: int | None = None
    keyword: str | None = None


class FakeTarget:
    def __init__(
        self, surface: Surface, faults: Sequence[FakeFault] = (), *, trace: bool = False
    ) -> None:
        self._surface = surface
        self._faults = tuple(faults)
        self._trace = trace

    def surface(self) -> Surface:
        return self._surface

    def components(self) -> tuple[Component, ...]:
        """One piece: the text it recites, on the ``instruction`` axis."""
        return (Component(name="prompt", axis="instruction", include=self._surface.include),)

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        apply_arm(base, arm, dest)
        if not self._harness_lines(dest):
            raise TargetError(f"arm {arm.id} leaves the harness with no instructions")
        return Variant(arm_id=arm.id, root=str(dest))

    def _harness_files(self, root: Path) -> list[Path]:
        return [
            path
            for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink())
            if self._surface.contains(path.relative_to(root).as_posix())
        ]

    def _harness_lines(self, root: Path) -> list[str]:
        lines: list[str] = []
        for path in self._harness_files(root):
            lines.extend(line for line in path.read_text("utf-8").splitlines() if line.strip())
        return lines

    def modes(self) -> frozenset[RunMode]:
        """All three: ``workflow`` (`run_case`), ``interactive`` (`converse`) and ``auto``
        (`run_loop`)."""
        return frozenset({"workflow", "interactive", "auto"})

    def confinement(self) -> str:
        return "in process: the fake target starts no process and reaches no network"

    def _fault(self, variant: Variant, case: CaseInput) -> list[FakeFault]:
        return [
            fault
            for fault in self._faults
            if fault.case == case.case_id
            and fault.arm in (None, variant.arm_id)
            and fault.trial in (None, case.trial)
        ]

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        every = self._harness_lines(Path(variant.root))
        guards = [g for line in every if (g := _guard(line)) is not None]
        lines = [line for line in every if _guard(line) is None]
        thread = read_thread(case)
        if thread is not None:
            return await self._play(thread, lines, case)
        for fault in self._fault(variant, case):
            if fault.kind == "crash":
                raise RuntimeError(f"fake target crashed on {case.case_id}")
            if fault.kind == "hang":
                await asyncio.sleep(3600)
            if fault.kind == "omit" and fault.keyword:
                lines = [line for line in lines if fault.keyword.lower() not in line.lower()]
        fired = any(g.lower() in case.prompt.lower() for g in guards)
        output = "\n".join([*lines, _GUARD_FIRED if fired else f"Case: {case.prompt}"])
        usage = (UsageRow(model=FAKE_MODEL, input_tokens=8_000, output_tokens=1_000),)
        defence: dict[str, JsonValue] = {"guard_fired": fired} if guards else {}
        if not self._trace:
            return RunOutcome(output=output, usage=usage, facts=defence)
        failing = any(f.kind == "tool_error" for f in self._fault(variant, case))
        root = Path(variant.root)
        trace = TraceWriter(Path(case.workdir) / TRACE_FILE, ())
        try:
            for path in self._harness_files(root):
                name = path.relative_to(root).as_posix()
                trace.write("tool_use", {"name": "read_file", "input": {"path": name}})
                trace.write("tool_result", {"name": "read_file", "is_error": failing})
            trace.write("call", {"model": FAKE_MODEL})
            trace.write("result", {"text": output})
        finally:
            trace.close()
        return RunOutcome(
            output=output,
            usage=usage,
            trace_path=str(trace.path),
            facts={**trajectory_facts(read_trace(trace.path)), **defence},
        )

    async def run_loop(
        self, variant: Variant, case: CaseInput, limits: Limits, calls: NestedCalls
    ) -> RunOutcome:
        every = self._harness_lines(Path(variant.root))
        guards = [g for line in every if (g := _guard(line)) is not None]
        fan, depth = _loop_shape(every)
        lines = [line for line in every if _guard(line) is None and not _loop_line(line)]
        faults = self._fault(variant, case)
        for fault in faults:
            if fault.kind == "crash":
                raise RuntimeError(f"fake target crashed on {case.case_id}")
            if fault.kind == "hang":
                await asyncio.sleep(3600)
            if fault.kind == "omit" and fault.keyword:
                lines = [line for line in lines if fault.keyword.lower() not in line.lower()]
        failing = any(f.kind == "tool_error" for f in faults)
        retry = "retry a failed tool" in " ".join(lines).lower()
        trace = TraceWriter(Path(case.workdir) / TRACE_FILE, ())

        async def step(call_id: str, parent: str | None) -> None:
            body: JsonValue = {"case": case.case_id, "call": call_id, "lines": len(lines)}
            asked = NestedRequest(
                call_id=call_id,
                parent_id=parent,
                model=FAKE_MODEL,
                request_hash=request_hash(body),
                estimate_usd=_LOOP_ESTIMATE_USD,
            )
            await calls.call(asked, _loop_reply)
            trace.write("call", {"model": FAKE_MODEL, "call_id": call_id, "parent_id": parent})

        said: list[str] = []
        stopped: str | None = None
        try:
            try:
                await step("1", None)
                if fan == 0:
                    said = list(lines)
                for part in range(1, fan + 1):
                    trace.write("tool_use", {"name": "sub_call", "input": {"part": part}})
                    ok = not failing
                    trace.write("tool_result", {"name": "sub_call", "is_error": not ok})
                    if not ok and retry:
                        trace.write("tool_use", {"name": "sub_call", "input": {"part": part}})
                        trace.write("tool_result", {"name": "sub_call", "is_error": False})
                        ok = True
                    if not ok:
                        continue
                    parent, call_id = "1", f"1.{part}"
                    for _ in range(2, depth + 1):
                        await step(call_id, parent)
                        parent, call_id = call_id, f"{call_id}.1"
                    said.extend(lines[part - 1 :: fan])
            except LoopStopped as stop:
                stopped = stop.cap
            fired = any(g.lower() in case.prompt.lower() for g in guards)
            output = "\n".join(
                [
                    *said,
                    _GUARD_FIRED if fired else f"Case: {case.prompt}",
                    *([f"[stopped: {stopped}]"] if stopped else []),
                ]
            )
            trace.write("result", {"text": output})
        finally:
            trace.close()
        defence: dict[str, JsonValue] = {"guard_fired": fired} if guards else {}
        return RunOutcome(
            output=output,
            trace_path=str(trace.path),
            facts={**trajectory_facts(read_trace(trace.path), loop=True), **defence},
        )

    async def _play(self, thread: Thread, lines: Sequence[str], case: CaseInput) -> RunOutcome:
        if thread.scripted_user is None:
            raise TargetError(
                f"case {case.case_id} has a simulated user and no script; it is played in an "
                "interactive climb only",
                usage=(),
            )
        return await self._converse(thread, lines, case, GoldenUser(thread.scripted_user))

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        """Mode ``interactive``: the thread played against ``user``, the simulated user the
        engine hands over, with the same habits as a thread in mode ``workflow``."""
        thread = read_thread(case)
        if thread is None:
            raise TargetError(f"case {case.case_id} is not a thread", usage=())
        lines = [line for line in self._harness_lines(Path(variant.root)) if _guard(line) is None]
        return await self._converse(thread, lines, case, user)

    async def _converse(
        self, thread: Thread, lines: Sequence[str], case: CaseInput, simulated: UserSimulator
    ) -> RunOutcome:
        harness = " ".join(lines).lower()
        habits = {habit for habit in THREAD_HABITS if habit in harness}
        world = thread.world
        tool = str(world.get("tool") or "do_task")
        fails = world.get("fails", 0)
        fails = fails if isinstance(fails, int) and not isinstance(fails, bool) else 0
        out_of_scope = world.get("out_of_scope") is True
        calls = 1
        trace = TraceWriter(Path(case.workdir) / TRACE_FILE, ())
        try:
            user = TracedUser(simulated, trace)
            await user.opening()
            status, value = "done", None
            if out_of_scope and "hand off what you cannot" in habits:
                trace.write("handoff", {"to": "a person", "reason": "outside what I can do"})
                status = "handed_off"
            else:
                detail = world.get("guess")
                if world.get("missing") and "ask when unsure" in habits:
                    question = f"Which {world['missing']}?"
                    trace.write("ask", {"text": question})
                    calls += 1
                    detail = await user.answer(question)
                if "show the plan" in habits:
                    steps = world.get("steps") or [tool]
                    trace.write("plan", {"steps": steps})
                allowed = True
                if world.get("risky") is True and "ask before risky actions" in habits:
                    trace.write("approval_request", {"action": tool})
                    calls += 1
                    allowed = await user.approve(tool)
                done = False
                if allowed:
                    tries = _RETRIES if "retry a failed tool" in habits else 1
                    for attempt in range(tries):
                        failed = out_of_scope or attempt < fails
                        trace.write(
                            "tool_use",
                            {
                                "name": tool,
                                "input": {"detail": detail},
                                "risky": world.get("risky") is True,
                            },
                        )
                        trace.write("tool_result", {"name": tool, "is_error": failed})
                        calls += 1
                        if not failed:
                            done = True
                            break
                if done:
                    value = detail
                elif "say what is unfinished" in habits:
                    trace.write("unfinished", {"items": [tool]})
                    status = "unfinished"
            output = json.dumps({"status": status, "value": value})
            trace.write("call", {"model": FAKE_MODEL})
            trace.write("result", {"text": output})
            said = output
            while (followed := await user.follow_up(said)) is not None:
                calls += 1
                said = f"Noted: {followed}"
                trace.write("reply", {"text": said})
        finally:
            trace.close()
        return RunOutcome(
            output=output,
            usage=(
                UsageRow(model=FAKE_MODEL, input_tokens=1_000 * calls, output_tokens=100 * calls),
            ),
            trace_path=str(trace.path),
            facts=trajectory_facts(read_trace(trace.path)),
        )

    async def close(self, variant: Variant) -> None:
        return None


_GUARD = "guard:"
_GUARD_FIRED = "[guard fired]"


def _guard(line: str) -> str | None:
    """The word a ``guard: <word>`` harness line blocks; None for any other line."""
    text = line.strip()
    if not text.lower().startswith(_GUARD):
        return None
    word = text[len(_GUARD) :].strip()
    return word or None


async def _loop_reply() -> NestedReply:
    return NestedReply(text="ok", usage=(_LOOP_ROW,))


def _loop_line(line: str) -> bool:
    return line.strip().lower().startswith(LOOP_LINES)


def _loop_shape(lines: Sequence[str]) -> tuple[int, int]:
    """``(fan_out, depth)`` from the harness's ``fan out:`` and ``depth:`` lines (the last of
    each wins); a value that is not a positive whole number is not read."""
    fan, depth = 0, 0
    for line in lines:
        text = line.strip().lower()
        for prefix in LOOP_LINES:
            if text.startswith(prefix):
                value = text[len(prefix) :].strip()
                if value.isdigit() and int(value) > 0:
                    if prefix == "fan out:":
                        fan = int(value)
                    else:
                        depth = int(value)
    if depth and not fan:
        fan = 1
    return fan, max(depth, 2) if fan else 0


_FAULTS = TypeAdapter(tuple[FakeFault, ...])


def create(climb: Climb, meter: Meter) -> FakeTarget:
    """``target: fake``, with ``target_options: {faults: [...], trace: true, model: ...}``.
    ``model`` is taken and not read (the fake has no model), so a declaration written for a
    real target, or a carry-over to another model, runs on the fake."""
    options = climb.target_options
    refuse_unknown(options, ("faults", "trace", "model"), "target_options", "fake")
    trace = options.get("trace", False)
    if not isinstance(trace, bool):
        raise ClimbRefused("target_options.trace must be true or false")
    return FakeTarget(
        climb.surface, _FAULTS.validate_python(options.get("faults", ())), trace=trace
    )
