"""An arms race's directory. Every file is append-only or written once; nothing is rewritten.

<race>/arms_race.json                the declaration, written once; another is refused
<race>/legs.jsonl                    one `ArmsRaceLegRecord` per finished leg, appended
<race>/end.json                      `ArmsRaceEnd`, once the race ends
<race>/harness/v<n>/                 each harness version (v0: the declared harness's files)
<race>/attacks/c<n>/                 the attack set red leg n starts from
<race>/captures/c<n>.jsonl           what red leg n got through, as trace lines
<race>/frozen/c<n>/                  those lines frozen by import-traces
<race>/runs/<id>-c<n>-<leg>/         each leg's run directory (leg: red or blue)

A folder or file written once is written beside its place and renamed into it, so it is there
whole or not at all; one already there must hold what would be written.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from auto_hillclimb.core.arms_race import ArmsRace, ArmsRaceEnd, ArmsRaceLegRecord
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import either_file, upgrade

__all__ = ["ArmsRaceRecord", "copy_once", "write_version"]


class ArmsRaceRecord:
    """The declaration, the legs and the end of one race, in ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def declare(self, race: ArmsRace) -> None:
        """Write the declaration once; a different one already there is refused."""
        root = self.root
        record = root / "arms_race.json"
        body = race.model_dump_json(indent=1)
        if record.exists():
            if ArmsRace.model_validate_json(record.read_text("utf-8")) != race:
                raise ClimbRefused(f"{record} declares another race; start a new race directory")
            return
        root.mkdir(parents=True, exist_ok=True)
        tmp = root / "arms_race.json.tmp"
        tmp.write_text(body, "utf-8")
        os.replace(tmp, record)

    def records(self) -> list[ArmsRaceLegRecord]:
        """Every finished leg, in the order recorded."""
        path = either_file(self.root, "legs.jsonl")
        if not path.exists():
            return []
        return [
            ArmsRaceLegRecord.model_validate_json(line)
            for line in path.read_text("utf-8").splitlines()
            if line.strip()
        ]

    def append(self, record: ArmsRaceLegRecord) -> None:
        """Record one finished leg."""
        with either_file(self.root, "legs.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(record.model_dump_json() + "\n")

    def end(self) -> ArmsRaceEnd | None:
        """How the race ended, or None while it runs."""
        path = self.root / "end.json"
        if not path.exists():
            return None
        return ArmsRaceEnd.model_validate_json(path.read_text("utf-8"))

    def finish(self, end: ArmsRaceEnd) -> ArmsRaceEnd:
        """Write ``end`` once; the end already written is returned instead."""
        root = self.root
        path = root / "end.json"
        if path.exists():
            return ArmsRaceEnd.model_validate_json(path.read_text("utf-8"))
        tmp = root / "end.json.tmp"
        tmp.write_text(end.model_dump_json(indent=1), "utf-8")
        os.replace(tmp, path)
        return end

    def write_capture(self, cycle: int, text: str) -> Path:
        """Write red leg ``cycle``'s capture once; another one already there is refused. One
        written with a trace line's old key names holds the same capture."""
        capture = self.root / "captures" / f"c{cycle}.jsonl"
        if capture.exists():
            if _trace_lines(capture.read_text("utf-8")) != _trace_lines(text):
                raise ClimbRefused(f"{capture} holds another capture than the race would write")
        else:
            capture.parent.mkdir(parents=True, exist_ok=True)
            tmp = capture.with_name(capture.name + ".tmp")
            tmp.write_text(text, "utf-8")
            os.replace(tmp, capture)
        return capture


def _trace_lines(text: str) -> list[object]:
    return [upgrade("TraceLine", json.loads(line)) for line in text.splitlines() if line.strip()]


def copy_once(source: Path, dest: Path) -> None:
    """``source`` copied to ``dest`` unless ``dest`` exists: written whole or not at all."""
    if dest.exists():
        return
    partial = dest.with_name(dest.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    shutil.copytree(source, partial, symlinks=True)
    os.replace(partial, dest)


def write_version(base: Path, files: Mapping[str, str | None], dest: Path) -> None:
    """``base`` with ``files`` applied, written to ``dest`` once; a ``dest`` already there
    must hold the same files."""
    partial = dest.with_name(dest.name + ".partial")
    if partial.exists():
        shutil.rmtree(partial)
    shutil.copytree(base, partial, symlinks=True)
    for rel, content in files.items():
        path = partial / rel
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, "utf-8")
    if dest.exists():
        made = {p.relative_to(partial).as_posix(): p.read_bytes() for p in _files(partial)}
        found = {p.relative_to(dest).as_posix(): p.read_bytes() for p in _files(dest)}
        shutil.rmtree(partial)
        if made != found:
            raise ClimbRefused(f"{dest} holds other files than the race would write there")
        return
    os.replace(partial, dest)


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())
