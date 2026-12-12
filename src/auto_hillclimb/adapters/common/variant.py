"""The steps every target's ``build`` takes.

apply_arm            copy the parent variant to ``dest`` and lay the arm's files over it:
                     a change writes the file, ``content: None`` deletes it
refuse_unless_base   run the target's own check of the result; a failure on an arm is
                     `ArmRefused` (recorded, never run), on the base it stays a
                     `TargetError` (the climb cannot start from a base it refuses)
refuse_owned_change  a `TargetError` naming each key of the harness's own config the
                     declaration owns (the model, the provider) that an arm changed
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from pathlib import Path

from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.types import Arm

__all__ = ["apply_arm", "refuse_owned_change", "refuse_unless_base"]


def apply_arm(base: Path, arm: Arm, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(base, dest, symlinks=True)
    for change in arm.files:
        path = dest / change.path
        if change.content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(change.content, "utf-8")


def refuse_unless_base[T](arm: Arm, check: Callable[[], T]) -> T:
    try:
        return check()
    except TargetError as exc:
        if arm.kind == "base":
            raise
        # A variant the arm made that says more than a variant may: refused, never run.
        raise ArmRefused(str(exc)) from exc


def refuse_owned_change(
    file: str,
    owned: Mapping[str, str],
    parent: Mapping[str, object],
    built: Mapping[str, object],
) -> None:
    """``owned`` maps each key of ``file`` the declaration owns to the target option that owns
    it; ``parent`` and ``built`` are those keys' values before and after the arm. Launch writes
    the declared value there, so an arm that changes one would change nothing it could measure:
    it is refused, naming the key."""
    changed = [key for key in owned if parent.get(key) != built.get(key)]
    if changed:
        raise TargetError(
            f"{file}: "
            + "; ".join(
                f"an arm may not change {key}: the {owned[key]} is the declaration's "
                f"(target_options.{owned[key]})"
                for key in changed
            )
        )
