"""The parent's side of the RLM's REPL: one confined child process per run (`repl_child.py`).

The child holds the context as the variable ``context`` and runs the model's code. Its
``llm_query`` calls come back here as requests, so every model call is made by this process,
through the engine's choke point, never by the child. The child is held in twice: by its own
audit hook, and, where ``sandbox-exec`` exists and the target's ``sandbox`` option allows it,
by a macOS sandbox profile (`repl_profile`) that lets it write and read only the case folder
(and read its own interpreter and the system's libraries), run no other program and reach no
network at all. Its whole session is killed when the run ends.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from auto_hillclimb.adapters.common.process import SANDBOX_EXEC, kill_tree
from auto_hillclimb.core.errors import TargetError

__all__ = ["CHILD_PATH", "REPL_ROOT_PREFIX", "ExecResult", "Repl", "confined_argv", "repl_profile"]

CHILD_PATH: Final = Path(__file__).with_name("repl_child.py")
#: The throwaway folder a confined REPL's sandbox profile is written to.
REPL_ROOT_PREFIX: Final = "ahc-rlm-repl-"
_STREAM_LIMIT: Final = 64 * 1024 * 1024
#: What the interpreter needs to read of the system to start: its libraries and the dyld cache,
#: devices, and the time zone data.
_SYSTEM_READS: Final = (
    Path("/System"),
    Path("/usr/lib"),
    Path("/usr/share"),
    Path("/private/var/db/dyld"),
    Path("/private/var/db/timezone"),
    Path("/dev"),
)
_GRACE_S: Final = 2.0


def repl_profile(case: Path, program: Path) -> str:
    """The macOS sandbox profile of one REPL: no network; no program run but the interpreter;
    writes in the case folder only; reads of the case folder, the REPL's script, the
    interpreter's install and the system's own libraries only (metadata anywhere, which path
    lookups need). Paths must be resolved: the kernel compares real paths."""
    install = program.parent.parent
    # A macOS framework build (python.org's, and CI's) starts by re-running itself as the app
    # inside its install; that one program may run too.
    app = install / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
    programs = " ".join(f"(literal {_quoted(path)})" for path in (program, *[app][: app.is_file()]))
    reads = " ".join(f"(subpath {_quoted(path)})" for path in (case, install, *_SYSTEM_READS))
    return (
        "\n".join(
            [
                "(version 1)",
                "(allow default)",
                '(deny file-write* (subpath "/"))',
                f'(allow file-write* (subpath {_quoted(case)}) (literal "/dev/null"))',
                '(deny file-read* (subpath "/"))',
                "(allow file-read-metadata)",
                f"(allow file-read* {reads} (literal {_quoted(CHILD_PATH.resolve())}))",
                '(allow file-read* (literal "/"))',
                "(deny process-exec)",
                f"(allow process-exec {programs})",
                "(deny process-fork)",
                "(deny network*)",
            ]
        )
        + "\n"
    )


def confined_argv(argv: list[str], case: Path, root: Path, program: Path) -> list[str]:
    """``argv`` (whose program is ``program``, resolved) under `repl_profile`, the profile
    written to ``root``."""
    profile = root / "profile.sb"
    profile.write_text(repl_profile(case, program), "utf-8")
    return [SANDBOX_EXEC, "-f", str(profile), *argv]


def _quoted(path: Path | str) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


@dataclass(frozen=True)
class ExecResult:
    stdout: str
    error: str | None
    timed_out: bool = False


class Repl:
    """One REPL child. ``start`` it, ``run`` code in it, ``get`` a variable, ``close`` it."""

    def __init__(
        self, process: asyncio.subprocess.Process, root: Path | None, confined: bool
    ) -> None:
        self._process = process
        self._root = root
        self.confined = confined

    @classmethod
    async def start(
        cls,
        workdir: Path,
        context: str,
        *,
        confined: bool,
        python: Path | None = None,
        temp_parent: Path | None = None,
    ) -> Repl:
        # The install itself, not a virtual environment's link to it: the REPL needs only the
        # standard library, and its sandbox reads only that install.
        program = Path(os.path.realpath(python or sys.executable))
        case = workdir.resolve()
        argv = [str(program), "-I", "-S", str(CHILD_PATH.resolve()), str(case)]
        root: Path | None = None
        if confined:
            root = Path(tempfile.mkdtemp(prefix=REPL_ROOT_PREFIX, dir=temp_parent)).resolve()
            argv = confined_argv(argv, case, root, program)
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=case,
            env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"},
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            limit=_STREAM_LIMIT,
        )
        repl = cls(process, root, confined)
        try:
            await repl._send({"op": "init", "context": context})
            ready = await asyncio.wait_for(repl._receive(), 30.0)
        except BaseException:
            await repl.close()
            raise
        if ready.get("op") != "ready":
            await repl.close()
            raise TargetError(f"the REPL did not start: {ready}", usage=())
        return repl

    @property
    def pid(self) -> int:
        return self._process.pid

    async def _send(self, message: dict[str, Any]) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        await self._process.stdin.drain()

    async def _receive(self) -> dict[str, Any]:
        assert self._process.stdout is not None
        line = await self._process.stdout.readline()
        if not line:
            tail = await self._stderr()
            raise TargetError(f"the REPL ended{': ' + tail if tail else ''}", usage=())
        loaded = json.loads(line)
        return loaded if isinstance(loaded, dict) else {}

    async def _stderr(self) -> str:
        if self._process.stderr is None:
            return ""
        with contextlib.suppress(TimeoutError):
            said = await asyncio.wait_for(self._process.stderr.read(4000), 0.5)
            return said.decode("utf-8", "replace").strip()
        return ""

    async def run(
        self,
        code: str,
        query: Callable[[str], Awaitable[str]],
        *,
        timeout_s: float,
    ) -> ExecResult:
        """Run ``code``; each ``llm_query`` it makes is answered by ``query`` (an exception it
        raises reaches the code as ``RuntimeError``). Past ``timeout_s`` the REPL is killed and
        the result says so: it cannot be used again."""

        async def converse() -> ExecResult:
            await self._send({"op": "exec", "code": code})
            while True:
                message = await self._receive()
                if message.get("op") == "llm_query":
                    try:
                        text = await query(str(message.get("prompt", "")))
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        await self._send({"op": "reply", "error": str(exc) or type(exc).__name__})
                        continue
                    await self._send({"op": "reply", "text": text})
                elif message.get("op") == "result":
                    error = message.get("error")
                    return ExecResult(str(message.get("stdout", "")), error and str(error))

        try:
            return await asyncio.wait_for(converse(), timeout_s)
        except TimeoutError:
            await self.close()
            return ExecResult("", f"the code ran past {timeout_s:g}s and the REPL was ended", True)

    async def get(self, name: str) -> tuple[str | None, str | None]:
        """A variable's text, or why there is none."""
        await self._send({"op": "get", "name": name})
        message = await asyncio.wait_for(self._receive(), 30.0)
        if message.get("error"):
            return None, str(message["error"])
        return str(message.get("text", "")), None

    async def close(self) -> None:
        """End the child's whole session and remove its profile folder, whatever happened."""
        process = self._process
        if process.returncode is None and process.stdin is not None:
            with contextlib.suppress(Exception):
                process.stdin.close()
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(process.wait()), _GRACE_S)
        kill_tree(process.pid, str(self._root) if self._root else None)
        if process.returncode is None:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(process.wait())
        if self._root is not None:
            shutil.rmtree(self._root, ignore_errors=True)
