"""The Docker command line, for a benchmark that stages a case in a container and a target
that runs its agent inside one. Every command is built by a pure function, so what is asked
of Docker can be read and tested without Docker.

    label      everything this package creates carries ``auto-hillclimb=1``, and a container
               also the process that started it; nothing without the label is ever touched
    secrets    a credential never appears on a command line, in a build or in a container's
               configuration. Commands run with an environment that holds no credential
               (`clean_environment`); the one command that hands a key to a process inside a
               container names the variable (``-e NAME``) and Docker reads its value from the
               environment of that one command
    limits     a container is started with a memory limit, a processor limit and a lifetime
               after which it ends and is removed by Docker itself, whatever became of the
               process that started it
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import tarfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Final

__all__ = [
    "DOCKER",
    "LABEL",
    "OWNER_LABEL",
    "Docker",
    "Done",
    "Volume",
    "clean_environment",
    "docker_available",
    "exec_command",
    "is_secret_name",
    "list_command",
    "owner_alive",
    "remove_command",
    "run_command",
    "stale_containers",
    "tar_bytes",
    "write_tar",
]

DOCKER: Final = "docker"
LABEL: Final = "auto-hillclimb=1"
OWNER_LABEL: Final = "auto-hillclimb.owner"

_SECRET_SUFFIXES: Final = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_ENV_NAME: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TARGET: Final = re.compile(r"^/[A-Za-z0-9_./-]+$")
#: What a command's failure keeps of its output.
_TAIL_CHARS: Final = 2_000


def is_secret_name(name: str) -> bool:
    return name.upper().endswith(_SECRET_SUFFIXES)


def clean_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """``environ`` without any variable named like a credential: what a Docker command that
    builds an image, starts a container or runs a task's own script is run with."""
    source = os.environ if environ is None else environ
    return {name: value for name, value in source.items() if not is_secret_name(name)}


@dataclass(frozen=True)
class Done:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def tail(self) -> str:
        return (self.stderr.strip() or self.stdout.strip())[-_TAIL_CHARS:]


@dataclass(frozen=True)
class Volume:
    """A named Docker volume mounted read-only in a container."""

    name: str
    target: str

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"not a Docker volume name: {self.name!r}")
        if not _TARGET.fullmatch(self.target) or ".." in self.target.split("/"):
            raise ValueError(f"not an absolute path inside a container: {self.target!r}")


def run_command(
    image: str,
    name: str,
    *,
    memory_mb: int,
    cpus: float,
    lifetime_s: float,
    owner: int,
    volumes: Sequence[Volume] = (),
    labels: Mapping[str, str] | None = None,
) -> list[str]:
    """Start ``image`` detached as ``name``, doing nothing for ``lifetime_s`` and then ending.

    The container has a memory limit with no swap beyond it, a processor limit, the default
    bridge network, and no privileges beyond Docker's defaults; ``--rm`` has Docker remove it
    and its anonymous volumes when it ends. The only mounts are ``volumes``, read-only: no
    folder of this machine and no socket is ever mounted.
    """
    if memory_mb < 1 or cpus <= 0 or lifetime_s <= 0:
        raise ValueError("a container needs a memory limit, a processor limit and a lifetime")
    if not _NAME.fullmatch(name):
        raise ValueError(f"not a container name: {name!r}")
    argv = [
        DOCKER,
        "run",
        "--detach",
        "--rm",
        "--name",
        name,
        "--label",
        LABEL,
        "--label",
        f"{OWNER_LABEL}={owner}",
    ]
    for key, value in sorted((labels or {}).items()):
        argv += ["--label", f"{key}={value}"]
    argv += [
        "--memory",
        f"{memory_mb}m",
        "--memory-swap",
        f"{memory_mb}m",
        "--cpus",
        f"{cpus:g}",
    ]
    for volume in volumes:
        argv += ["--mount", f"type=volume,source={volume.name},target={volume.target},readonly"]
    return [*argv, image, "sh", "-c", f"sleep {int(lifetime_s)}"]


def exec_command(
    container: str,
    command: Sequence[str],
    *,
    workdir: str | None = None,
    user: str | None = None,
    env: Mapping[str, str] | None = None,
    pass_env: Sequence[str] = (),
    stdin: bool = False,
) -> list[str]:
    """Run ``command`` in ``container``. ``env`` is written on the command line, so it may
    hold no credential; a credential is named in ``pass_env`` and its value is read by Docker
    from the environment the command is run with."""
    argv = [DOCKER, "exec"]
    if stdin:
        argv.append("--interactive")
    if workdir:
        argv += ["--workdir", workdir]
    if user:
        argv += ["--user", user]
    for key, value in (env or {}).items():
        if not _ENV_NAME.fullmatch(key):
            raise ValueError(f"not an environment variable name: {key!r}")
        if is_secret_name(key):
            raise ValueError(f"{key} looks like a credential: pass it by name, never by value")
        argv += ["--env", f"{key}={value}"]
    for key in pass_env:
        if not _ENV_NAME.fullmatch(key):
            raise ValueError(f"not an environment variable name: {key!r}")
        argv += ["--env", key]
    return [*argv, container, *command]


def remove_command(container: str) -> list[str]:
    """Kill and remove one container and its anonymous volumes."""
    return [DOCKER, "rm", "--force", "--volumes", container]


def list_command() -> list[str]:
    """Every container this package started, running or not: ``<name> <owner>`` per line."""
    return [
        DOCKER,
        "ps",
        "--all",
        "--filter",
        f"label={LABEL}",
        "--format",
        f'{{{{.Names}}}} {{{{.Label "{OWNER_LABEL}"}}}}',
    ]


def owner_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def stale_containers(listing: str, alive: Callable[[int], bool] = owner_alive) -> list[str]:
    """The containers in a `list_command` listing whose owner is a process that no longer
    exists. A container with no owner label is not this package's to judge and is left."""
    stale: list[str] = []
    for line in listing.splitlines():
        name, _, owner = line.strip().partition(" ")
        if name and owner.isdigit() and not alive(int(owner)):
            stale.append(name)
    return stale


def _reset_owner(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def write_tar(folder: Path, out: IO[bytes], *, exclude: Sequence[str] = ()) -> int:
    """Write the files under ``folder`` to ``out`` as one tar stream, owned by root, leaving
    out any folder or file whose name is in ``exclude`` and every symbolic link that leaves
    ``folder``. Returns the number of files written."""
    skipped = frozenset(exclude)
    root = folder.resolve()
    count = 0
    with tarfile.open(fileobj=out, mode="w|") as tar:
        for current, folders, files in os.walk(folder):
            folders[:] = sorted(name for name in folders if name not in skipped)
            here = Path(current)
            for name in [*folders, *sorted(files)]:
                path = here / name
                if name in skipped:
                    continue
                if path.is_symlink() and not path.resolve().is_relative_to(root):
                    continue
                tar.add(
                    path,
                    arcname=path.relative_to(folder).as_posix(),
                    recursive=False,
                    filter=_reset_owner,
                )
                count += path.is_file()
    return count


def tar_bytes(folder: Path, *, exclude: Sequence[str] = ()) -> bytes:
    """A small folder as one tar archive in memory."""
    buffer = io.BytesIO()
    write_tar(folder, buffer, exclude=exclude)
    return buffer.getvalue()


def docker_available() -> bool:
    """True when the Docker command line is here and its daemon answers."""
    if shutil.which(DOCKER) is None:
        return False
    try:
        done = subprocess.run(
            [DOCKER, "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            timeout=20,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


class Docker:
    """Runs Docker commands, each with a timeout and with no credential in its environment."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ = environ

    def run(self, argv: Sequence[str], *, timeout_s: float, stdin: bytes | None = None) -> Done:
        """Run one command to its end or to ``timeout_s``. Never raises for a failed
        command: the caller reads `Done`."""
        try:
            done = subprocess.run(
                list(argv),
                input=stdin,
                stdin=subprocess.DEVNULL if stdin is None else None,
                capture_output=True,
                timeout=timeout_s,
                check=False,
                env=clean_environment(self._environ),
            )
        except subprocess.TimeoutExpired as exc:
            return Done(
                None,
                (exc.stdout or b"").decode("utf-8", "replace"),
                (exc.stderr or b"").decode("utf-8", "replace"),
                timed_out=True,
            )
        except OSError as exc:
            return Done(127, "", str(exc))
        return Done(
            done.returncode,
            done.stdout.decode("utf-8", "replace"),
            done.stderr.decode("utf-8", "replace"),
        )

    def stream_in(
        self, argv: Sequence[str], folder: Path, *, exclude: Sequence[str] = (), timeout_s: float
    ) -> Done:
        """Run ``argv`` with ``folder`` as a tar stream on its standard input (`write_tar`):
        how a large folder is copied into a container without a file in between."""
        try:
            process = subprocess.Popen(
                list(argv),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                env=clean_environment(self._environ),
            )
        except OSError as exc:
            return Done(127, "", str(exc))
        assert process.stdin is not None
        broken = ""
        try:
            write_tar(folder, process.stdin, exclude=exclude)
        except OSError as exc:
            broken = str(exc)
        finally:
            with contextlib.suppress(OSError):
                process.stdin.close()
        try:
            process.wait(timeout_s)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            return Done(None, "", broken, timed_out=True)
        stderr = process.stderr.read().decode("utf-8", "replace") if process.stderr else ""
        return Done(process.returncode, "", stderr or broken)

    def sweep(self) -> list[str]:
        """Remove the containers an earlier, killed process of this package left behind.
        Returns their names."""
        listed = self.run(list_command(), timeout_s=30)
        if not listed.ok:
            return []
        stale = stale_containers(listed.stdout)
        for name in stale:
            self.run(remove_command(name), timeout_s=60)
        return stale
