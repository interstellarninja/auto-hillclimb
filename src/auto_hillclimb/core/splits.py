"""The held-out set, checked against the search cases and cut by group.

    search cases ─┐
                  ├─▶ check_split: a synthetic held-out case ─▶ refused
    held-out ─────┘                a disjoint key's value on both sides ─▶ refused
                                   a stratified key's held-out value no search case has ─▶ refused

`assign_splits` cuts a case set by whole groups: the cases that share every disjoint key's
value land on one side together, chosen by a seeded hash, so the same cases and seed always
give the same split. A synthetic case always stays in the search set.

A key's value is a string or a list of strings (a case about several entities); a list shares
a value with the other side when any of its members does.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

from pydantic import JsonValue

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import role
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import ORIGIN_KEY, SplitBy

__all__ = ["assign_splits", "check_split"]


def _values(case: Case, key: str) -> tuple[str, ...]:
    raw: JsonValue = case.metadata.get(key)
    values = raw if isinstance(raw, list) else [raw]
    out = tuple(str(v) for v in values if isinstance(v, str | int) and str(v))
    if not out:
        raise ClimbRefused(f"case {case.id} has no {key!r} in its metadata, which split_by names")
    return out


def _synthetic(case: Case) -> bool:
    return bool(role(case.metadata, ORIGIN_KEY) == "synthetic")


def _index(cases: Iterable[Case], key: str) -> dict[str, list[str]]:
    seen: dict[str, list[str]] = {}
    for case in cases:
        for value in _values(case, key):
            seen.setdefault(value, []).append(case.id)
    return seen


def check_split(search: Sequence[Case], held_out: Sequence[Case], split_by: SplitBy | None) -> None:
    """Raise `ClimbRefused` naming the first leak found, or return."""
    for case in held_out:
        if _synthetic(case):
            raise ClimbRefused(
                f"held-out case {case.id} is synthetic: a synthetic case may be searched on, "
                "never held out"
            )
    if split_by is None:
        return
    for key in split_by.disjoint:
        searched = _index(search, key)
        for value, held in sorted(_index(held_out, key).items()):
            if value in searched:
                raise ClimbRefused(
                    f"{key} {value!r} is in both the search and the held-out set: "
                    f"{', '.join(sorted(set(searched[value])))} and {', '.join(sorted(set(held)))}"
                )
    for key in split_by.stratify:
        searched = _index(search, key)
        for case in held_out:
            for value in _values(case, key):
                if value not in searched:
                    raise ClimbRefused(
                        f"{key} {value!r} of held-out case {case.id} is in no search case: "
                        "the held-out set would test a family the search never saw"
                    )


def _group(case: Case, split_by: SplitBy) -> str:
    if not split_by.disjoint:
        return case.id
    return "\x1f".join("|".join(sorted(_values(case, key))) for key in split_by.disjoint)


def assign_splits(
    cases: Sequence[Case], split_by: SplitBy, *, held_out_share: float, seed: int
) -> tuple[Case, ...]:
    """Each case with its split set to ``full`` or ``held_out``, whole groups at a time, about
    ``held_out_share`` of the non-synthetic groups held out (rounded, at least one when the
    share is above zero and a group can be spared)."""
    groups = sorted({_group(c, split_by) for c in cases if not _synthetic(c)})
    ranked = sorted(groups, key=lambda g: hashlib.sha256(f"{seed}\x1e{g}".encode()).hexdigest())
    want = round(len(ranked) * held_out_share)
    if held_out_share > 0 and want == 0 and len(ranked) > 1:
        want = 1
    held = set(ranked[:want])
    return tuple(
        c.model_copy(
            update={
                "split": "held_out" if not _synthetic(c) and _group(c, split_by) in held else "full"
            }
        )
        for c in cases
    )
