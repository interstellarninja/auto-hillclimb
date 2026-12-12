"""The factory the composition root calls for ``target: hermes``.

    target: hermes     target_options: {model: ..., provider: anthropic,
                                        max_agent_cost_usd: ..., sandbox: auto,
                                        source_tests: [tests/...], reference_files: [...],
                                        source_tests_timeout_s: 900, runs_in: host}

``runs_in: container`` is for a benchmark that stages each case in a container: the agent
runs inside it, never on this machine, and may then use hermes's ``terminal`` toolset.

In a climb whose ``mode`` is ``interactive`` (on this machine only) a variant may also enable
hermes's ``clarify`` toolset, and each case is a conversation with the climb's simulated user.

``source_tests`` are the hermes test files run against every arm that changes hermes source
(a surface entry under ``hermes-src/``); ``reference_files`` are hermes files copied into the
variant for the proposer to read (the surface's ``reference`` globs name them).

The hermes environment's interpreter, the export of its source and the interpreter of its
test environment are found under ``~/.cache/auto-hillclimb/`` unless the environment variables
AUTO_HILLCLIMB_HERMES_PYTHON, AUTO_HILLCLIMB_HERMES_EXPORT and
AUTO_HILLCLIMB_HERMES_TEST_PYTHON name them.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.options import (
    choice_option,
    number_option,
    refuse_unknown,
    text_option,
    tool_path,
)
from auto_hillclimb.adapters.common.process import sandbox_option
from auto_hillclimb.adapters.common.providers import check_model, provider_option
from auto_hillclimb.adapters.targets.hermes.adapter import HermesTarget
from auto_hillclimb.adapters.targets.hermes.source import SOURCE_DIR
from auto_hillclimb.adapters.targets.hermes.surface import SURFACE_FILES
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.types import Climb

__all__ = [
    "HERMES_EXPORT_ENV",
    "HERMES_PYTHON_ENV",
    "HERMES_TEST_PYTHON_ENV",
    "create",
    "hermes_paths",
    "hermes_test_python",
]

HERMES_PYTHON_ENV: Final = "AUTO_HILLCLIMB_HERMES_PYTHON"
HERMES_EXPORT_ENV: Final = "AUTO_HILLCLIMB_HERMES_EXPORT"
HERMES_TEST_PYTHON_ENV: Final = "AUTO_HILLCLIMB_HERMES_TEST_PYTHON"
_HOME_FILES: Final = frozenset(SURFACE_FILES)


def hermes_paths(environ: Mapping[str, str] | None = None) -> tuple[Path, Path]:
    """The hermes environment's interpreter and the export of hermes's source. Neither is in
    a declaration: where a program is installed is a fact about the machine, not the climb."""
    return (
        tool_path(environ, HERMES_PYTHON_ENV, ("hermes-env", "bin", "python")),
        tool_path(environ, HERMES_EXPORT_ENV, ("hermes-src",)),
    )


def hermes_test_python(environ: Mapping[str, str] | None = None) -> Path:
    """The interpreter of the environment hermes's own tests run in (it has pytest)."""
    return tool_path(environ, HERMES_TEST_PYTHON_ENV, ("hermes-test-env", "bin", "python"))


def _paths(value: object, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ClimbRefused(f"target_options.{what} must be a list of hermes paths")
    return tuple(str(item) for item in value)


def create(climb: Climb, meter: Meter) -> HermesTarget:
    options = climb.target_options
    refuse_unknown(
        options,
        (
            "model",
            "provider",
            "max_agent_cost_usd",
            "sandbox",
            "source_tests",
            "reference_files",
            "source_tests_timeout_s",
            "runs_in",
        ),
        "target_options",
        "hermes",
    )
    stray = sorted(
        pattern
        for pattern in climb.surface.include
        if pattern not in _HOME_FILES and not pattern.startswith(f"{SOURCE_DIR}/")
    )
    if stray:
        raise ClimbRefused(
            f"the hermes surface is {', '.join(sorted(_HOME_FILES))} and files under "
            f"{SOURCE_DIR}/; not: {', '.join(stray)}"
        )
    source_tests = _paths(options.get("source_tests"), "source_tests")
    reference_files = _paths(options.get("reference_files"), "reference_files")
    has_source = any(pattern.startswith(f"{SOURCE_DIR}/") for pattern in climb.surface.include)
    if has_source and not source_tests:
        raise ClimbRefused(
            "the surface holds hermes source files, so target_options.source_tests must name "
            "the hermes test files every source arm has to keep passing"
        )
    model = text_option(
        options, "model", "target_options.model names the model the hermes target runs on"
    )
    provider = provider_option(options)
    check_model(provider, model, meter)
    sandbox = sandbox_option(options)
    runs_in = choice_option(
        options,
        "runs_in",
        ("host", "container"),
        "host",
        "target_options.runs_in is host or container",
    )
    in_container = runs_in == "container"
    python, export = hermes_paths()
    if in_container and not export.is_dir():
        raise ClimbRefused(
            f"no export of hermes's source at {export}: a run in a container copies it in; "
            f"set {HERMES_EXPORT_ENV}"
        )
    if not in_container and not python.is_file():
        raise ClimbRefused(
            f"no hermes environment at {python}: install it as the hermes target's notes say, "
            f"or set {HERMES_PYTHON_ENV}"
        )
    test_python = hermes_test_python()
    if has_source and not test_python.is_file():
        raise ClimbRefused(
            f"no hermes test environment at {test_python}: install it as the hermes target's "
            f"notes say, or set {HERMES_TEST_PYTHON_ENV}"
        )
    if (has_source or reference_files) and not export.is_dir():
        raise ClimbRefused(f"no export of hermes's source at {export}: set {HERMES_EXPORT_ENV}")
    timeout = number_option(
        options.get("source_tests_timeout_s"), "target_options.source_tests_timeout_s"
    )
    return HermesTarget(
        climb.surface,
        meter,
        model=model,
        provider=provider,
        python=python,
        source=export if export.is_dir() else None,
        sandbox=sandbox,
        max_agent_cost_usd=number_option(
            options.get("max_agent_cost_usd"), "target_options.max_agent_cost_usd"
        ),
        test_python=test_python if has_source else None,
        source_tests=source_tests,
        reference_files=reference_files,
        source_tests_timeout_s=900.0 if timeout is None else timeout,
        container=in_container,
        run_mode=climb.mode,
    )
