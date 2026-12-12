"""``target fetch``: a process target, pinned, where its factory looks for it.

target fetch <hermes|pi|openclaw> [--ref REF] [--from PATH|URL] [--container] [--cache-dir DIR]

The target is exported at ``--ref`` (default: the version its adapter was proved on,
`api/targets.py`; required for a target whose version was not written down: hermes) into
``<cache>/targets/<name>/<ref>/``, laid out exactly as the factory's default paths under the
cache are (``hermes-src/``, ``hermes-env/``, ``hermes-test-env/``; ``pi-src/``;
``openclaw/node_modules/openclaw/``), with its own environment and, for hermes, its test
environment. Each default path under the cache is then linked to the fetched one,
unless a real folder is already there; the variables that name the fetched paths are printed
either way. ``--container`` (hermes) also builds the runtime volume a container run mounts.
A fetch already recorded (``fetched.json``) is not done again. From a URL only the one commit
is fetched (a short commit id is first resolved in a history of commits alone), and each phase
is said on stderr as it starts.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.options import CACHE_DIR
from auto_hillclimb.adapters.targets.hermes import factory as hermes_factory
from auto_hillclimb.api.command import WRITES, Commands, ExitCode, add_command
from auto_hillclimb.api.targets import FETCHABLE, PROCESS_TARGETS, Place, TargetNeeds
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.status import COMMAND

__all__ = ["RECORD", "add_commands", "fetch_target"]

RECORD: Final = "fetched.json"
#: The image the hermes runtime volume is built in (`adapters/targets/hermes/CLAUDE.md`).
RUNTIME_IMAGE: Final = "ghcr.io/astral-sh/uv:0.12.3-trixie-slim"

#: Runs one step that installs or builds: argv, the folder it runs in, variables to add.
#: A test replaces it to record the steps instead.
Step = tuple[tuple[str, ...], Path | None, tuple[tuple[str, str], ...]]
Runner = Callable[[Sequence[str], Path | None, Mapping[str, str]], None]
#: Says, as it starts, which phase of a fetch runs: one line each.
Say = Callable[[str], None]


def _run(argv: Sequence[str], cwd: Path | None, extra: Mapping[str, str]) -> None:
    try:
        subprocess.run(list(argv), cwd=cwd, env={**os.environ, **extra}, check=True)
    except subprocess.CalledProcessError as exc:
        raise ClimbRefused(
            f"{' '.join(argv[:3])} ... exited {exc.returncode}; the fetch is unfinished and the "
            "next call starts it again"
        ) from None


RUN: Runner = _run


def _git(*argv: str) -> bytes:
    done = subprocess.run(["git", *argv], capture_output=True, check=False)
    if done.returncode != 0:
        raise ClimbRefused(f"git {' '.join(argv)}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def _relative(place: Place) -> Path:
    """A place's path under the cache with no variable set: the layout a fetch makes."""
    return place.path({}).relative_to(CACHE_DIR)


def _top(place: Place) -> str:
    return _relative(place).parts[0]


#: A short commit id: a server fetches names and full ids only, never one of these.
_SHORT_COMMIT: Final = re.compile(r"[0-9a-fA-F]{4,39}")


def _fetch_one(source: str, ref: str, clone: Path, say: Say) -> str:
    """Fetch the one commit ``ref`` names from the URL ``source`` into a new bare repository at
    ``clone``, one commit deep (a whole clone of upstream hermes is 1.5 GB at its peak); that
    commit. A short commit id is first resolved in a history of commits alone, with no files."""
    shutil.rmtree(clone, ignore_errors=True)
    _git("init", "--bare", "--quiet", str(clone))
    try:
        _git("-C", str(clone), "fetch", "--quiet", "--depth", "1", source, ref)
    except ClimbRefused:
        if not _SHORT_COMMIT.fullmatch(ref):
            raise
        say(f"{ref} is a short commit id: resolving it from the history's commits alone")
        history = clone.with_name(".history")
        shutil.rmtree(history, ignore_errors=True)
        try:
            _git("clone", "--bare", "--quiet", "--filter=tree:0", source, str(history))
            full = _git("-C", str(history), "rev-parse", "--verify", f"{ref}^{{commit}}")
        finally:
            shutil.rmtree(history, ignore_errors=True)
        _git("-C", str(clone), "fetch", "--quiet", "--depth", "1", source, full.decode().strip())
    return _git("-C", str(clone), "rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()


def _export(source: str, ref: str, into: Path, work: Path, say: Say) -> str:
    """Export ``ref`` of the git repository at ``source`` (a folder or a URL) into ``into``;
    the commit it names."""
    repo = Path(source)
    if repo.is_dir():
        say(f"exporting {ref} from {source}")
        commit = _git("-C", str(repo), "rev-parse", "--verify", f"{ref}^{{commit}}")
        commit_id = commit.decode().strip()
    else:
        say(f"fetching {ref} from {source} (that one commit)")
        repo = work / ".clone"
        commit_id = _fetch_one(source, ref, repo, say)
    archive = _git("-C", str(repo), "archive", "--format=tar", commit_id)
    into.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(into, filter="data")
    shutil.rmtree(work / ".clone", ignore_errors=True)
    return commit_id


def _target_node(cache: Path, needs: TargetNeeds) -> Path | None:
    """The Node the target runs on, as doctor finds it: the one its variable names, else the
    one under ``cache``; None when the target needs no Node or it is not there."""
    if needs.node is None:
        return None
    named = os.environ.get(needs.node.env)
    node = Path(named) if named else cache / _relative(needs.node)
    return node if node.is_file() else None


def _npm(cache: Path, needs: TargetNeeds) -> tuple[str, tuple[tuple[str, str], ...]]:
    """The npm to install with and the variables it runs under. With the target's Node: the
    npm beside it (else the one on PATH), and PATH led by that Node's folder, because npm is
    a script that runs under whichever ``node`` PATH finds first; a machine's own Node may be
    one the target does not support. Without it: the npm on PATH, as it is."""
    node = _target_node(cache, needs)
    if node is None:
        return "npm", ()
    beside = node.parent / "npm"
    npm = str(beside) if beside.is_file() else "npm"
    return npm, (("PATH", f"{node.parent}{os.pathsep}{os.environ.get('PATH', '')}"),)


#: One phase of a fetch: the line said as it starts, and its steps.
Phase = tuple[str, list[Step]]


def _steps(name: str, dest: Path, cache: Path, source: str, ref: str) -> list[Phase]:
    """What installs the target's environment once its source is in ``dest``, by phase."""
    needs = PROCESS_TARGETS[name]
    if name == "hermes":
        src = dest / "hermes-src"
        requirements = dest / "hermes-test-requirements.txt"
        test_env = dest / "hermes-test-env"
        sync: Step = (
            ("uv", "sync", "--frozen", "--no-dev", "--extra", "anthropic", "--python", "3.14"),
            src,
            (("UV_PROJECT_ENVIRONMENT", str(dest / "hermes-env")),),
        )
        tests: list[Step] = [
            (
                (
                    "uv", "export", "--frozen", "--no-emit-project", "--extra", "anthropic",
                    "--group", "dev", "--no-hashes", "-o", str(requirements),
                ),
                src,
                (),
            ),
            (("uv", "venv", str(test_env), "--python", "3.14"), None, ()),
            (
                (
                    "uv", "pip", "install", "--no-deps", "-r", str(requirements),
                    "--python", str(test_env / "bin" / "python"),
                ),
                None,
                (),
            ),
        ]  # fmt: skip
        return [
            (f"installing its environment into {dest / 'hermes-env'}", [sync]),
            (f"installing its test environment into {test_env}", tests),
        ]
    npm, path = _npm(cache, needs)
    if name == "pi":
        src = dest / "pi-src"
        packages: list[Step] = [
            (
                (npm, "ci", "--omit=dev", "--ignore-scripts"),
                src,
                (("npm_config_cache", str(cache / "pi-npm-cache")), *path),
            ),
            ((npm, "--prefix", "packages/ai", "run", "hydrate-model-data"), src, path),
        ]
        return [(f"installing its packages into {src / 'node_modules'}", packages)]
    spec = source if Path(source).exists() else f"{source}@{ref}"
    folder = dest / "openclaw"
    install: list[Step] = [
        (
            (
                npm,
                "install",
                "--prefix",
                str(folder),
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                spec,
            ),
            None,
            path,
        )
    ]
    return [(f"installing {spec} into {folder}", install)]


def _container_steps(dest: Path) -> Phase:
    """The hermes runtime volume, named for its lock file
    (`adapters/targets/hermes/CLAUDE.md`)."""
    src = dest / "hermes-src"
    digest = hashlib.sha256((src / "uv.lock").read_bytes()).hexdigest()[:12]
    volume = f"ahc-hermes-runtime-{digest}"
    script = Path(hermes_factory.__file__).parent / "runtime" / "build_runtime.sh"
    return f"building the runtime volume {volume} (Docker)", [
        (("docker", "volume", "create", "--label", "auto-hillclimb=1", volume), None, ()),
        (
            (
                "docker", "run", "--rm", "--label", "auto-hillclimb=1", "--memory", "2g",
                "-v", f"{volume}:/opt/auto-hillclimb/runtime",
                "-v", f"{src / 'pyproject.toml'}:/lock/pyproject.toml:ro",
                "-v", f"{src / 'uv.lock'}:/lock/uv.lock:ro",
                "-v", f"{script}:/build.sh:ro",
                RUNTIME_IMAGE, "sh", "/build.sh",
            ),
            None,
            (),
        ),
    ]  # fmt: skip


def _link(cache: Path, dest: Path, needs: TargetNeeds) -> list[str]:
    """Point each default path under the cache at the fetched one, where nothing real is
    in the way; what was done, one line each."""
    said: list[str] = []
    for top in sorted({_top(p) for p in needs.places}):
        made, default = dest / top, cache / top
        if not made.exists():
            continue
        if default.is_symlink() or not default.exists():
            if default.is_symlink():
                default.unlink()
            default.parent.mkdir(parents=True, exist_ok=True)
            default.symlink_to(made, target_is_directory=True)
            said.append(f"linked {default} -> {made}")
        else:
            said.append(f"kept {default}: a real folder is there; set the variables below")
    return said


_COUNTS: Final = {2: "two", 3: "three", 4: "four"}


def _safe(ref: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", ref)


def fetch_target(
    name: str,
    ref: str | None,
    source: str | None,
    *,
    container: bool = False,
    cache: Path = CACHE_DIR,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    say: Say = lambda line: None,
) -> list[str]:
    """Fetch ``name`` at ``ref`` under ``cache``; the lines to print. Each phase is said as it
    starts (the export, the environment, the test environment), so a long one is not silent."""
    needs = PROCESS_TARGETS[name]

    def said(line: str) -> None:
        say(f"{name}: {line}")

    ref = ref or needs.proved_ref
    if ref is None:
        raise ClimbRefused(
            f"the {name} version its adapter was proved on was not written down: give --ref"
        )
    if container and name != "hermes":
        raise ClimbRefused(f"{name} has no container runtime yet; --container is for hermes")
    source = source or needs.upstream
    dest = cache / "targets" / name / _safe(ref)
    record = dest / RECORD
    lines: list[str] = []
    done = json.loads(record.read_text("utf-8")) if record.is_file() else None
    if done is not None and (done["ref"], done["source"]) != (ref, source):
        raise ClimbRefused(
            f"{dest} holds {name} {done['ref']} from {done['source']}; remove it to fetch again"
        )
    if done is None:
        if dest.exists():
            shutil.rmtree(dest)  # a fetch that did not finish
        dest.mkdir(parents=True)
        if name == "openclaw":
            commit = ref
        else:
            exported = next(p for p in needs.places if p.is_dir)
            commit = _export(source, ref, dest / _top(exported), dest, said)
        for line, phase in _steps(name, dest, cache, source, ref):
            said(line)
            for argv, cwd, extra in phase:
                RUN(argv, cwd, dict(extra))
        done = {"target": name, "ref": ref, "commit": commit, "source": source,
                "at": now().isoformat(), "container": False}  # fmt: skip
        lines.append(f"fetched {name} {ref} ({commit}) into {dest}")
    else:
        lines.append(f"{name} {ref} already fetched into {dest}; nothing fetched again")
    if container and not done["container"]:
        line, phase = _container_steps(dest)
        said(line)
        for argv, cwd, extra in phase:
            RUN(argv, cwd, dict(extra))
        done["container"] = True
        lines.append("built the hermes runtime volume")
    tmp = record.with_name(RECORD + ".tmp")
    tmp.write_text(json.dumps(done, indent=1), "utf-8")
    os.replace(tmp, record)
    lines += _link(cache, dest, needs)
    lines += [f"export {p.env}={dest / _relative(p)}" for p in needs.places]
    count = len(needs.places)
    them = "the line" if count == 1 else f"the {_COUNTS.get(count, str(count))} lines"
    lines.append(f"next: export {them} above in this shell, then {COMMAND} doctor --target {name}")
    return lines


def _ref_required() -> str:
    """The help's note on the targets whose proved version was not written down."""
    names = [n for n in FETCHABLE if PROCESS_TARGETS[n].proved_ref is None]
    return f"; required for {', '.join(names)} (no version was written down)" if names else ""


def add_commands(commands: Commands) -> None:
    target = add_command(
        commands,
        "target",
        "fetch a process target, pinned, where its adapter looks for it",
        tag=WRITES,
        example="auto-hillclimb target fetch pi",
    )
    actions = target.add_subparsers(dest="action", required=True)
    fetch = add_command(
        actions,
        "fetch",
        "export a target at a ref and install its environment under the cache",
        tag=WRITES,
        example="auto-hillclimb target fetch hermes --ref <tag or commit>",
    )
    fetch.add_argument("target", choices=FETCHABLE, help="the target")
    fetch.add_argument(
        "--ref",
        default=None,
        help="the git ref (hermes, pi) or package version (openclaw); default: the version "
        "the adapter was proved on" + _ref_required(),
    )
    fetch.add_argument(
        "--from",
        dest="source",
        default=None,
        metavar="PATH|URL",
        help="a git checkout or URL (hermes, pi), or a package folder or name (openclaw); "
        "default: upstream",
    )
    fetch.add_argument(
        "--container",
        action="store_true",
        help="hermes: also build the runtime volume a run in a container mounts (Docker)",
    )
    fetch.add_argument(
        "--cache-dir", type=Path, default=None, help="where to keep it (default: the cache)"
    )
    fetch.set_defaults(handler=_fetch)


def _progress(line: str) -> None:
    """A phase starting, on stderr at once: the lines that say what was fetched go to stdout."""
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def _fetch(args: argparse.Namespace) -> int:
    lines = fetch_target(
        args.target,
        args.ref,
        args.source,
        container=args.container,
        cache=args.cache_dir or CACHE_DIR,
        say=_progress,
    )
    sys.stdout.write("\n".join(lines) + "\n")
    return ExitCode.OK
