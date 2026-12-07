"""One confined child process: its own session, a deadline, and nothing left behind.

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
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

__all__ = [
    "GUARDED",
    "GUARD_LOG",
    "SANDBOX_EXEC",
    "ChildExit",
    "kill_tree",
    "run_child",
    "seatbelt_available",
    "seatbelt_profile",
    "stragglers",
    "write_guard",
]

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


def seatbelt_available() -> bool:
    return sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK)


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
    only, for a child that must run offline."""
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
        '(deny file-read* (subpath "/Users"))',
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
) -> ChildExit:
    """Run ``argv`` to its end or to ``timeout_s``, handing each stdout line to ``on_line``.
    ``watch`` is asked every ``watch_every_s`` whether to stop the child early; a non-empty
    answer stops it and is returned as ``stopped``. However this returns or raises, no
    process of the child's session is left."""
    process = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=dict(env),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        limit=_STREAM_LIMIT,
    )
    tail: list[str] = []
    stopped = ""

    async def out() -> None:
        assert process.stdout is not None
        async for raw in process.stdout:
            on_line(raw.decode("utf-8", "replace").rstrip("\n"))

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
