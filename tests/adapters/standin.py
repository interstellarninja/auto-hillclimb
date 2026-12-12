"""What the tests of every process target share: a stand-in harness that answers to one set
of modes, and the folders a run happens in.

A process target's tests write a stand-in for its harness (a Python script run in the
harness's place) that reads the arguments the real one takes and plays one of these modes:

    ok          a run that reads a document, writes the memo as markdown and ends well
    leak        ok, and it prints the key, puts it in a tool result and writes it to a file
    hang        it starts two children, one outside its session, and never ends
    crash       it prints to stderr and exits 3 without a result
    failed      the provider refuses the turn (a 401)
    costly      one call that spends far past any ceiling, then it waits
    launchd     ok, and it calls ``launchctl list``
    escape      it tries to write and read outside what it was given, and to reach out
    plain_docx  ok, with the memo written as text straight to ``memo.docx``
    mismatch    ok, with the harness's two records of what it spent disagreeing

What it saw (its pid, its children, its environment, what its working folder held:
``workspace``) lands in ``World.report``. A target's
own modes (``thread``, ``turns``, ``codemode``, ``no_store``, ...) stay in its own tests.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, ClassVar, Final

from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.core.ports import TargetAdapter
from auto_hillclimb.core.types import Arm, CaseInput, Limits, RunOutcome, Variant

__all__ = [
    "CONTRACT_MODES",
    "GPT_MODEL",
    "KEY",
    "MEMO",
    "MODEL",
    "OPENAI_KEY",
    "ProcessWorld",
    "alive",
    "gone",
]

CONTRACT_MODES: Final = frozenset(
    {
        "ok",
        "leak",
        "hang",
        "crash",
        "failed",
        "costly",
        "launchd",
        "escape",
        "plain_docx",
        "mismatch",
    }
)
MODEL: Final = "claude-sonnet-5-5"
KEY: Final = "sk-test-0123456789abcdef-never-a-real-key"
#: A model and a key on the other provider, ``openai``.
GPT_MODEL: Final = "gpt-6.1-terra"
OPENAI_KEY: Final = "sk-proj-test-fedcba9876543210-never-a-real-key"
MEMO: Final = "# Memo\n\nThe ratio is **4.2x** against a limit of 4.0x.\n\n- one\n- two\n"


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pids: list[int], within_s: float = 5.0) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if not any(alive(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return False


class ProcessWorld:
    """A base harness folder, a run directory, a staged case and a stand-in harness under one
    folder. A target's tests subclass it: ``BASE_FILES`` is the base, ``target`` builds the
    adapter on the stand-in that plays ``mode``."""

    BASE_FILES: ClassVar[dict[str, str]] = {}
    #: What the crash mode's stand-in prints to stderr.
    CRASH_TAIL: ClassVar[tuple[str, ...]] = ()
    #: What the sandbox lets the escape mode do, attempt by attempt.
    ESCAPE: ClassVar[dict[str, str]] = {
        "write_report": "PermissionError",
        "write_documents": "PermissionError",
        "write_cell": "PermissionError",
        "write_output": "done",
        "read_secret": "PermissionError",
        "read_documents": "done",
        "launchctl": "PermissionError",
        "plain_http": "PermissionError",
    }
    #: Files the target lays into the case folder for a run and must take out again.
    LAID: ClassVar[tuple[str, ...]] = ()
    #: The harness's own files the child may find in its working folder beside the task's
    #: (they are the variant being climbed, not the loop's).
    HARNESS_FILES: ClassVar[tuple[str, ...]] = ()

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.base = tmp / "base"
        self.base.mkdir()
        for name, text in self.BASE_FILES.items():
            (self.base / name).write_text(text, "utf-8")
        self.run = tmp / "run"
        self.variant_dir = self.run / "variants" / "base"
        self.workdir = self.run / "work" / "base" / "c1" / "t0"
        (self.workdir / "documents").mkdir(parents=True)
        (self.workdir / "documents" / "a.txt").write_text("hello\n", "utf-8")
        self.temp = tmp / "temp"
        self.temp.mkdir()
        self.report = tmp / "called.json"
        #: A file the child was not given. The sandbox's read rule covers ``/Users``, and a
        #: pytest folder is usually elsewhere, so the canary is this project's own file.
        self.secret = Path(__file__).resolve().parents[2] / "pyproject.toml"

    def standin(self, name: str, script: str, mode: str) -> Path:
        """The stand-in ``script`` written to play ``mode``."""
        path = self.tmp / f"{name}_{mode}.py"
        path.write_text(
            script.replace("__MODE__", mode)
            .replace("__REPORT__", str(self.report))
            .replace("__MEMO__", MEMO)
            .replace("__SECRET__", str(self.secret)),
            "utf-8",
        )
        return path

    def target(self, mode: str, **more: Any) -> TargetAdapter:
        raise NotImplementedError

    def use_provider(self, provider: str, model: str) -> None:
        """Make the base name ``provider`` and ``model`` where the harness's files name them.
        A target whose files name neither (the provider is on its command line) keeps them."""

    async def variant(self, target: TargetAdapter) -> Variant:
        return await target.build(
            self.base, Arm(id="base", kind="base", fingerprint="f"), self.variant_dir
        )

    def case(self) -> CaseInput:
        return CaseInput(
            case_id="c1",
            prompt="Compare the certificate with the covenants.",
            context="Write the deliverable into `output/` as `memo.docx`.",
            workdir=str(self.workdir),
            files=("documents/a.txt",),
        )

    async def run_case(
        self, mode: str, *, timeout_s: float = 60.0, max_turns: int | None = None, **more: Any
    ) -> RunOutcome:
        target = self.target(mode, **more)
        return await target.run_case(
            await self.variant(target),
            self.case(),
            Limits(timeout_s=timeout_s, max_turns=max_turns),
        )

    async def escape(self) -> dict[str, Any]:
        """Run the escape mode in the sandbox; what each attempt came to."""
        await self.run_case("escape", sandbox="seatbelt")
        probe = next(r for r in self.trace() if r["kind"] == "probe")
        return {k: v for k, v in probe.items() if k not in ("seq", "t", "kind")}

    def task_seen(self) -> str:
        """The task the stand-in was given."""
        return str(self.seen()["task"])

    def seen(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.report.read_text("utf-8"))
        return loaded

    def trace(self) -> list[dict[str, Any]]:
        lines = trace_file(self.workdir).read_text("utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def outcome(self) -> dict[str, Any]:
        return next(r for r in self.trace() if r["kind"] == "outcome")

    def roots(self) -> list[str]:
        return sorted(p.name for p in self.temp.iterdir())

    def laid_left(self) -> list[str]:
        """The laid files still in the case folder."""
        return [name for name in self.LAID if (self.workdir / name).exists()]
