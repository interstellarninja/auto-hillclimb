"""``doctor``: what this machine has and lacks for a climb, read only.

doctor [--target T] [--benchmark B] [--proposer P] [--provider P] [--json]

One line per check; a failing one carries the exact command that fixes it. Nothing is
installed, no model is called, no probe is run and no proposer's program is started: a key is
checked by its variable's name and its value is never read into the output.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from auto_hillclimb.adapters.benchmarks.lab.fetch import DEFAULT_TAG
from auto_hillclimb.adapters.benchmarks.lab.fetch import cache_root as lab_cache
from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import cache_root as tb_cache
from auto_hillclimb.adapters.common.docker import docker_available
from auto_hillclimb.adapters.common.options import CACHE_DIR
from auto_hillclimb.adapters.common.providers import DEFAULT_PROVIDER, KEY_ENVS, PROVIDERS
from auto_hillclimb.api.command import (
    READ_ONLY,
    Commands,
    ExitCode,
    add_command,
    add_json_flag,
    write_json,
)
from auto_hillclimb.api.compose import BENCHMARK_GROUP, PROPOSER_GROUP, TARGET_GROUP, registered
from auto_hillclimb.api.targets import PROCESS_TARGETS, Place, node_version
from auto_hillclimb.core.status import COMMAND

__all__ = ["Check", "Machine", "add_commands", "run_checks"]

#: The free space below which ``doctor`` fails the disk check: a target's environment and
#: source are a few hundred MB each (the targets' notes).
MIN_FREE_BYTES: Final = 1_000_000_000


class Check(BaseModel):
    """One line of ``doctor``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    ok: bool
    detail: str
    #: The command that fixes it; empty when it passed.
    fix: str = ""
    #: Something to know, neither a pass nor a failure: it never fails the doctor.
    note: bool = False


def _said(argv: Sequence[str]) -> str | None:
    """What a local program prints for its version, or None when it cannot be run."""
    try:
        done = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (done.stdout or done.stderr).strip() if done.returncode == 0 else None


@dataclass
class Machine:
    """What ``doctor`` reads of this machine; a test hands it another."""

    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    python: tuple[int, int, int] = tuple(sys.version_info[:3])  # type: ignore[assignment]
    which: Callable[[str], str | None] = shutil.which
    said: Callable[[Sequence[str]], str | None] = _said
    docker_up: Callable[[], bool] = docker_available
    free_bytes: Callable[[Path], int] = lambda p: shutil.disk_usage(p).free
    importable: Callable[[str], bool] = lambda name: importlib.util.find_spec(name) is not None
    cache: Path = CACHE_DIR


def _python(m: Machine) -> Check:
    version = ".".join(str(n) for n in m.python)
    ok = m.python[:2] >= (3, 12)
    return Check(
        name="python",
        ok=ok,
        detail=f"{version} (3.12 or later)",
        fix="" if ok else "uv python install 3.12 && uv sync",
    )


def _uv(m: Machine) -> Check:
    said = m.said(["uv", "--version"]) if m.which("uv") else None
    return Check(
        name="uv",
        ok=said is not None,
        detail=said or "not found on PATH",
        fix="" if said else "curl -LsSf https://astral.sh/uv/install.sh | sh",
    )


def _place(target: str, place: Place, m: Machine) -> Check:
    path = place.path(m.environ)
    found = path.is_dir() if place.is_dir else path.is_file()
    if found:
        return Check(name=f"{target}: {place.what}", ok=True, detail=str(path))
    fix = f"{COMMAND} target fetch {target}"
    if PROCESS_TARGETS[target].proved_ref is None:
        fix += " --ref REF"
    fix += f"   (or set {place.env} to where it is)"
    if place.only_for:
        return Check(
            name=f"{target}: {place.what}",
            ok=True,
            detail=f"none at {path}; needed only for {place.only_for} ({fix})",
            note=True,
        )
    return Check(name=f"{target}: {place.what}", ok=False, detail=f"none at {path}", fix=fix)


def _node(target: str, m: Machine) -> list[Check]:
    needs = PROCESS_TARGETS[target]
    if needs.node is None or needs.node_range is None:
        return []
    path = needs.node.path(m.environ)
    name = f"{target}: Node"
    wanted = str(needs.node_range)
    fix = (
        f"unpack a Node {wanted} to {path.parent.parent}   (or set {needs.node.env} to a "
        "Node of that version)"
    )
    if not path.is_file():
        return [Check(name=name, ok=False, detail=f"none at {path} ({wanted})", fix=fix)]
    said = m.said([str(path), "--version"]) or ""
    version = node_version(said)
    ok = version is not None and needs.node_range.holds(version)
    return [
        Check(
            name=name,
            ok=ok,
            detail=f"{said or 'no version'} at {path} ({wanted})",
            fix="" if ok else fix,
        )
    ]


def _git(m: Machine) -> Check:
    ok = m.which("git") is not None
    return Check(
        name="git",
        ok=ok,
        detail="found" if ok else "not found on PATH (target fetch needs it)",
        fix="" if ok else "install git (macOS: xcode-select --install)",
    )


def _key(provider: str, why: str, m: Machine) -> Check:
    env = KEY_ENVS[provider]  # type: ignore[index]
    ok = bool(m.environ.get(env))
    return Check(
        name=f"key {env}",
        ok=ok,
        detail=("set" if ok else "not set") + f" ({why}; the value is never read here)",
        fix="" if ok else f"export {env}=<your {provider} key>",
    )


def _docker(why: str, m: Machine) -> Check:
    ok = m.docker_up()
    start = "open -a Docker" if sys.platform == "darwin" else "sudo systemctl start docker"
    return Check(
        name="docker",
        ok=ok,
        detail=("the daemon answers" if ok else "no daemon answered") + f" ({why})",
        fix="" if ok else start,
    )


def _extra(module: str, extra: str, why: str, m: Machine) -> Check:
    ok = m.importable(module)
    return Check(
        name=f"extra {extra}",
        ok=ok,
        detail=("installed" if ok else "not installed") + f" ({why})",
        fix="" if ok else f"uv sync --extra {extra}",
    )


#: A proposer that runs a program of this machine: the program's name on PATH, and the command
#: that installs it. Found on PATH is all ``doctor`` checks: it never starts the program, so
#: its login is not checked.
PROPOSER_PROGRAMS: Final[Mapping[str, tuple[str, str]]] = {
    "claude_code": (
        "claude",
        "npm install -g @anthropic-ai/claude-code   (then run claude once to log in)",
    ),
}


def _proposer(proposer: str, m: Machine) -> list[Check]:
    if proposer not in PROPOSER_PROGRAMS:
        return []
    program, install = PROPOSER_PROGRAMS[proposer]
    path = m.which(program)
    return [
        Check(
            name=f"{proposer}: {program}",
            ok=path is not None,
            detail=(
                f"{path} (its login is not checked here)"
                if path
                else "not found on PATH (the proposer runs it)"
            ),
            fix="" if path else install,
        )
    ]


def _fetched(name: str, path: Path, fix: str) -> Check:
    ok = path.is_dir()
    return Check(
        name=name, ok=ok, detail=("" if ok else "none at ") + str(path), fix="" if ok else fix
    )


def _disk(m: Machine, target: str | None) -> Check:
    """Free space where the target's fetched export lives (the folder its variable names,
    else the cache): another volume than the cache's is the one a fetch and a climb fill.
    A folder not made yet is read at its nearest parent that is."""
    named = None
    if target is not None and target in PROCESS_TARGETS:
        export = next((p for p in PROCESS_TARGETS[target].places if p.is_dir), None)
        named = m.environ.get(export.env) if export is not None else None
    folder = Path(named) if named else m.cache
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    if not folder.exists():
        folder = Path.home()
    free = m.free_bytes(folder)
    ok = free >= MIN_FREE_BYTES
    return Check(
        name="disk",
        ok=ok,
        detail=f"{free / 1e9:.1f} GB free under {folder} (1.0 GB or more)",
        fix="" if ok else f"free space under {folder}: du -sh {m.cache}/* | sort -h",
    )


def run_checks(
    target: str | None,
    benchmark: str | None,
    provider: str,
    machine: Machine,
    proposer: str | None = None,
) -> list[Check]:
    """Every check for ``target``, ``benchmark`` and ``proposer``, in a fixed order."""
    checks = [_python(machine), _uv(machine)]
    if target is not None and target in PROCESS_TARGETS:
        needs = PROCESS_TARGETS[target]
        checks.append(_git(machine))
        checks += [_place(target, place, machine) for place in needs.places]
        checks += _node(target, machine)
        checks.append(_key(provider, f"the {target} agent on {provider}", machine))
        if needs.probe:
            checks.append(
                Check(
                    name=f"{target}: fake-key probe",
                    ok=True,
                    detail=f"not run here; run uv run python {needs.probe} before any real call",
                    note=True,
                )
            )
    if benchmark == "terminal_bench":
        checks.append(_docker("terminal_bench stages every case in a container", machine))
        checks.append(
            _fetched(
                "terminal_bench tasks",
                tb_cache(),
                f"{COMMAND} bench fetch terminal-bench",
            )
        )
    if benchmark == "lab":
        checks.append(_extra("anthropic", "anthropic", "the LAB judge's client", machine))
        checks.append(_key("anthropic", "the LAB judge", machine))
        checks.append(
            _fetched(
                f"lab tasks {DEFAULT_TAG}",
                lab_cache(DEFAULT_TAG),
                f"{COMMAND} bench fetch lab --tasks AREA/TASK ...",
            )
        )
    if benchmark == "env_spec":
        checks.append(_extra("verifiers", "verifiers", "the environment spec's library", machine))
    if proposer is not None:
        checks += _proposer(proposer, machine)
    checks.append(_disk(machine, target))
    return checks


def add_commands(commands: Commands) -> None:
    doctor = add_command(
        commands,
        "doctor",
        "what this machine has and lacks for a target, a benchmark and a proposer, each fix named",
        tag=READ_ONLY,
        example="auto-hillclimb doctor --target hermes --benchmark lab",
    )
    doctor.add_argument(
        "--target",
        choices=sorted(registered(TARGET_GROUP)),
        default=None,
        help="the target to check for",
    )
    doctor.add_argument(
        "--benchmark",
        choices=sorted(registered(BENCHMARK_GROUP)),
        default=None,
        help="the benchmark to check for",
    )
    doctor.add_argument(
        "--proposer",
        choices=sorted(registered(PROPOSER_GROUP)),
        default=None,
        help="the proposer to check for (claude_code: its program on PATH, never started)",
    )
    doctor.add_argument(
        "--provider",
        choices=PROVIDERS,
        default=DEFAULT_PROVIDER,
        help=f"the provider the target's agent runs on, whose key is checked "
        f"(default: {DEFAULT_PROVIDER})",
    )
    add_json_flag(doctor)
    doctor.set_defaults(handler=_doctor)


#: A test replaces it to read another machine.
MACHINE: Callable[[], Machine] = Machine


def _doctor(args: argparse.Namespace) -> int:
    checks = run_checks(args.target, args.benchmark, args.provider, MACHINE(), args.proposer)
    ready = all(c.ok for c in checks)
    if args.json:
        write_json({"ok": ready, "checks": [c.model_dump(mode="json") for c in checks]})
    else:
        for c in checks:
            mark = "note" if c.note else "ok  " if c.ok else "FAIL"
            sys.stdout.write(f"{mark}  {c.name}: {c.detail}\n")
            if c.fix:
                sys.stdout.write(f"      fix: {c.fix}\n")
        sys.stdout.write("ready\n" if ready else "not ready: run each fix above, then again\n")
    return ExitCode.OK if ready else ExitCode.NOT_READY
