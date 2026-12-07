"""A variant of hermes's own source, and hermes's own tests as the check of it.

    surface      under the variant root, beside the home's two files:
                     hermes-src/<path>   a hermes source file an arm may change, or add
                     hermes-ref/<path>   a hermes file the proposer may read and not change
                 both are copied from the pristine export when the base arm is built
    variant      the files under ``hermes-src/`` that differ from the export are the arm's
                 change. With none, the variant runs the pristine export. With some, the
                 export is cloned copy-on-write beside the run's variants (``cp -c`` on
                 macOS, ``--reflink=auto`` elsewhere: a few seconds and next to no disk) and
                 the changed files are laid over the clone. The export is never written to.
    check        hermes's own test files for the touched modules, and any test file the arm
                 adds or changes, are run against the clone by the hermes test environment's
                 interpreter: no key in the environment, no network but the loopback, writes
                 only to a throwaway folder. A failing run refuses the arm before any spend.

A clone is kept for the life of the run directory and reused while its changed files are the
same: a resumed climb neither clones nor tests again.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.targets.hermes.process import (
    SANDBOX_EXEC,
    run_child,
    seatbelt_profile,
)
from auto_hillclimb.core.errors import ArmRefused, TargetError

__all__ = [
    "MARKER",
    "REFERENCE_DIR",
    "SOURCE_DIR",
    "SourceCheck",
    "changed_source",
    "clone_command",
    "ensure_clone",
    "is_test_file",
    "materialise",
    "run_source_tests",
    "source_fingerprint",
    "source_includes",
]

SOURCE_DIR: Final = "hermes-src"
REFERENCE_DIR: Final = "hermes-ref"
#: Written into a finished clone: the fingerprint of what was laid over it and, once the
#: tests have passed against it, what they said.
MARKER: Final = ".auto-hillclimb-variant.json"
_TEST_FILE: Final = re.compile(r"^tests/(?:[^/]+/)*test_[^/]+\.py$")
_TAIL_CHARS: Final = 1_500
_TIMING: Final = re.compile(r" in [0-9.]+s(?: \([0-9:]+\))?")


def source_includes(include: Sequence[str]) -> tuple[str, ...]:
    """The hermes paths the surface names outright (no wildcard): the files that are copied
    from the export when the base arm is built. A wildcard only permits a new file."""
    prefix = f"{SOURCE_DIR}/"
    return tuple(
        pattern[len(prefix) :]
        for pattern in include
        if pattern.startswith(prefix) and not any(ch in pattern for ch in "*?")
    )


def is_test_file(path: str) -> bool:
    return _TEST_FILE.fullmatch(path) is not None


def _inside(root: Path, rel: str) -> Path:
    parts = rel.split("/")
    if rel.startswith("/") or ".." in parts or "" in parts:
        raise TargetError(f"not a path inside hermes's tree: {rel}")
    return root / rel


def materialise(
    export: Path, dest: Path, sources: Sequence[str], references: Sequence[str]
) -> None:
    """Copy the named files of the pristine export into the variant root."""
    for folder, names in ((SOURCE_DIR, sources), (REFERENCE_DIR, references)):
        for rel in names:
            origin = _inside(export, rel)
            if not origin.is_file() or origin.is_symlink():
                raise TargetError(f"the hermes export has no file {rel}")
            target = _inside(dest / folder, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origin, target)


def changed_source(variant_root: Path, export: Path, sources: Sequence[str]) -> dict[str, str]:
    """The files under the variant's ``hermes-src/`` that are not what the export holds, by
    hermes path. An arm that removed a source file is refused: nothing can be laid over."""
    tree = variant_root / SOURCE_DIR
    gone = sorted(rel for rel in sources if not (tree / rel).is_file())
    if gone:
        raise ArmRefused(f"the arm removes hermes source files: {', '.join(gone)}")
    changed: dict[str, str] = {}
    if not tree.is_dir():
        return changed
    for path in sorted(p for p in tree.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = path.relative_to(tree).as_posix()
        text = path.read_text("utf-8")
        origin = export / rel
        if not origin.is_file() or origin.read_text("utf-8") != text:
            changed[rel] = text
    return changed


def source_fingerprint(changed: Mapping[str, str]) -> str:
    body = json.dumps(sorted(changed.items()))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def clone_command(export: Path, dest: Path) -> list[str]:
    """A copy that shares the export's blocks where the file system can."""
    if sys.platform == "darwin":
        return ["/bin/cp", "-cR", str(export), str(dest)]
    return ["cp", "-R", "--reflink=auto", str(export), str(dest)]


def _marker(clone: Path) -> dict[str, str]:
    try:
        found = json.loads((clone / MARKER).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


async def ensure_clone(export: Path, clone: Path, changed: Mapping[str, str]) -> str:
    """Make ``clone`` the export with ``changed`` laid over it. Returns what an earlier check
    of this same clone recorded, or "" when it has not been checked."""
    fingerprint = source_fingerprint(changed)
    marker = _marker(clone)
    if marker.get("fingerprint") == fingerprint:
        return str(marker.get("checks") or "")
    if clone.exists():
        shutil.rmtree(clone)
    clone.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    done = await run_child(
        clone_command(export, clone),
        cwd=clone.parent,
        env={"PATH": "/usr/bin:/bin"},
        timeout_s=600.0,
        on_line=lines.append,
    )
    if done.returncode != 0 or not clone.is_dir():
        shutil.rmtree(clone, ignore_errors=True)
        raise TargetError(
            f"the hermes export could not be cloned (status {done.returncode}): "
            + " ".join(done.stderr_tail)[-300:]
        )
    for rel, text in changed.items():
        target = _inside(clone, rel)
        # A clone shares blocks, never inodes: unlinking first keeps that true of a symlink.
        target.unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, "utf-8")
    (clone / MARKER).write_text(json.dumps({"fingerprint": fingerprint}), "utf-8")
    return ""


@dataclass(frozen=True)
class SourceCheck:
    passed: bool
    #: pytest's last line with its timing removed, so the same result reads the same.
    summary: str
    files: tuple[str, ...]
    tail: str

    @property
    def text(self) -> str:
        return f"hermes tests {self.summary or 'gave no summary'} ({len(self.files)} file(s))"


async def run_source_tests(
    clone: Path,
    files: Sequence[str],
    *,
    python: Path,
    temp_parent: Path,
    root_prefix: str,
    confined: bool,
    timeout_s: float,
) -> SourceCheck:
    """Run hermes's test ``files`` against ``clone``, offline, and record a pass in its marker."""
    missing = sorted(rel for rel in files if not _inside(clone, rel).is_file())
    if missing:
        raise ArmRefused(f"hermes test files that are not there: {', '.join(missing)}")
    root = Path(tempfile.mkdtemp(prefix=f"{root_prefix}{os.getpid()}-", dir=temp_parent))
    root.chmod(0o700)
    lines: list[str] = []
    try:
        (root / "home").mkdir()
        (root / "tmp").mkdir()
        argv = [str(python), "-m", "pytest", *files, "-q", "-p", "no:cacheprovider"]
        if confined:
            resolved = Path(os.path.abspath(python))
            readable = [
                clone.resolve(),
                resolved.parent.parent,
                Path(os.path.realpath(resolved)).parent.parent,
            ]
            profile = root / "profile.sb"
            profile.write_text(
                seatbelt_profile(
                    writable=[root.resolve()],
                    readable=[path for path in readable if path.exists()],
                    network="loopback",
                ),
                "utf-8",
            )
            argv = [SANDBOX_EXEC, "-f", str(profile), *argv]
        done = await run_child(
            argv,
            cwd=clone,
            env={
                "HOME": str(root / "home"),
                "TMPDIR": str(root / "tmp"),
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": str(clone),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONHASHSEED": "0",
                "TZ": "UTC",
                "LANG": "en_US.UTF-8",
            },
            timeout_s=timeout_s,
            on_line=lines.append,
            marker=str(root),
        )
    finally:
        shutil.rmtree(root, ignore_errors=True)
    said = [line for line in lines if line.strip()]
    summary = _TIMING.sub("", said[-1].strip("= ")) if said else ""
    if done.timed_out:
        summary = f"did not finish within {timeout_s:g}s"
    tail = "\n".join([*said, *done.stderr_tail])[-_TAIL_CHARS:]
    check = SourceCheck(
        passed=done.returncode == 0 and not done.timed_out,
        summary=summary,
        files=tuple(files),
        tail=tail,
    )
    if check.passed:
        marker = _marker(clone)
        (clone / MARKER).write_text(json.dumps({**marker, "checks": check.text}), "utf-8")
    return check
