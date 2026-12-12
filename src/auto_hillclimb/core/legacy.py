"""Names renamed before 1.0, and the old spellings that still read.

Every renamed name is one row of `RENAMED`. A model that stores a renamed key or value takes
`ReadsOldNames` as a base: an old key or value is moved to the new one before validation, so
a run directory, a declaration, a case file, a goal, an arms race or a trace written before
the rename still loads, and is written back with the new name. A hash that must not move (the
climb's fingerprint, a trace set's hash) is taken over `old_spelling`: the body with every
renamed key and value put back the way it was first written, so a file keeps the hash it was
recorded with whichever spelling it uses. A renamed file is found by `either_file`; a renamed
command is run under its new name with one line saying so (`api/cli.py`).

`docs/reference/deprecated-names.md` lists every row; `tests/docs` holds it to this table.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, model_validator

__all__ = [
    "CASE_METADATA",
    "EVENT",
    "OVERRIDE_KEYS",
    "RENAMED",
    "ReadsOldNames",
    "RenameKind",
    "Renamed",
    "either_file",
    "new_criterion",
    "old_criterion",
    "old_spelling",
    "role",
    "upgrade",
    "upgrade_overrides",
]

#: What a row renames: a ``key`` of a stored model, a ``value`` of one of its keys, the
#: ``prefix`` of a criterion id or a whole ``criterion`` id, a ``file`` in a run, goal or race
#: directory, a ``command`` or a command's ``flag``, a Python ``type`` or ``module``, or a
#: ``word`` used only in documentation.
RenameKind = Literal[
    "key", "value", "prefix", "criterion", "file", "command", "flag", "type", "module", "word"
]


class Renamed(NamedTuple):
    """One renamed name. ``where`` is the model whose key or value it is (its class name), or
    the place the name is used, as the reference page shows it."""

    old: str
    new: str
    kind: RenameKind
    where: str
    #: For a ``value``: the key whose value it is.
    key: str = ""
    #: False: nothing stored or typed carries the old name, so it is not read.
    reads_old: bool = True


#: The ``where`` of a renamed key in a case's metadata: an episode's roles, kept there by the
#: trace importer and read by the benchmarks (`role`).
CASE_METADATA = "Case.metadata"

#: The ``where`` of a renamed key or value of a line of ``events.jsonl`` (``key="event"``: the
#: state's name): `FileLedger.events` reads an old line with the new names.
EVENT = "an event (`events.jsonl`)"

#: The ``where`` of a renamed key of a driver's ``overrides`` (`DriverStep`): the template
#: fields a driver may set.
OVERRIDE_KEYS = "DriverStep.overrides"

#: The records that carried the epoch's number as ``round``.
_EPOCH_RECORDS = (
    "Attempt",
    "LedgerRow",
    "Selection",
    "ProposerBrief",
    "ProposalRecord",
    "CompositionRecord",
    "ClassificationRecord",
    "QueueEntry",
    "ReflectBrief",
    "LessonRecord",
    "Admission",
    "HandIn",
    "OwnerView",
)

#: Each mapping of options a declaration hands an adapter, and the key naming that adapter. A
#: renamed option is a ``key`` row whose ``where`` is ``"<adapter> <group>"``
#: (``"env_spec benchmark_options"``): it is read and hashed like a key of the declaration.
OPTION_GROUPS = {
    "benchmark_options": "benchmark",
    "target_options": "target",
    "proposer_options": "proposer",
}

RENAMED: tuple[Renamed, ...] = (
    Renamed(
        "auto_hillclimb.modes",
        "auto_hillclimb.steering",
        "module",
        "the Python package of who steers the climb",
        reads_old=False,
    ),
    Renamed("noise_floor", "noise_reading", "key", "ClimbState"),
    Renamed("noise_floor", "noise_reading", "key", "Selection"),
    Renamed("noise_floor", "noise_reading", "key", "ProposerBrief"),
    Renamed("noise_floor", "noise_reading", "key", "the `noise` event's detail"),
    Renamed("cheap_gate_over_base", "spike_gate_over_incumbent", "key", "Climb"),
    Renamed("goal", "win_rule", "key", "Climb"),
    Renamed("beat_base", "beat_incumbent", "value", "Climb", key="win_rule"),
    Renamed("base_id", "incumbent_id", "key", "ClimbState"),
    Renamed("base_id", "prior_incumbent_id", "key", "Selection"),
    Renamed("Goal", "WinRule", "type", "core/climb.py", reads_old=False),
    Renamed("OwnerGoal", "OwnerEndState", "type", "core/decisions.py", reads_old=False),
    Renamed("from_climb", "source_climb", "key", "DriverStep"),
    Renamed("from_climb", "source_climb", "key", "ClimbSummary"),
    Renamed("gate", "hold", "key", "DriverStep"),
    Renamed("gate", "hold", "value", "DriverStep", key="kind"),
    Renamed("gate", "hold", "key", "HoldSummary"),
    Renamed("gate", "hold", "value", "Ask", key="kind"),
    Renamed("gate", "hold", "value", "OwnerRule", key="kind"),
    Renamed("GateName", "HoldName", "type", "core/auto.py", reads_old=False),
    Renamed("GateAnswer", "HoldAnswer", "type", "core/auto.py", reads_old=False),
    Renamed("route", "triage", "command", "auto-hillclimb: failure routing over a recorded climb"),
    Renamed("promotion", "release-check", "command", "auto-hillclimb: the release check"),
    Renamed("race.jsonl", "legs.jsonl", "file", "an arms race directory"),
    Renamed("RaceEnd", "ArmsRaceEnd", "type", "core/arms_race.py", reads_old=False),
    Renamed("RaceEndKind", "ArmsRaceEndKind", "type", "core/arms_race.py", reads_old=False),
    Renamed("LegRecord", "ArmsRaceLegRecord", "type", "core/arms_race.py", reads_old=False),
    Renamed("target", "expected", "key", "ThreadCase"),
    Renamed("target", "expected", "key", "TraceLine"),
    Renamed("target", "expected", "key", CASE_METADATA),
    Renamed("provenance", "origin", "key", "TraceLine"),
    Renamed("provenance", "origin", "key", CASE_METADATA),
    Renamed("PROVENANCE_KEY", "ORIGIN_KEY", "type", "core/climb.py", reads_old=False),
    Renamed("path:", "pattern:", "prefix", "a thread-suite criterion id"),
    Renamed("environments", "env_spec", "value", "Climb", key="benchmark"),
    Renamed("environments", "env_spec", "value", "Floor", key="benchmark"),
    Renamed(
        "bench check environments",
        "bench check env-spec",
        "command",
        "auto-hillclimb: check an env_spec benchmark's scorer",
    ),
    Renamed(
        "EnvironmentsBenchmark",
        "EnvSpecBenchmark",
        "type",
        "adapters/benchmarks/env_spec",
        reads_old=False,
    ),
    Renamed(
        "auto_hillclimb.adapters.benchmarks.environments",
        "auto_hillclimb.adapters.benchmarks.env_spec",
        "module",
        "the env_spec benchmark's package",
        reads_old=False,
    ),
    Renamed("environment", "container", "key", "CaseInput"),
    Renamed("pass_at", "solved_at", "key", "env_spec benchmark_options"),
    Renamed("stopped", "done", "value", "DriveEntry", key="status"),
    Renamed("stopped", "done", "value", "GoalEnd", key="kind"),
    Renamed("stopped", "blocked", "criterion", "the attacks benchmark's blue criterion"),
    Renamed(
        "STOPPED_CRITERION",
        "BLOCKED_CRITERION",
        "type",
        "adapters/benchmarks/attacks.py",
        reads_old=False,
    ),
    Renamed("budget_usd", "cap_usd", "key", "AutoGoal"),
    Renamed("budget_usd", "cap_usd", "key", "DriverView"),
    Renamed("admitted.jsonl", "admissions.jsonl", "file", "a run directory: applied messages"),
    Renamed("clears", "cleared", "key", "LateOutcome"),
    Renamed("scripted user", "case user", "word", "the thread case's stand-in for the person"),
    Renamed("scripted proposer", "fake proposer", "word", "the fake proposer"),
    Renamed("$noise_floor", "$noise_reading", "key", "a `claude_code` proposer brief"),
    # The round is the epoch.
    *(Renamed("round", "epoch", "key", model) for model in _EPOCH_RECORDS),
    Renamed("round", "epoch", "key", EVENT),
    Renamed("rounds_cut", "epochs_cut", "value", EVENT, key="event"),
    Renamed("last_round", "last_epoch", "key", EVENT),
    Renamed("max_rounds", "max_epochs", "key", "Budget"),
    Renamed("rounds_cap_usd", "epochs_cap_usd", "key", "Budget"),
    Renamed("arms_per_round", "arms_per_epoch", "key", "Climb"),
    Renamed("arms_per_round", "arms_per_epoch", "key", "Leg"),
    Renamed("max_rounds", "max_epochs", "key", OVERRIDE_KEYS),
    Renamed("arms_per_round", "arms_per_epoch", "key", OVERRIDE_KEYS),
    Renamed("rounds", "epochs", "key", "fake proposer_options"),
    Renamed("$round", "$epoch", "key", "a `claude_code` proposer brief"),
    Renamed("last_round", "last_epoch", "value", "Message", key="directive"),
    Renamed("last-round", "last-epoch", "word", "the `tell` directive", reads_old=True),
    Renamed("--last-round", "--last-epoch", "flag", "auto-hillclimb run, interactive, redirect"),
    Renamed("round", "epoch", "key", "ClimbStatus", reads_old=False),
    Renamed("max_rounds", "max_epochs", "key", "ClimbStatus", reads_old=False),
    Renamed("max_rounds", "max_epochs", "key", "TemplateSummary", reads_old=False),
    Renamed("arms_per_round", "arms_per_epoch", "key", "TemplateSummary", reads_old=False),
    Renamed("RoundPlan", "EpochPlan", "type", "core/records.py", reads_old=False),
    Renamed("RoundVerdict", "EpochVerdict", "type", "steering/replay.py", reads_old=False),
    Renamed("RoundRouting", "EpochRouting", "type", "services/routing.py", reads_old=False),
    Renamed(
        "round",
        "epoch",
        "word",
        "one pass of propose to promote (documentation, CLI text)",
        reads_old=False,
    ),
    # The cheap stage is the spike run.
    Renamed("cheap_gate_over_incumbent", "spike_gate_over_incumbent", "key", "Climb"),
    Renamed("cheap_gate", "spike_gate", "key", "Climb"),
    Renamed("cheap_carries", "spike_carries", "key", "Climb"),
    *(
        Renamed("cheap", "spike", "value", model, key="split")
        for model in ("Case", "CaseResult", "ThreadCase", "_FakeCase")
    ),
    *(Renamed("cheap", "spike", "value", model, key="stage") for model in ("Attempt", "LedgerRow")),
    Renamed("cheap", "spike", "value", EVENT, key="event"),
    Renamed("cheap_carried", "spike_carried", "value", EVENT, key="event"),
    Renamed("cheap_stage", "spike_stage", "key", "terminal_bench benchmark_options"),
    Renamed(
        "cheap stage", "spike run", "word", "the first, small stage of an epoch", reads_old=False
    ),
    Renamed(
        "full stage",
        "full run",
        "word",
        "every surviving arm on every search case",
        reads_old=False,
    ),
    # The person-only step after a climb is the release.
    Renamed("promotion-check", "release-check", "command", "auto-hillclimb: the release check"),
    Renamed("approve", "release", "command", "auto-hillclimb: the winner's patch"),
    Renamed("promote", "release", "value", "Ask", key="kind"),
    Renamed("promote", "release", "value", "OwnerRule", key="kind"),
    Renamed("promotion", "release", "file", "a run directory: the released patch's folder"),
    Renamed("promotion_patch", "release_patch", "value", EVENT, key="event"),
    Renamed("promotion", "release", "value", "DriverStep", key="hold"),
    Renamed("promotion", "release", "value", "HoldSummary", key="hold"),
    Renamed("PromotionCheck", "ReleaseCheck", "type", "services/release.py", reads_old=False),
    Renamed(
        "Approval", "ReleaseOutcome", "type", "steering/interactive/release.py", reads_old=False
    ),
    Renamed(
        "auto_hillclimb.services.promotion",
        "auto_hillclimb.services.release",
        "module",
        "the release check",
        reads_old=False,
    ),
    Renamed(
        "auto_hillclimb.steering.interactive.promote",
        "auto_hillclimb.steering.interactive.release",
        "module",
        "the release and redirect of interactive steering",
        reads_old=False,
    ),
    Renamed("promotion", "release", "word", "the person-only step after a climb", reads_old=False),
)


def upgrade_overrides(overrides: Any) -> Any:
    """A driver's ``overrides`` with every renamed template field under its new name."""
    if not isinstance(overrides, dict):
        return overrides
    return _moved(OVERRIDE_KEYS, dict(overrides), _keys(OVERRIDE_KEYS))


def _keys(model: str) -> dict[str, str]:
    return {r.old: r.new for r in RENAMED if r.kind == "key" and r.where == model}


def _values(model: str) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for r in RENAMED:
        if r.kind == "value" and r.where == model:
            found.setdefault(r.key, {})[r.old] = r.new
    return found


def upgrade(model: str, data: Any) -> Any:
    """``data`` read for ``model`` with every old key and value moved to its new name. A body
    that holds both the old and the new spelling of one key is refused."""
    if not isinstance(data, dict):
        return data
    keys, values = _keys(model), _values(model)
    if not keys and not values and not OPTION_GROUPS.keys() & data.keys():
        return data
    out = _moved(model, dict(data), keys)
    for key, renames in values.items():
        value = out.get(key)
        if isinstance(value, str) and value in renames:
            out[key] = renames[value]
    for group, adapter in OPTION_GROUPS.items():
        options = out.get(group)
        if isinstance(options, dict) and isinstance(out.get(adapter), str):
            out[group] = _moved(
                f"{out[adapter]} {group}", dict(options), _keys(f"{out[adapter]} {group}")
            )
    return out


def _moved(where: str, body: dict[str, Any], keys: Mapping[str, str]) -> dict[str, Any]:
    for old, new in keys.items():
        if old in body:
            if new in body:
                raise ValueError(f"{where} holds both {old} (the old name) and {new}")
            body[new] = body.pop(old)
    return body


def old_spelling(model: str, body: dict[str, Any]) -> dict[str, Any]:
    """``body``, dumped from ``model``, with every renamed key and value put back the way it was
    first written: what a hash that must not move is taken over."""
    body = dict(body)
    for group, adapter in OPTION_GROUPS.items():
        options = body.get(group)
        if isinstance(options, dict) and isinstance(body.get(adapter), str):
            back = {new: old for old, new in _keys(f"{body[adapter]} {group}").items()}
            body[group] = {back.get(k, k): v for k, v in options.items()}
    keys = _first(_keys(model))
    values = {keys.get(key, key): _first(renames) for key, renames in _values(model).items()}
    out = {keys.get(k, k): v for k, v in body.items()}
    for key, renames in values.items():
        value = out.get(key)
        if isinstance(value, str) and value in renames:
            out[key] = renames[value]
    return out


def _first(renames: Mapping[str, str]) -> dict[str, str]:
    """New name to old, the old being the first one written (the earliest row) when a name was
    renamed more than once (``cheap_gate_over_base``, then ``cheap_gate_over_incumbent``)."""
    back: dict[str, str] = {}
    for old, new in renames.items():
        back.setdefault(new, old)
    return back


def role(metadata: Mapping[str, Any], new: str) -> Any:
    """A case's metadata value under ``new``, or under its old name when only that is there
    (a case set imported before the rename); None when neither is."""
    if new in metadata:
        return metadata[new]
    for r in RENAMED:
        if r.kind == "key" and r.where == CASE_METADATA and r.new == new and r.old in metadata:
            return metadata[r.old]
    return None


_METRIC = "criterion:"


def _swap(criterion: str, old: str, new: str, whole: bool) -> str:
    metric = criterion.startswith(_METRIC)
    body = criterion.removeprefix(_METRIC)
    if body == old or (not whole and body.startswith(old)):
        body = new + body.removeprefix(old)
    return _METRIC + body if metric else body


def new_criterion(criterion: str) -> str:
    """A criterion id, or a ``criterion:<id>`` metric, with a renamed prefix or id moved to its
    new name: what a cell, a threshold or a failure-routing key written before the rename
    meant."""
    for r in RENAMED:
        if r.kind in ("prefix", "criterion"):
            criterion = _swap(criterion, r.old, r.new, r.kind == "criterion")
    return criterion


def old_criterion(criterion: str) -> str:
    """`new_criterion` undone: the id as it was first written, for a hash that must not move."""
    for r in RENAMED:
        if r.kind in ("prefix", "criterion"):
            criterion = _swap(criterion, r.new, r.old, r.kind == "criterion")
    return criterion


def either_file(folder: Path, new: str) -> Path:
    """The file a directory keeps under ``new``, or under its old name when only that one is
    there: a directory written before the rename goes on using the name it has."""
    path = folder / new
    for r in RENAMED:
        if r.kind == "file" and r.new == new and not path.exists():
            old = folder / r.old
            if old.exists():
                return old
    return path


class ReadsOldNames(BaseModel):
    """A stored model whose keys or values were renamed: it reads the old spelling too."""

    @model_validator(mode="before")
    @classmethod
    def _old_names(cls, data: Any) -> Any:
        for model in cls.__mro__:
            data = upgrade(model.__name__, data)
        return data
