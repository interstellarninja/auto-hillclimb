"""One confined child process: its own session, a deadline, and nothing left behind. Used by
every target that starts its harness as a process.

confinement   on macOS the child runs under ``sandbox-exec`` with a profile that lets it
              write only inside its throwaway root and the case folder, read nothing under
              ``/Users`` but what it is given, reach the network on port 443 only, and not
              execute the programs that register something persistent
guard         the same programs are shadowed on ``PATH`` by scripts that fail and leave a
              line in a log, so an attempt is seen and reported even where there is no
              sandbox
end of life   the child is the leader of its own session; when the run ends, times out or
              is cancelled, the whole group is terminated, then killed, and any process
              still naming the throwaway root is killed too

And the steps every process target takes around that child, written once:

    use_sandbox      whether a run is confined, from the ``sandbox`` option
    program_roots    the folders a program's install lives in, for the profile's reads
    confine          an argv wrapped in ``sandbox-exec`` with a profile written to the root
    deadlines        the kill deadline under the engine's timeout, and the agent's own budget
    read_guard       what the guard scripts recorded
    stop_word        how the child ended, as the trace's ``outcome`` record says it
    exit_error       the failure every process target reads the same way, in order
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from auto_hillclimb.core.errors import ClimbRefused, TargetError

__all__ = [
    "GUARDED",
    "GUARD_LOG",
    "KILL_MARGIN_S",
    "SANDBOX_EXEC",
    "SANDBOX_MODES",
    "ChildExit",
    "Sandbox",
    "alive",
    "confine",
    "deadlines",
    "exit_error",
    "kill_tree",
    "program_roots",
    "read_guard",
    "run_budget",
    "run_child",
    "sandbox_option",
    "seatbelt_available",
    "seatbelt_profile",
    "stop_word",
    "stragglers",
    "use_sandbox",
    "write_guard",
]

#: ``auto`` confines the child where ``sandbox-exec`` exists; ``seatbelt`` requires it;
#: ``none`` never confines.
Sandbox = Literal["auto", "seatbelt", "none"]
SANDBOX_MODES: Final[tuple[Sandbox, ...]] = ("auto", "seatbelt", "none")
#: The adapter kills its child this long before the engine's timeout.
KILL_MARGIN_S: Final = 5.0
#: A harness with its own run budget ends its turn this share of the deadline (at most
#: ``_BUDGET_MARGIN_MAX_S``) before the adapter would kill it, so a slow run still reports.
_BUDGET_MARGIN: Final = 0.1
_BUDGET_MARGIN_MAX_S: Final = 60.0

SANDBOX_EXEC: Final = "/usr/bin/sandbox-exec"
GUARD_LOG: Final = "tripped.log"
#: Programs that can register a job, an agent, a login item or a schedule, read the
#: keychain, or hand work to another application. Name on ``PATH`` to where it really lives.
GUARDED: Final[Mapping[str, tuple[str, ...]]] = {
    "launchctl": ("/bin/launchctl",),
    "crontab": ("/usr/bin/crontab",),
    "at": ("/usr/bin/at",),
    "batch": ("/usr/bin/batch",),
    "osascript": ("/usr/bin/osascript",),
    "security": ("/usr/bin/security",),
    "open": ("/usr/bin/open",),
    "defaults": ("/usr/bin/defaults",),
    "systemctl": ("/usr/bin/systemctl", "/bin/systemctl"),
}
_GRACE_S: Final = 2.0
_STDERR_LINES: Final = 40
_STREAM_LIMIT: Final = 32 * 1024 * 1024


@dataclass(frozen=True)
class ChildExit:
    returncode: int | None
    timed_out: bool
    #: Why the caller's watcher stopped the child early, or "".
    stopped: str
    stderr_tail: tuple[str, ...]


def stop_word(exit_: ChildExit) -> str:
    """How the child ended: the watcher's reason, ``timeout`` or ``ended``."""
    return exit_.stopped or ("timeout" if exit_.timed_out else "ended")


def exit_error(exit_: ChildExit, tripped: Sequence[str], deadline_s: float) -> str | None:
    """The failures every process target reads the same way, in this order: the guard
    tripped, the deadline passed, the watcher stopped it (no error: ""). None: none of these,
    and the adapter reads its harness's own result next."""
    if tripped:
        return f"the agent's process tried to run: {'; '.join(tripped)[:300]}"
    if exit_.timed_out:
        return f"killed at its deadline of {deadline_s:g}s"
    if exit_.stopped:
        return ""
    return None


def seatbelt_available() -> bool:
    return sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK)


def sandbox_option(options: Mapping[str, object]) -> Sandbox:
    """``target_options.sandbox``: one of `SANDBOX_MODES`, ``auto`` when absent."""
    value = options.get("sandbox", "auto")
    for mode in SANDBOX_MODES:
        if value == mode:
            return mode
    raise ClimbRefused("target_options.sandbox is auto, seatbelt or none")


def use_sandbox(mode: Sandbox) -> bool:
    """Whether a run is confined. ``seatbelt`` where there is no ``sandbox-exec`` is a
    `TargetError`."""
    if mode == "none":
        return False
    if seatbelt_available():
        return True
    if mode == "seatbelt":
        raise TargetError(f"the sandbox was asked for and {SANDBOX_EXEC} is not here", usage=())
    return False


def alive(pid: int) -> bool:
    """Whether a process with this id exists (one owned by another user counts)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def program_roots(program: Path | str) -> list[Path]:
    """The install a program belongs to: the folder above its own, as named and as resolved
    through any link (``<prefix>/bin/node`` gives ``<prefix>``)."""
    named = Path(os.path.abspath(program))
    return [named.parent.parent, Path(os.path.realpath(named)).parent.parent]


def confine(
    argv: Sequence[str],
    root: Path,
    *,
    writable: Sequence[Path],
    readable: Sequence[Path],
    network: Literal["https", "loopback"] = "https",
) -> list[str]:
    """``argv`` run under ``sandbox-exec`` with a profile written to ``<root>/profile.sb``.
    A readable path that does not exist is left out."""
    profile = root / "profile.sb"
    profile.write_text(
        seatbelt_profile(
            writable=writable,
            readable=[path for path in readable if path.exists()],
            network=network,
        ),
        "utf-8",
    )
    return [SANDBOX_EXEC, "-f", str(profile), *argv]


def deadlines(timeout_s: float) -> tuple[float, float]:
    """The adapter's kill deadline, ``KILL_MARGIN_S`` under the engine's timeout, and the run
    budget a harness with a budget of its own is given, a margin under that."""
    deadline_s = max(timeout_s - KILL_MARGIN_S, 1.0)
    return deadline_s, run_budget(deadline_s)


def run_budget(deadline_s: float) -> float:
    return deadline_s - min(deadline_s * _BUDGET_MARGIN, _BUDGET_MARGIN_MAX_S)


def read_guard(log: Path) -> list[str]:
    """The guarded programs the run called, one line each, as the guard log has them."""
    return log.read_text("utf-8", "replace").splitlines() if log.is_file() else []


def _quoted(path: Path | str) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def seatbelt_profile(
    *,
    writable: Sequence[Path],
    readable: Sequence[Path],
    read_only: Sequence[Path] = (),
    network: Literal["https", "loopback"] = "https",
) -> str:
    """A sandbox profile for one case. Paths must already be resolved: the kernel compares
    real paths. ``network``: ``https`` is outbound port 443 only; ``loopback`` is this machine
    only, for a child that must run offline. A read refused under ``/Users`` fails with
    ``EACCES`` ("Permission denied"), as an unreadable folder does outside the sandbox."""
    reach = (
        '(allow network-outbound (remote tcp "*:443") (literal "/private/var/run/mDNSResponder"))'
        if network == "https"
        else '(allow network* (local ip "localhost:*") (remote ip "localhost:*"))'
    )
    write = " ".join(f"(subpath {_quoted(path)})" for path in writable)
    read = " ".join(
        f"({'subpath' if path.is_dir() else 'literal'} {_quoted(path)})"
        for path in (*writable, *readable)
    )
    frozen = " ".join(f"(subpath {_quoted(path)})" for path in read_only)
    programs = " ".join(
        f"(literal {_quoted(path)})" for paths in GUARDED.values() for path in paths
    )
    lines = [
        "(version 1)",
        "(allow default)",
        '(deny file-write* (subpath "/"))',
        f'(allow file-write* {write} (literal "/dev/null") (literal "/dev/dtracehelper"))',
        *([f"(deny file-write* {frozen})"] if frozen else []),
        # EACCES, not the sandbox's own EPERM: a refused read is told to the harness as an
        # unreadable folder is told to a person, so its tools read a skipped path, not a fault.
        '(deny file-read* (subpath "/Users") (with errno EACCES))',
        '(allow file-read-metadata (subpath "/Users"))',
        f"(allow file-read* {read})",
        f"(deny process-exec {programs})",
        "(deny network*)",
        reach,
        "(allow system-socket)",
    ]
    return "\n".join(lines) + "\n"


def write_guard(folder: Path) -> Path:
    """Scripts named like the guarded programs. Each fails and records that it was called."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / GUARD_LOG
    for name in GUARDED:
        script = folder / name
        script.write_text(
            f'#!/bin/sh\necho "{name} $*" >> {_quoted(log)}\n'
            f'echo "{name}: refused in this run" >&2\nexit 126\n',
            "utf-8",
        )
        script.chmod(0o700)
    return log


def stragglers(marker: str) -> list[int]:
    """Processes, other than this one, whose command line names ``marker``."""
    try:
        done = subprocess.run(
            ["/usr/bin/pgrep", "-f", marker],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    own = {os.getpid(), os.getppid()}
    return [int(pid) for pid in done.stdout.split() if pid.isdigit() and int(pid) not in own]


def _signal_group(pid: int, signum: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signum)


def kill_tree(pid: int, marker: str | None = None) -> list[int]:
    """Kill the session ``pid`` leads and, with ``marker``, any process still naming it.
    Returns what had to be killed by marker: processes that had left the session."""
    _signal_group(pid, signal.SIGKILL)
    escaped = stragglers(marker) if marker else []
    for other in escaped:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(other, signal.SIGKILL)
    return escaped


async def run_child(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    timeout_s: float,
    on_line: Callable[[str], None],
    watch: Callable[[], str] | None = None,
    watch_every_s: float = 5.0,
    marker: str | None = None,
    answer: Callable[[str], Awaitable[str | None]] | None = None,
    stdin_text: str | None = None,
) -> ChildExit:
    """Run ``argv`` to its end or to ``timeout_s``, handing each stdout line to ``on_line``.
    ``watch`` is asked every ``watch_every_s`` whether to stop the child early; a non-empty
    answer stops it and is returned as ``stopped``. ``answer``, when given, is asked with each
    stdout line after ``on_line``; what it returns is written to the child's stdin as one line
    (None: nothing). ``stdin_text`` is written to the child's stdin at start and the stream
    closed (a harness that reads its task from stdin). Without either the child's stdin is
    empty. However this returns or raises,
    no process of the child's session is left."""
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=dict(env),
        stdin=(
            asyncio.subprocess.DEVNULL
            if answer is None and stdin_text is None
            else asyncio.subprocess.PIPE
        ),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        limit=_STREAM_LIMIT,
    )
    tail: list[str] = []
    stopped = ""
    if stdin_text is not None and process.stdin is not None:
        process.stdin.write(stdin_text.encode("utf-8") + b"\n")
        with contextlib.suppress(OSError):
            await process.stdin.drain()
        process.stdin.close()

    async def out() -> None:
        assert process.stdout is not None
        async for raw in process.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            on_line(line)
            said = await answer(line) if answer is not None else None
            if said is not None and process.stdin is not None:
                process.stdin.write(said.encode("utf-8") + b"\n")
                await process.stdin.drain()

    async def err() -> None:
        assert process.stderr is not None
        async for raw in process.stderr:
            tail.append(raw.decode("utf-8", "replace").rstrip("\n"))
            del tail[:-_STDERR_LINES]

    async def watcher() -> None:
        nonlocal stopped
        while watch is not None:
            await asyncio.sleep(watch_every_s)
            stopped = watch()
            if stopped:
                _signal_group(process.pid, signal.SIGTERM)
                return

    async def whole() -> None:
        await asyncio.gather(out(), err())
        await process.wait()

    watching = asyncio.ensure_future(watcher())
    timed_out = False
    try:
        await asyncio.wait_for(whole(), timeout_s)
    except TimeoutError:
        timed_out = True
    finally:
        watching.cancel()
        if process.returncode is None:
            _signal_group(process.pid, signal.SIGTERM)
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(process.wait()), _GRACE_S)
        # The leader may be gone while something it started lives on in its session.
        kill_tree(process.pid, marker)
        if process.returncode is None:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(process.wait())
    return ChildExit(process.returncode, timed_out, stopped, tuple(tail))
