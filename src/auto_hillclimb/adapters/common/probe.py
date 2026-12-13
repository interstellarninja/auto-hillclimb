"""The machine-cleanliness probe a process target is run through before any real call.

It runs the real harness through the real adapter, with a key that cannot work, so every run
reaches the provider and is refused. Before and after, it reads what is registered with
launchd, the login agents folder, the crontab, the harness's processes, the temp folder's
throwaway roots and whatever the target adds, and prints what changed. It spends nothing. A
probe passes (status 0) when every run was refused by the provider, nothing new is in any
reading, and the fake key is in no file of the run directory.

Each target's example calls `run_probe` with its own target and readings
(``examples/*/probe_fake_key.py``), on either provider: `FAKE_KEYS` holds a key in each
provider's format, and `provider_home` copies a home pinned to one provider over to another.
macOS only: it reads ``launchctl``.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.providers import Provider
from auto_hillclimb.adapters.common.trace import TRACE_FILE
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import Conversing, Preflight, TargetAdapter, UserSimulator
from auto_hillclimb.core.types import Arm, CaseInput, Limits

__all__ = [
    "FAKE_KEY",
    "FAKE_KEYS",
    "SHELL_PROFILES",
    "folder_entries",
    "profile_hashes",
    "provider_home",
    "run_probe",
    "said",
    "snapshot",
]

#: A key in the provider's format that no account holds.
FAKE_KEY: Final = "sk-ant-api03-" + "FAKE" * 8 + "-0000"
FAKE_KEYS: Final[Mapping[Provider, str]] = {
    "anthropic": FAKE_KEY,
    "openai": "sk-proj-" + "FAKE" * 12 + "-0000",
    "localai": "local-" + "FAKE" * 8,
}
SHELL_PROFILES: Final = (".zshrc", ".zprofile", ".zshenv", ".bashrc", ".bash_profile", ".profile")

Reading = Callable[[], set[str]]


def said(*argv: str) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    return done.stdout


def folder_entries(folder: Path) -> Reading:
    return lambda: {p.name for p in folder.iterdir()} if folder.is_dir() else set()


def profile_hashes(home: Path, names: Sequence[str] = SHELL_PROFILES) -> Reading:
    return lambda: {
        f"{name} {hashlib.sha256((home / name).read_bytes()).hexdigest()[:16]}"
        for name in names
        if (home / name).is_file()
    }


def provider_home(home: Path, into: Path, file: str, edit: Callable[[str], str]) -> Path:
    """A copy of ``home`` under ``into`` with ``file`` rewritten by ``edit``: the same home
    pinned to another provider and model. The original is never changed."""
    copy = into / home.name
    shutil.copytree(home, copy)
    (copy / file).write_text(edit((copy / file).read_text("utf-8")), "utf-8")
    return copy


def snapshot(
    who: str, processes: str, root_prefix: str, extra: Mapping[str, Reading]
) -> dict[str, set[str]]:
    jobs = {line.split("\t")[-1] for line in said("launchctl", "list").splitlines()}
    temp = Path(tempfile.gettempdir())
    return {
        # Spotlight's workers come and go on their own.
        "launchd jobs": {job for job in jobs if "mdworker" not in job},
        "login agents": folder_entries(Path.home() / "Library" / "LaunchAgents")(),
        "crontab": set(said("crontab", "-l").splitlines()),
        f"{who} processes": {
            line for line in said("pgrep", "-fl", processes).splitlines() if "pgrep" not in line
        },
        "throwaway roots": {p.name for p in temp.glob(f"{root_prefix}*")},
        **{name: read() for name, read in extra.items()},
    }


async def run_probe(
    target: TargetAdapter,
    home: Path,
    *,
    who: str,
    processes: str,
    root_prefix: str,
    runs: int,
    refused: Callable[[str], bool],
    extra: Mapping[str, Reading] | None = None,
    kept: Sequence[str] = (),
    sandboxed: bool = False,
    fake_key: str = FAKE_KEY,
    user: Callable[[], UserSimulator] | None = None,
    thread: str | None = None,
) -> int:
    """Probe ``target`` (built from ``home``, given ``fake_key``) ``runs`` times. ``refused``
    says whether a run's error is the provider's refusal; ``kept`` names readings where an
    entry that went is also a change; ``sandboxed``: every run's trace must say it ran in the
    macOS sandbox; ``fake_key``: the key the target was given (`FAKE_KEYS`), which no file of
    the run may hold. ``user`` (mode interactive): each run is a conversation (`Conversing`)
    with a fresh simulated user, on a case whose context is ``thread``. Prints what it found;
    returns the exit status."""
    readings = dict(extra or {})
    before = snapshot(who, processes, root_prefix, readings)
    with tempfile.TemporaryDirectory(prefix="ahc-probe-") as folder:
        run = Path(folder).resolve()
        variant = await target.build(
            home, Arm(id="base", kind="base", fingerprint="f"), run / "variants" / "base"
        )
        if isinstance(target, Preflight):
            await target.preflight(variant)
        count = 0
        for index in range(runs):
            workdir = run / "work" / f"t{index}"
            (workdir / "documents").mkdir(parents=True)
            (workdir / "documents" / "note.txt").write_text("hello\n", "utf-8")
            case = CaseInput(
                case_id="probe",
                prompt="Read documents/note.txt.",
                context=thread,
                workdir=str(workdir),
            )
            limits = Limits(timeout_s=120.0)
            try:
                if user is not None:
                    assert isinstance(target, Conversing), "the target cannot hold a conversation"
                    await target.converse(variant, case, limits, user())
                else:
                    await target.run_case(variant, case, limits)
                print(f"run {index + 1}: answered (it should have been refused)")
            except TargetError as exc:
                count += refused(str(exc))
                print(f"run {index + 1}: {exc}")
        leaked = [
            str(path.relative_to(run))
            for path in run.rglob("*")
            if path.is_file() and fake_key.encode() in path.read_bytes()
        ]
        # The `run` record: first in a run's trace, after the user's opening in a conversation.
        confined = [
            path
            for path in run.glob(f"work/*.{TRACE_FILE}")
            if any(
                '"kind": "run"' in line and '"sandbox": "seatbelt"' in line
                for line in path.read_text("utf-8").splitlines()
            )
        ]
    after = snapshot(who, processes, root_prefix, readings)
    clean = count == runs and not leaked and (not sandboxed or len(confined) == runs)
    print(f"\n{count} of {runs} runs reached the provider and were refused")
    if sandboxed:
        print(f"{len(confined)} of {runs} runs were in the macOS sandbox")
    print(f"files of the run directory holding the fake key: {leaked or 'none'}")
    for name, was in before.items():
        new, lost = sorted(after[name] - was), sorted(was - after[name])
        clean = clean and not new and not (lost and name in kept)
        print(f"{name}: {len(was)} before, {len(after[name])} after; new {new}; gone {lost}")
    print("\nclean" if clean else "\nNOT CLEAN")
    return 0 if clean else 1
