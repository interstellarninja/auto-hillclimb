"""`RlmTarget`: a minimal recursive language model (RLM), as a harness a climb can improve.

The shape is the one Zhang, Kraska and Khattab describe ("Recursive Language Models", 2025;
see ``docs/notes/rlm.md``): the long context is never put in the root model's prompt. It is
the variable ``context`` of a Python REPL; the root model sees the question and the context's
length, writes code in ```` ```repl ```` blocks, is shown each block's output (cut to
``output_chars``), and may call a sub-model on any string from its code with
``llm_query(prompt)``. It answers with ``FINAL(<answer>)`` on a line of its own, or
``FINAL_VAR(<variable>)`` to answer with a variable of the REPL.

    root turn n (call "n", depth 1) ──code──▶ REPL ──llm_query──▶ call "n.k" (depth 2)
         ▲                                     │
         └──────── the output, cut ◀───────────┘

Every model call, root and sub, is a nested call through the engine's choke point (mode
``auto`` only: `run_loop`): reserved inside the cell's ceiling before it starts, under the
climb's ``max_depth``, ``max_fan_out`` and ``max_steps``, settled after. A call a cap refuses
ends the loop; a sub-call it refuses reaches the code as ``RuntimeError``. The REPL is a
confined child process (`repl.Repl`): no network, no new process, no file outside the case
folder. The surface is ``instruction.md`` and ``config.yaml`` (`surface.py`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import ClassVar, Final

from pydantic import JsonValue

from auto_hillclimb.adapters.common.keys import require_key
from auto_hillclimb.adapters.common.process import Sandbox, use_sandbox
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, KEY_ENVS, Provider
from auto_hillclimb.adapters.common.trace import (
    TraceWriter,
    environment_secrets,
    read_trace,
    trace_file,
    trajectory_facts,
    with_own_facts,
)
from auto_hillclimb.adapters.common.variant import apply_arm, refuse_unless_base
from auto_hillclimb.adapters.targets.rlm.client import RlmModel, model_client
from auto_hillclimb.adapters.targets.rlm.repl import Repl
from auto_hillclimb.adapters.targets.rlm.surface import COMPONENTS, RlmHome, load_home
from auto_hillclimb.core.errors import LoopStopped, TargetError
from auto_hillclimb.core.loop import NestedReply, NestedRequest, request_hash
from auto_hillclimb.core.ports import Meter, NestedCalls
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Component,
    Limits,
    RunMode,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

__all__ = ["RLM_CONFINEMENT", "RlmTarget", "code_blocks", "final_answer"]

#: What the target says of each run when the macOS sandbox holds its REPL (`Confined`).
RLM_CONFINEMENT: Final = (
    "seatbelt: the model's code runs in a REPL child process of its own session under "
    "sandbox-exec with no network at all, writing and reading only the case folder (and "
    "reading its own interpreter); an audit hook inside it refuses sockets, new processes, "
    "ctypes and files outside the case folder; the provider key stays in the parent, which "
    "makes every model call; the session is killed when the run ends"
)
_CODE = re.compile(r"```repl[^\n]*\n(.*?)```", re.DOTALL)
_FINAL_VAR = re.compile(r"^\s*FINAL_VAR\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)\s*$", re.MULTILINE)
_FINAL = re.compile(r"^\s*FINAL\((.*)\)\s*$", re.MULTILINE | re.DOTALL)


def code_blocks(text: str) -> list[str]:
    """The ```` ```repl ```` blocks of a reply, in order."""
    return [block.strip("\n") for block in _CODE.findall(text)]


def final_answer(text: str) -> tuple[str, str] | None:
    """``("text", answer)`` for a ``FINAL(...)`` line outside the code blocks, ``("var",
    name)`` for ``FINAL_VAR(name)``; None when the reply gives neither."""
    prose = _CODE.sub("", text)
    named = _FINAL_VAR.search(prose)
    if named:
        return "var", named.group(1)
    said = _FINAL.search(prose)
    return ("text", said.group(1).strip()) if said else None


def _cut(text: str, chars: int) -> str:
    if len(text) <= chars:
        return text
    return f"{text[:chars]}\n[... {len(text) - chars} more characters not shown]"


class RlmTarget:
    WHO: ClassVar[str] = "rlm"

    def __init__(
        self,
        surface: Surface,
        meter: Meter,
        *,
        model: str,
        sub_model: str | None = None,
        provider: Provider = DEFAULT_PROVIDER,
        key_env: str | None = None,
        environ: Mapping[str, str] | None = None,
        sandbox: Sandbox = "auto",
        python: Path | None = None,
        temp_parent: Path | None = None,
        client: RlmModel | None = None,
    ) -> None:
        """
        Args:
            model: The root model.
            sub_model: The model ``llm_query`` calls; None is ``model``.
            provider: `adapters.common.providers`; both models must be its.
            key_env: The variable the key is read from; None is the provider's own.
            environ: Where the key is read from; None is this process's environment.
            sandbox: ``auto`` holds the REPL in the macOS sandbox where it exists.
            python: The interpreter the REPL runs on; None is this one.
            temp_parent: Where a confined REPL's profile folder is made.
            client: The model client; None is the provider's SDK, made per run.
        """
        self._surface = surface
        self._meter = meter
        self._model = model
        self._sub_model = sub_model or model
        self._provider: Provider = provider
        self._key_env = key_env or KEY_ENVS[provider]
        self._environ = environ
        self._sandbox: Sandbox = sandbox
        self._python = python
        self._temp_parent = temp_parent
        self._client = client

    def surface(self) -> Surface:
        return self._surface

    def components(self) -> tuple[Component, ...]:
        return COMPONENTS

    def modes(self) -> frozenset[RunMode]:
        return frozenset({"auto"})

    def confinement(self) -> str | None:
        try:
            return RLM_CONFINEMENT if use_sandbox(self._sandbox) else None
        except TargetError:
            return None

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        apply_arm(base, arm, dest)
        home = refuse_unless_base(arm, lambda: load_home(dest))
        return Variant(arm_id=arm.id, root=str(dest), handle={"fingerprint": home.fingerprint})

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        raise TargetError(
            "the rlm target runs in mode auto only: every model call goes through the "
            "choke point as a nested call",
            usage=(),
        )

    async def close(self, variant: Variant) -> None:
        return None

    def _context(self, case: CaseInput) -> str:
        if case.context is not None:
            return case.context
        workdir = Path(case.workdir)
        return "\n\n".join(
            (workdir / name).read_text("utf-8", "replace")
            for name in case.files
            if (workdir / name).is_file()
        )

    async def run_loop(
        self, variant: Variant, case: CaseInput, limits: Limits, calls: NestedCalls
    ) -> RunOutcome:
        home = load_home(Path(variant.root))
        if self._client is None:
            environ, key = require_key(self._environ, self._key_env, self.WHO)
            client = model_client(self._provider, key)
            secrets = environment_secrets(environ, also=(key,))
        else:
            client, secrets = self._client, environment_secrets({})
        workdir = Path(case.workdir)
        context = self._context(case)
        confined = use_sandbox(self._sandbox)
        trace = TraceWriter(trace_file(workdir), secrets)
        trace.write(
            "run",
            {
                "arm": variant.arm_id,
                "case": case.case_id,
                "trial": case.trial,
                "fingerprint": home.fingerprint,
                "model": self._model,
                "sub_model": self._sub_model,
                "context_chars": len(context),
                "config": home.config.model_dump(),
                "sandbox": "seatbelt" if confined else "audit hook only",
                "system": home.instruction,
                "task": case.prompt,
            },
        )
        loop = _Loop(self, home, client, calls, trace)
        repl: Repl | None = None
        try:
            repl = await self.start_repl(workdir, context, confined)
            trace.write("repl", {"pid": repl.pid, "confined": repl.confined})
            output = await loop.run(repl, workdir, context, case.prompt)
        finally:
            for opened in (repl, loop.repl):
                if opened is not None:
                    await opened.close()
            trace.close()
        facts = with_own_facts(
            trajectory_facts(read_trace(trace.path), loop=True),
            {"iterations": loop.iterations, "final_given": loop.final_given},
        )
        return RunOutcome(output=output, trace_path=str(trace.path), facts=facts)

    @property
    def models(self) -> tuple[str, str]:
        """The root model and the sub-model."""
        return self._model, self._sub_model

    async def start_repl(self, workdir: Path, context: str, confined: bool) -> Repl:
        return await Repl.start(
            workdir,
            context,
            confined=confined,
            python=self._python,
            temp_parent=self._temp_parent,
        )

    def estimate(self, model: str, chars: int, max_tokens: int) -> float:
        """What a call is reserved at: half a token per character of what it sends (more than
        any tokenizer gives) and every output token it may write, at the model's price."""
        return self._meter.cost(
            [UsageRow(model=model, input_tokens=chars // 2 + 1, output_tokens=max_tokens)]
        )


class _Loop:
    """One run's root loop: its turns, the REPL it drives and what stopped it."""

    def __init__(
        self,
        target: RlmTarget,
        home: RlmHome,
        client: RlmModel,
        calls: NestedCalls,
        trace: TraceWriter,
    ) -> None:
        self._target = target
        self._home = home
        self._client = client
        self._calls = calls
        self._trace = trace
        self.iterations = 0
        self.final_given = False
        self.repl: Repl | None = None
        self._subs = 0

    async def _call(
        self,
        call_id: str,
        parent: str | None,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
    ) -> NestedReply:
        max_tokens = self._home.config.max_output_tokens
        body: JsonValue = {
            "model": model,
            "system": system,
            "messages": [dict(m) for m in messages],
            "max_tokens": max_tokens,
        }
        chars = len(system) + sum(len(m["content"]) for m in messages)
        asked = NestedRequest(
            call_id=call_id,
            parent_id=parent,
            model=model,
            request_hash=request_hash(body),
            estimate_usd=self._target.estimate(model, chars, max_tokens),
        )
        reply = await self._calls.call(
            asked,
            lambda: self._client.complete(
                model=model, system=system, messages=messages, max_tokens=max_tokens
            ),
        )
        self._trace.write("call", {"model": model, "call_id": call_id, "parent_id": parent})
        self._trace.write("reply", {"call_id": call_id, "text": reply.text})
        return reply

    async def run(self, repl: Repl, workdir: Path, context: str, question: str) -> str:
        self.repl = repl
        config = self._home.config
        messages: list[dict[str, str]] = [
            {
                "role": "user",
                "content": (
                    f"{question}\n\nThe context is the REPL variable `context`: "
                    f"{len(context)} characters. You have not looked at it yet."
                ),
            }
        ]
        try:
            for turn in range(1, config.max_iterations + 1):
                self.iterations = turn
                self._subs = 0
                reply = await self._call(
                    str(turn), None, self._target.models[0], self._home.instruction, messages
                )
                messages.append({"role": "assistant", "content": reply.text})
                shown: list[str] = []
                for code in code_blocks(reply.text):
                    shown.append(await self._exec(code, str(turn), workdir, context))
                final = final_answer(reply.text)
                if final is not None:
                    kind, said = final
                    if kind == "text":
                        self.final_given = True
                        return said
                    assert self.repl is not None
                    value, error = await self.repl.get(said)
                    if value is not None:
                        self.final_given = True
                        return value
                    shown.append(f"FINAL_VAR({said}): {error}")
                if not shown:
                    shown.append(
                        "No ```repl block and no FINAL answer. Write code, or answer with "
                        "FINAL(...) or FINAL_VAR(...) on a line of its own."
                    )
                messages.append(
                    {"role": "user", "content": _cut("\n\n".join(shown), config.output_chars)}
                )
        except LoopStopped as stop:
            self._trace.write("stopped", {"cap": stop.cap, "reason": str(stop)})
        return ""

    async def _exec(self, code: str, turn: str, workdir: Path, context: str) -> str:
        assert self.repl is not None
        stopped: list[LoopStopped] = []

        async def query(prompt: str) -> str:
            self._subs += 1
            try:
                reply = await self._call(
                    f"{turn}.{self._subs}",
                    turn,
                    self._target.models[1],
                    "",
                    [{"role": "user", "content": prompt}],
                )
            except LoopStopped as stop:
                stopped.append(stop)
                raise
            return reply.text

        self._trace.write("tool_use", {"name": "repl", "input": {"code": code}})
        result = await self.repl.run(code, query, timeout_s=self._home.config.exec_timeout_s)
        self._trace.write(
            "tool_result",
            {"name": "repl", "is_error": result.error is not None, "output": result.stdout},
        )
        error = result.error
        if result.timed_out:
            self.repl = await self._target.start_repl(workdir, context, self.repl.confined)
            error = f"{error}; a new REPL holds `context`, and your other variables are gone"
        if stopped:
            raise stopped[0]
        said = result.stdout + (f"\n{error}" if error else "")
        return said.strip() or "(no output)"
