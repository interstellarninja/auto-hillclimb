"""The documentation, held to the code.

Every relative link resolves; every ``python runnable`` block runs; every ``yaml climb`` block
is a valid declaration; every config key, CLI command and flag, run-directory field, closed
vocabulary, event and entry point in the reference exists in the code, and every one in the
code is documented; every mermaid block opens with a diagram type and closes what it opens;
every page is reachable from the docs index and listed in ``llms.txt``.

A ``python runnable`` block is run as a reader would run it from a clone of the repository:
the blocks of one page in order, in one namespace, in a folder holding a copy of
``examples/``.
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import tomllib
import typing
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from auto_hillclimb.api.cli import main
from auto_hillclimb.core import types
from auto_hillclimb.core.types import Climb

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
REFERENCE = DOCS / "reference"

#: Markdown read by people and agents: the docs tree and the root files that point into it.
PAGES = sorted([*DOCS.rglob("*.md"), ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "CLAUDE.md"])
#: Dated records written before these docs, kept as they were written.
HISTORICAL = frozenset((DOCS / "notes").glob("*.md"))
CURRENT = [p for p in PAGES if p not in HISTORICAL]

_FENCE = re.compile(r"^```([^\n`]*)\n(.*?)^```\s*$", re.M | re.S)
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")
_MERMAID_TYPES = frozenset(
    {"flowchart", "graph", "sequenceDiagram", "stateDiagram-v2", "classDiagram", "erDiagram"}
)


def _rel(page: Path) -> str:
    return page.relative_to(ROOT).as_posix()


def _blocks(page: Path) -> Iterator[tuple[str, str]]:
    for match in _FENCE.finditer(page.read_text("utf-8")):
        yield match.group(1).strip(), match.group(2)


def _with(info: str) -> list[Path]:
    return [p for p in CURRENT if any(i == info for i, _ in _blocks(p))]


def _prose(page: Path) -> str:
    """The page without its fenced blocks: a link in an example is not a link."""
    return _FENCE.sub("", page.read_text("utf-8"))


def _slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    text = re.sub(r"[`*]", "", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _anchors(page: Path) -> set[str]:
    return {
        _slug(line.lstrip("#")) for line in _prose(page).splitlines() if re.match(r"^#{1,6} ", line)
    }


def _sections(page: Path) -> dict[str, str]:
    """Each ``## title`` of a page (backticks around the title dropped) to its body."""
    parts = re.split(r"^## (.+)$", page.read_text("utf-8"), flags=re.M)
    return {t.strip().strip("`"): body for t, body in zip(parts[1::2], parts[2::2], strict=True)}


def _first_column(body: str) -> list[str]:
    return re.findall(r"^\| `([^`]+)` \|", body, re.M)


class TestLinks:
    @pytest.mark.parametrize("page", CURRENT, ids=_rel)
    def test_given_a_page_when_its_relative_links_are_followed_then_each_file_and_anchor_exists(
        self, page: Path
    ) -> None:
        broken: list[str] = []
        for target in _LINK.findall(_prose(page)):
            if re.match(r"^[a-z]+:", target):
                continue
            path, _, anchor = target.partition("#")
            dest = (page.parent / path).resolve() if path else page
            if not dest.exists() or (
                anchor and dest.suffix == ".md" and anchor not in _anchors(dest)
            ):
                broken.append(target)
        assert broken == []

    def test_given_the_docs_tree_when_listed_then_every_page_is_in_the_index_and_llms_txt(
        self,
    ) -> None:
        index = _prose(DOCS / "index.md")
        llms = (ROOT / "llms.txt").read_text("utf-8")
        pages = [p for p in DOCS.rglob("*.md") if p != DOCS / "index.md"]
        unindexed = [_rel(p) for p in pages if f"({p.relative_to(DOCS).as_posix()})" not in index]
        unlisted = [_rel(p) for p in pages if f"({_rel(p)})" not in llms]
        assert (unindexed, unlisted) == ([], [])

    def test_given_the_docs_when_read_then_none_names_a_local_home_folder(self) -> None:
        hits = [
            _rel(p)
            for p in [*CURRENT, ROOT / "llms.txt"]
            if re.search(r"/[U]sers/|/home/[a-z]", p.read_text("utf-8"))
        ]
        assert hits == []


class TestCodeBlocks:
    @pytest.mark.parametrize("page", _with("python runnable"), ids=_rel)
    def test_given_a_page_when_its_runnable_python_blocks_run_in_order_then_none_fails(
        self, page: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        monkeypatch.chdir(tmp_path)
        namespace: dict[str, object] = {"__name__": "__docs__"}
        for number, (info, body) in enumerate(_blocks(page), start=1):
            if info != "python runnable":
                continue
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    exec(compile(body, f"{_rel(page)} block {number}", "exec"), namespace)
            except Exception as exc:
                raise AssertionError(f"block {number} of {_rel(page)}: {exc!r}") from exc

    @pytest.mark.parametrize("page", _with("yaml climb"), ids=_rel)
    def test_given_a_page_when_its_climb_blocks_are_loaded_then_each_is_a_valid_declaration(
        self, page: Path
    ) -> None:
        for info, body in _blocks(page):
            if info == "yaml climb":
                Climb.model_validate(yaml.safe_load(body))

    @pytest.mark.parametrize("page", _with("mermaid"), ids=_rel)
    def test_given_a_page_when_its_mermaid_blocks_are_read_then_each_opens_and_closes_cleanly(
        self, page: Path
    ) -> None:
        for info, body in _blocks(page):
            if info != "mermaid":
                continue
            assert body.split()[0] in _MERMAID_TYPES
            for left, right in ("[]", "{}", "()"):
                assert body.count(left) == body.count(right), f"unbalanced {left}{right}"
            assert all(line.count('"') % 2 == 0 for line in body.splitlines()), "unclosed quote"


#: Each section of `docs/reference/config.md` and the model whose keys it lists.
CONFIG_MODELS: dict[str, type[BaseModel]] = {
    "Climb": types.Climb,
    "surface": types.Surface,
    "budget": types.Budget,
    "binds": types.Binds,
    "split_by": types.SplitBy,
    "thresholds": types.Threshold,
    "failure_routing": types.FailureRouting,
    "carry_over": types.CarryOver,
    "carry_over.models.<label>": types.CarryModel,
}


def _shown_default(field: FieldInfo) -> str:
    """A field's default as the config reference writes it."""
    if field.is_required():
        return "required"
    value = field.get_default(call_default_factory=True)
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict):
        return "{}"
    if isinstance(value, tuple | list):
        return "[]"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value) or '""'


class TestConfigReference:
    @pytest.mark.parametrize("title", sorted(CONFIG_MODELS))
    def test_given_a_config_model_when_its_section_is_read_then_every_key_and_default_match(
        self, title: str
    ) -> None:
        sections = _sections(REFERENCE / "config.md")
        rows = re.findall(r"^\| `([a-z_]+)` \| [^|]+ \| ([^|]+) \|", sections[title], re.M)
        documented = {key: default.strip().strip("`") for key, default in rows}
        fields = CONFIG_MODELS[title].model_fields
        assert documented == {key: _shown_default(field) for key, field in fields.items()}


def _help(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit):
        main([*argv, "--help"])
    return out.getvalue()


def _flags(text: str) -> set[str]:
    return set(re.findall(r"--[a-z][a-z-]*", text)) - {"--help"}


def _commands() -> dict[str, set[str]]:
    """Each command (``bench fetch`` for a nested one) to the flags its parser declares."""
    top = re.search(r"\{([a-z,-]+)\}", _help())
    assert top is not None
    found: dict[str, set[str]] = {}
    for command in top.group(1).split(","):
        text = _help(command)
        nested = re.search(r"^\s+\{([a-z,-]+)\}", text, re.M)
        if nested is None:
            found[command] = _flags(text)
        for action in nested.group(1).split(",") if nested else ():
            found[f"{command} {action}"] = _flags(_help(command, action))
    return found


class TestCliReference:
    def test_given_the_parser_when_compared_with_the_reference_then_commands_and_flags_match(
        self,
    ) -> None:
        documented = {
            title.removeprefix("auto-hillclimb "): set(re.findall(r"`(--[a-z][a-z-]*)", body))
            for title, body in _sections(REFERENCE / "cli.md").items()
            if title.startswith("auto-hillclimb ")
        }
        assert documented == _commands()


#: Each section of `docs/reference/run-directory.md` and the record whose fields it lists.
RECORD_MODELS: dict[str, type[BaseModel]] = {
    "state.json": types.ClimbState,
    "state.json: proposals": types.ProposalRecord,
    "state.json: selections": types.Selection,
    "state.json: standings": types.ArmStanding,
    "state.json: carry_over": types.CarryResult,
    "state.json: terminal": types.Terminal,
    "cases.jsonl": types.CaseResult,
    "ledger.jsonl": types.LedgerRow,
    "arms/<id>/arm.json": types.Arm,
    "queues/<route>.jsonl": types.QueueEntry,
    "outcomes.jsonl": types.LateOutcome,
}


class TestRunDirectoryReference:
    @pytest.mark.parametrize("title", sorted(RECORD_MODELS))
    def test_given_a_record_type_when_its_section_is_read_then_every_field_is_listed(
        self, title: str
    ) -> None:
        listed = _first_column(_sections(REFERENCE / "run-directory.md")[title])
        assert sorted(listed) == sorted(RECORD_MODELS[title].model_fields)

    def test_given_the_ledger_writer_when_its_files_are_read_then_each_is_documented(
        self,
    ) -> None:
        from auto_hillclimb.services import ledger

        doc = (REFERENCE / "run-directory.md").read_text("utf-8")
        written = re.findall(r"^<run>/(\S+)", ledger.__doc__ or "", re.M)
        assert written != []
        assert [name for name in written if f"`{name}`" not in doc] == []


#: Each section of `docs/reference/vocabularies.md` and the closed type it lists.
VOCABULARIES: dict[str, typing.Any] = {
    "AttemptStatus": types.AttemptStatus,
    "CaseStatus": types.CaseStatus,
    "Stage": types.Stage,
    "RowKind": types.RowKind,
    "TerminalKind": types.TerminalKind,
    "ArmKind": types.ArmKind,
    "Split": types.Split,
    "Route": types.Route,
    "Verdict": types.Verdict,
    "UsageRole": types.UsageRole,
    "VerifierClass": types.VerifierClass,
    "FailureRoute": types.FailureRoute,
    "RouteSignal": types.RouteSignal,
    "Lever": types.Lever,
    "CarryVerdict": types.CarryVerdict,
    "Goal": types.Goal,
    "ThresholdOp": types.ThresholdOp,
}


class TestVocabularyReference:
    @pytest.mark.parametrize("name", sorted(VOCABULARIES))
    def test_given_a_closed_type_when_its_section_is_read_then_every_member_is_listed(
        self, name: str
    ) -> None:
        listed = _first_column(_sections(REFERENCE / "vocabularies.md")[name])
        assert sorted(listed) == sorted(typing.get_args(VOCABULARIES[name]))

    def test_given_the_source_when_every_event_written_is_found_then_each_is_listed(
        self,
    ) -> None:
        source = "\n".join(
            p.read_text("utf-8") for p in (ROOT / "src" / "auto_hillclimb").rglob("*.py")
        )
        written = set(re.findall(r'(?:_enter|\.event)\(\s*"([a-z_]+)"', source))
        listed = _first_column(_sections(REFERENCE / "vocabularies.md")["Events"])
        assert sorted(listed) == sorted(written)


class TestEntryPointReference:
    def test_given_pyproject_when_its_entry_points_are_read_then_every_group_and_name_is_listed(
        self,
    ) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
        doc = (REFERENCE / "entry-points.md").read_text("utf-8")
        rows = {
            (group, name, value)
            for group, entries in project["entry-points"].items()
            for name, value in entries.items()
        }
        registered = r"^\| `([a-z_.]+)` \| `([a-z_]+)` \| `([a-z_.]+:create)` \|"
        documented = set(re.findall(registered, doc, re.M))
        assert documented == rows


class TestAgentContext:
    def test_given_agents_md_when_read_then_it_names_every_check_ci_runs(self) -> None:
        agents = (ROOT / "AGENTS.md").read_text("utf-8")
        checks = ("ruff check .", "ruff format --check .", "mypy src tests", "uv run pytest")
        assert [c for c in checks if c not in agents] == []

    def test_given_claude_md_when_read_then_it_points_at_agents_md(self) -> None:
        assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text("utf-8")
