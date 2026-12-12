"""The errors the engine turns into a refusal or a terminal."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from auto_hillclimb.core.loop import LoopCap
from auto_hillclimb.core.types import UsageRow

__all__ = [
    "ArmRefused",
    "AutoHillclimbError",
    "BaselineFailed",
    "BenchmarkError",
    "BudgetExhausted",
    "ClimbDrift",
    "ClimbPaused",
    "ClimbRefused",
    "EvaluationDrift",
    "LedgerConflict",
    "LoopStopped",
    "ProposalWaiting",
    "ProposerError",
    "SandboxError",
    "TargetError",
    "TerminalAlreadyWritten",
    "UnpricedModel",
]


class AutoHillclimbError(Exception):
    """Base of every error this package raises on purpose."""


class ClimbPaused(Exception):
    """The operator's limit on new cells was reached. Not an error and not a terminal: the
    climb is left as it is and the next run resumes it."""


class ProposalWaiting(ClimbPaused):
    """The proposer handed the epoch to the operator (`Handover`) and the operator has not
    handed the arms in. Raised before the proposer call is reserved, so nothing is charged;
    the steering records the ask, and the next run resumes the epoch."""

    def __init__(self, epoch: int, folder: Path, said: str) -> None:
        super().__init__(said)
        #: The epoch that waits, and its folder in the run directory.
        self.epoch = epoch
        self.folder = folder


class ClimbRefused(AutoHillclimbError):
    """The declaration cannot be run as written. Nothing is recorded."""


class ClimbDrift(AutoHillclimbError):
    """The declaration differs from the one this run directory was started with."""


class EvaluationDrift(AutoHillclimbError):
    """The benchmark or the scorer changed after the declaration. The climb fails."""


class BaselineFailed(AutoHillclimbError):
    """The base arm could not be scored on every case. The climb fails."""


class BudgetExhausted(AutoHillclimbError):
    """The spend cap cannot cover the next call. The climb stops."""


class LedgerConflict(AutoHillclimbError):
    """A second, different row was offered for an attempt that already has one."""


class TerminalAlreadyWritten(AutoHillclimbError):
    """A climb has exactly one terminal."""


class TargetError(AutoHillclimbError):
    """A target adapter could not build or run a variant.

    ``usage``: the model calls the failed run made, when the target knows them. An empty
    tuple says it made none (a refused setting, a missing reader), so the cell costs nothing;
    None says the target cannot tell, and the cell is charged what was reserved for it.
    """

    def __init__(self, message: str = "", *, usage: Sequence[UsageRow] | None = None) -> None:
        super().__init__(message)
        self.usage: tuple[UsageRow, ...] | None = None if usage is None else tuple(usage)


class ArmRefused(TargetError):
    """The target built the arm and its own check of it failed. The arm is recorded as
    refused, with this error's text as the reason, and never run."""


class LoopStopped(AutoHillclimbError):
    """A cap of the loop stopped a nested call before it started (`core.loop.LoopCap`): the
    target ends its run with what it has. Every later call of the run is refused too."""

    def __init__(self, cap: LoopCap, message: str) -> None:
        super().__init__(message)
        self.cap: LoopCap = cap


class ProposerError(AutoHillclimbError):
    """A proposer could not be run or returned nothing usable. The epoch has no arms."""


class SandboxError(AutoHillclimbError):
    """The proposer's working copy could not be built or read."""


class BenchmarkError(AutoHillclimbError):
    """A benchmark adapter could not fetch, read or stage its task set."""


class UnpricedModel(KeyError):
    """A usage row names a model the price table has no row for. A price is never guessed:
    the engine charges the call what was reserved for it instead."""

    def __init__(self, model: str, priced: Sequence[str] = ()) -> None:
        super().__init__(f"no price for model {model!r}; priced: {sorted(priced)}")
        self.model = model

    def __str__(self) -> str:
        return str(self.args[0])
