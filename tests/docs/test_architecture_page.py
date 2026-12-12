"""The architecture page, held to the code.

``docs/architecture.html`` is one self-contained page: well-formed, no script, stylesheet or
font from anywhere, every link resolving, and its state diagram, axes table, run-mode table,
ports and exit-code table naming exactly what the code names.
"""

from __future__ import annotations

import ast
import re
import typing
from html.parser import HTMLParser
from importlib.metadata import entry_points
from pathlib import Path

from auto_hillclimb.api.command import ExitCode
from auto_hillclimb.core.climb import Axis, RunMode
from auto_hillclimb.core.records import TerminalKind

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGE = DOCS / "architecture.html"
MACHINE = ROOT / "src" / "auto_hillclimb" / "engine" / "machine.py"
PORTS = ROOT / "src" / "auto_hillclimb" / "core" / "ports.py"

#: Pages this one links that land from a branch merged beside it.
LANDS_BESIDE: frozenset[str] = frozenset()

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.open: list[str] = []
        self.mismatched: list[str] = []
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.sources: list[str] = []
        self.tags: list[str] = []
        self.states: list[str] = []
        self._state = False
        self._table: str | None = None
        self._cell: list[str] | None = None
        self._row: list[str] = []
        self.tables: dict[str, list[list[str]]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._attrs(tag, attrs)
        if tag not in _VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._attrs(tag, attrs)

    def _attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        found = dict(attrs)
        self.tags.append(tag)
        if found.get("id"):
            self.ids.add(str(found["id"]))
        if tag == "a" and found.get("href"):
            self.links.append(str(found["href"]))
        if found.get("src"):
            self.sources.append(str(found["src"]))
        self._state = tag == "text" and found.get("class") == "st"
        if tag == "table" and found.get("id"):
            self._table = str(found["id"])
            self.tables[self._table] = []
        if self._table and tag == "tr":
            self._row = []
        if self._table and tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if not self.open or self.open[-1] != tag:
            self.mismatched.append(tag)
            return
        self.open.pop()
        self._state = False
        if self._table and tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        if self._table and tag == "tr":
            self.tables[self._table].append(self._row)
        if tag == "table":
            self._table = None

    def handle_data(self, data: str) -> None:
        if self._state:
            self.states.append(data.strip())
        if self._cell is not None:
            self._cell.append(data)


def _read() -> tuple[_Page, str]:
    text = PAGE.read_text("utf-8")
    page = _Page()
    page.feed(text)
    page.close()
    return page, text


def _column(page: _Page, table: str, index: int) -> set[str]:
    return {row[index] for row in page.tables[table][1:]}


class TestArchitecturePage:
    def test_given_the_page_when_parsed_then_every_element_it_opens_is_closed_in_order(
        self,
    ) -> None:
        page, _ = _read()
        assert (page.open, page.mismatched) == ([], [])

    def test_given_the_page_when_read_then_it_loads_nothing_from_anywhere(self) -> None:
        page, text = _read()
        assert (
            [t for t in page.tags if t in ("script", "link", "iframe", "img")],
            page.sources,
            re.findall(r"@import|url\(\s*['\"]?[a-z]+:", text),
        ) == ([], [], [])

    def test_given_the_page_when_its_links_are_followed_then_each_file_and_anchor_exists(
        self,
    ) -> None:
        page, _ = _read()
        broken: list[str] = []
        for link in page.links:
            path, _, anchor = link.partition("#")
            if not path:
                if anchor not in page.ids:
                    broken.append(link)
                continue
            if re.match(r"^[a-z]+:", path) or path in LANDS_BESIDE:
                continue
            if not (PAGE.parent / path).resolve().exists():
                broken.append(link)
        assert broken == []

    def test_given_the_state_diagram_when_read_then_each_state_is_one_the_machine_names(
        self,
    ) -> None:
        page, _ = _read()
        machine = MACHINE.read_text("utf-8")
        unknown = [s for s in page.states if f'"{s}"' not in machine]
        missing = set(typing.get_args(TerminalKind)) - set(page.states)
        assert (unknown, missing) == ([], set())

    def test_given_the_axes_table_when_read_then_it_lists_every_axis_and_no_other(
        self,
    ) -> None:
        page, _ = _read()
        assert _column(page, "axes", 0) == set(typing.get_args(Axis))

    def test_given_the_run_mode_table_when_read_then_it_has_every_target_and_every_mode(
        self,
    ) -> None:
        page, _ = _read()
        table = page.tables["modes-by-target"]
        targets = {e.name for e in entry_points(group="auto_hillclimb.targets")}
        assert (set(table[0][1:]), _column(page, "modes-by-target", 0)) == (
            set(typing.get_args(RunMode)),
            targets,
        )

    def test_given_the_ports_when_read_then_the_page_names_every_protocol_in_ports_py(
        self,
    ) -> None:
        _, text = _read()
        tree = ast.parse(PORTS.read_text("utf-8"))
        protocols = {
            node.name
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and any(isinstance(b, ast.Name) and b.id == "Protocol" for b in node.bases)
        }
        assert protocols and sorted(p for p in protocols if not re.search(rf"\b{p}\b", text)) == []

    def test_given_the_exit_code_table_when_read_then_it_matches_the_exit_codes(self) -> None:
        page, _ = _read()
        rows = {(row[0], row[1]) for row in page.tables["exit-codes"][1:]}
        assert rows == {(str(code.value), code.name) for code in ExitCode}

    def test_given_the_page_when_measured_then_it_is_under_150_kb(self) -> None:
        assert PAGE.stat().st_size < 150_000
