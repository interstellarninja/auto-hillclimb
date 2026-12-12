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
import importlib
import io
import json
import pkgutil
import re
import shlex
import shutil
import tomllib
import typing
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from auto_hillclimb import core
from auto_hillclimb.api.cli import main
from auto_hillclimb.core import arms_race, auto, decisions, legacy, types, users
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
    """Each heading's anchor, and each explicit one (``<a id="..."></a>``): a heading that
    changed keeps its old anchor that way."""
    prose = _prose(page)
    headings = {
        _slug(line.lstrip("#")) for line in prose.splitlines() if re.match(r"^#{1,6} ", line)
    }
    return headings | set(re.findall(r'<a id="([^"]+)"></a>', prose))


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
        assert (
            unindexed,
            unlisted,
        ) == ([], [])

    def test_given_a_heading_renamed_to_a_status_word_when_linked_by_its_old_anchor_then_it_holds(
        self,
    ) -> None:
        old = {"race-built", "line-built", "archive-built", "frontier-built"}
        assert old <= _anchors(DOCS / "concepts" / "topologies.md")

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
    "goal.yaml": auto.AutoGoal,
    "floor": types.Floor,
    "widened_from": types.WidenedFrom,
    "An arms race": arms_race.ArmsRace,
    "An arms race leg": arms_race.Leg,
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
    "state.json: compositions": types.CompositionRecord,
    "state.json: selections": types.Selection,
    "state.json: standings": types.ArmStanding,
    "state.json: carry_over": types.CarryResult,
    "state.json: classifications": types.ClassificationRecord,
    "state.json: terminal": types.Terminal,
    "cases.jsonl": types.CaseResult,
    "ledger.jsonl": types.LedgerRow,
    "arms/<id>/arm.json": types.Arm,
    "queues/<route>.jsonl": types.QueueEntry,
    "outcomes.jsonl": types.LateOutcome,
    "lessons.jsonl": types.LessonRecord,
    "reservations.jsonl": types.ReservationEntry,
    "asks.jsonl": decisions.Ask,
    "decisions.jsonl": decisions.Decision,
    "messages.jsonl": decisions.Message,
    "admissions.jsonl": decisions.Admission,
    "invalid-answers.jsonl": decisions.InvalidAnswer,
    "drive.jsonl": auto.DriveEntry,
    "drive.jsonl: action": auto.DriverStep,
    "goal end.json": auto.GoalEnd,
    "legs.jsonl": arms_race.ArmsRaceLegRecord,
    "race end.json": arms_race.ArmsRaceEnd,
    "work/<arm>/<case>/<t>.user-calls.jsonl": users.UserCall,
    "user-calls.jsonl: request": users.UserRequest,
    "user-calls.jsonl: reply": users.UserReply,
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
        from auto_hillclimb.services import arms_race as race_record
        from auto_hillclimb.services import decisions as owner_record
        from auto_hillclimb.services import goals, ledger

        doc = (REFERENCE / "run-directory.md").read_text("utf-8")
        writers = (ledger, owner_record, goals, race_record)
        written = re.findall(
            r"^<(?:run|goal|race)>/(\S+)", "".join(w.__doc__ or "" for w in writers), re.M
        )
        assert "legs.jsonl" in written
        assert written != []
        assert [name for name in written if f"`{name}`" not in doc] == []


def _closed_types() -> dict[str, typing.Any]:
    """Every ``Literal`` type defined at module level in ``core``, by name: each is a closed
    vocabulary with its own section in `docs/reference/vocabularies.md`."""
    found: dict[str, typing.Any] = {}
    for module in pkgutil.iter_modules(core.__path__):
        loaded = importlib.import_module(f"{core.__name__}.{module.name}")
        for name, value in vars(loaded).items():
            if not name.startswith("_") and typing.get_origin(value) is typing.Literal:
                assert found.setdefault(name, value) == value, f"{name} is defined twice"
    return found


#: Each section of `docs/reference/vocabularies.md` and the closed type it lists.
VOCABULARIES = _closed_types()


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

    def test_given_pyproject_when_its_entry_points_are_read_then_agents_md_lists_each_by_group(
        self,
    ) -> None:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
        agents = (ROOT / "AGENTS.md").read_text("utf-8")
        row = re.search(r"^\| `src/auto_hillclimb/adapters/` \| (.*) \|$", agents, re.M)
        assert row is not None
        listed = {
            group: sorted(re.findall(r"`([a-z_]+)`", names))
            for group, names in re.findall(r"([a-z_]+) \(([^)]*)\)", row.group(1))
        }
        assert listed == {
            group.removeprefix("auto_hillclimb."): sorted(entries)
            for group, entries in project["entry-points"].items()
        }


class TestRenamedNames:
    def test_given_the_table_of_renamed_names_when_compared_with_the_reference_then_both_match(
        self,
    ) -> None:
        body = _sections(REFERENCE / "deprecated-names.md")["Renamed"]
        listed = set(re.findall(r"^\| `([^`]+)` \| `([^`]+)` \|", body, re.M))
        assert listed == {(r.old, r.new) for r in legacy.RENAMED}


class TestAgentContext:
    def test_given_agents_md_when_read_then_it_names_every_check_ci_runs(self) -> None:
        agents = (ROOT / "AGENTS.md").read_text("utf-8")
        checks = ("ruff check .", "ruff format --check .", "mypy src tests", "uv run pytest")
        assert [c for c in checks if c not in agents] == []

    def test_given_claude_md_when_read_then_it_points_at_agents_md(self) -> None:
        assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text("utf-8")


def _json(*argv: str) -> dict[str, object]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main([*argv, "--json"])
    document = json.loads(out.getvalue())
    assert isinstance(document, dict)
    return document


class TestJsonReference:
    def test_given_each_read_only_command_when_run_with_json_then_its_keys_are_the_documented_ones(
        self, tmp_path: Path
    ) -> None:
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        runs = tmp_path / "runs"
        with contextlib.redirect_stdout(io.StringIO()):
            main(["run", str(tmp_path / "examples" / "fake_climb.yaml"), "--runs-dir", str(runs)])
        run_dir = str(runs / "fake-climb")
        report = _json("report", run_dir)
        doctor = _json("doctor")
        replay = _json("replay", run_dir)
        printed = {
            "status <run_dir>": list(_json("status", run_dir)),
            "status --runs-dir DIR": list(_json("status", "--runs-dir", str(runs))),
            "report <run_dir>": list(report),
            "report: spend": list(typing.cast(dict[str, object], report["spend"])),
            "report --compare": list(_json("report", "--compare", run_dir, run_dir)),
            "replay": list(replay),
            "replay: replays": list(typing.cast(list[dict[str, object]], replay["replays"])[0]),
            "asks": list(_json("asks", run_dir, "--log")),
            "doctor": list(doctor),
            "doctor: checks": list(typing.cast(list[dict[str, object]], doctor["checks"])[0]),
        }
        sections = _sections(REFERENCE / "json-output.md")
        assert {title: _first_column(sections[title]) for title in printed} == printed


class TestExitCodes:
    def test_given_the_exit_code_enum_when_compared_with_the_reference_then_both_match(
        self,
    ) -> None:
        from auto_hillclimb.api.command import ExitCode

        body = _sections(REFERENCE / "cli.md")["Exit codes"]
        listed = re.findall(r"^\| (\d+) \| `([A-Z_]+)` \|", body, re.M)
        assert [(int(code), name) for code, name in listed] == [(c.value, c.name) for c in ExitCode]


class TestProvedRefs:
    def test_given_the_targets_proved_refs_when_compared_with_the_reference_then_both_match(
        self,
    ) -> None:
        from auto_hillclimb.api.targets import PROCESS_TARGETS

        body = _sections(REFERENCE / "cli.md")["auto-hillclimb target fetch"]
        listed = dict(re.findall(r"^\| `([a-z]+)` \| ([^|]+) \|", body, re.M))
        assert {
            name: None if "not written down" in shown else shown.strip().strip("`")
            for name, shown in listed.items()
        } == {name: needs.proved_ref for name, needs in PROCESS_TARGETS.items()}


QUICKSTART = DOCS / "guides" / "quickstart-hermes.md"


def _cli_lines(body: str) -> list[tuple[list[str], str]]:
    """Each line of a shell block that runs ``auto-hillclimb``: its arguments (up to a
    redirection or a trailing ``&``) and its trailing comment."""
    found: list[tuple[list[str], str]] = []
    for line in body.splitlines():
        if "auto-hillclimb " not in line:
            continue
        command, _, comment = line[line.index("auto-hillclimb ") :].partition("  #")
        words = shlex.split(command)[1:]
        shell = [i for i, w in enumerate(words) if w[:1] in "&>|" or w.startswith("2>")]
        found.append((words[: shell[0]] if shell else words, comment.strip()))
    return found


GUIDES = sorted((DOCS / "guides").glob("*.md"))
_ACTIVATE = "source .venv/bin/activate"


class TestGuideCommands:
    def test_given_a_guide_when_its_shell_blocks_are_read_then_no_command_is_bare(
        self,
    ) -> None:
        """A fresh clone's ``auto-hillclimb`` is not on PATH: a guide runs it through
        ``uv run``, or activates the environment once at the top of the page."""
        bare = [
            f"{_rel(page)}: {line.strip()}"
            for page in GUIDES
            if _ACTIVATE not in page.read_text("utf-8")
            for info, body in _blocks(page)
            if info.split(" ")[0] in {"bash", "sh", "shell", "console"}
            for line in body.splitlines()
            if re.match(r"^(\$ )?auto-hillclimb\b", line.strip())
        ]
        assert bare == []


class TestQuickstart:
    def test_given_the_quickstart_when_its_offline_block_runs_in_order_then_each_exit_matches(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        monkeypatch.chdir(tmp_path)
        climbs = [body for info, body in _blocks(QUICKSTART) if info == "yaml climb"]
        (tmp_path / "climb.yaml").write_text(climbs[0], "utf-8")
        (offline,) = [body for info, body in _blocks(QUICKSTART) if info == "bash offline"]
        ran: list[tuple[str, int]] = []
        for argv, comment in _cli_lines(offline):
            with contextlib.redirect_stdout(io.StringIO()):
                code = main(argv)
            expected = {int(c) for c in comment.removeprefix("exit ").split("|")}
            ran.append((" ".join(argv[:2]), code))
            assert code in expected, f"{argv}: exit {code}, the guide says {comment}"
        assert len(ran) == 11
        assert (tmp_path / "runs" / "quickstart" / "release").is_dir()

    def test_given_the_quickstart_when_every_command_in_it_is_parsed_then_each_exists(
        self,
    ) -> None:
        from auto_hillclimb.api.cli import build_parser

        parser = build_parser()
        lines = [
            argv
            for info, body in _blocks(QUICKSTART)
            if info.startswith("bash")
            for argv, _ in _cli_lines(body)
        ]
        assert len(lines) > 11
        for argv in lines:
            parser.parse_args(argv)


def _package(page: Path, module: str, out: Path) -> tuple[Path, str]:
    """A page's first runnable block as the installed module ``module`` under ``out``, and
    the page's contract test file (the ``python`` block that subclasses a contract)."""
    blocks = list(_blocks(page))
    source = next(body for info, body in blocks if info == "python runnable")
    test = next(body for info, body in blocks if info == "python" and "Contract)" in body)
    (out / module).mkdir(parents=True)
    (out / module / "__init__.py").write_text(source, "utf-8")
    return out, test


class TestContractsFromOutside:
    @pytest.mark.parametrize(
        ("page", "module"),
        [
            ("target-adapter.md", "auto_hillclimb_persona"),
            ("benchmark-adapter.md", "auto_hillclimb_pattern"),
        ],
    )
    def test_given_a_guides_contract_snippet_when_run_as_documented_then_it_passes(
        self, page: str, module: str, tmp_path: Path
    ) -> None:
        """The guide's command, from the clone root, on a test file kept outside the repo:
        ``PYTHONPATH=. uv run pytest -c pyproject.toml ../my-adapter/test_....py``."""
        import os
        import subprocess
        import sys

        adapter, test = _package(DOCS / "guides" / page, module, tmp_path / "my-adapter")
        (adapter / "test_contract.py").write_text(test, "utf-8")
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([".", str(adapter)])}
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-c",
                "pyproject.toml",
                "-q",
                "-p",
                "no:cacheprovider",
                str(adapter),
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stdout[-6000:]
        assert "skipped" not in done.stdout, done.stdout[-2000:]


class TestProposerBrief:
    def test_given_the_guides_brief_skeleton_when_tried_offline_then_every_blank_fills(
        self, tmp_path: Path
    ) -> None:
        """The skeleton in proposer.md, as the fake proposer tries a brief: checked at
        declare, rendered each epoch into the epoch's session."""
        (skeleton,) = [
            body
            for info, body in _blocks(DOCS / "guides" / "proposer.md")
            if info == "markdown brief"
        ]
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        (tmp_path / "brief.md").write_text(skeleton, "utf-8")
        declared = yaml.safe_load((tmp_path / "examples" / "fake_climb.yaml").read_text("utf-8"))
        declared["proposer_options"]["prompt_path"] = str(tmp_path / "brief.md")
        (tmp_path / "examples" / "brief.yaml").write_text(yaml.safe_dump(declared), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            assert (
                main(
                    ["run", str(tmp_path / "examples" / "brief.yaml"), "--runs-dir", str(tmp_path)]
                )
                == 0
            )
        session = tmp_path / declared["id"] / "proposals" / "epoch-1" / "session.jsonl"
        [record] = [json.loads(line) for line in session.read_text("utf-8").splitlines()]
        assert record["type"] == "brief"
        assert "$" not in record["text"].replace("US dollars", "")
        assert "This is epoch\n1." in record["text"]

    def test_given_the_quickstarts_soul_brief_when_tried_offline_then_every_blank_fills(
        self, tmp_path: Path
    ) -> None:
        """The brief the hermes quickstart copies, as the fake proposer tries it."""
        brief = "examples/lab_hermes/soul-brief.md"
        assert f"cp {brief} brief.md" in QUICKSTART.read_text("utf-8")
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        declared = yaml.safe_load((tmp_path / "examples" / "fake_climb.yaml").read_text("utf-8"))
        declared["proposer_options"]["prompt_path"] = str(tmp_path / brief)
        (tmp_path / "examples" / "brief.yaml").write_text(yaml.safe_dump(declared), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            assert (
                main(
                    ["run", str(tmp_path / "examples" / "brief.yaml"), "--runs-dir", str(tmp_path)]
                )
                == 0
            )
        session = tmp_path / declared["id"] / "proposals" / "epoch-1" / "session.jsonl"
        [record] = [json.loads(line) for line in session.read_text("utf-8").splitlines()]
        assert "$" not in record["text"].replace("US dollars", "")
        assert "This is epoch 1." in record["text"]


#: Text read by people and agents that must not use a renamed name: the docs (not the dated
#: notes or the design record), the examples, and the package's own Markdown (the folder
#: CLAUDE.md files, the stock proposer prompt) and the root pages a stranger reads first.
OLD_NAME_PAGES = sorted(
    p
    for p in [
        *DOCS.rglob("*.md"),
        *(ROOT / "examples").rglob("*"),
        *(ROOT / "src").rglob("*.md"),
        *(ROOT / name for name in ("README.md", "AGENTS.md", "CONTRIBUTING.md", "SECURITY.md")),
        ROOT / "llms.txt",
    ]
    if p.suffix in {".md", ".yaml", ".yml", ".txt"}
    and p not in HISTORICAL
    and p != REFERENCE / "deprecated-names.md"
)
#: Old spellings that are ordinary words elsewhere ("the hard gate", "the target adapter"):
#: only the stale forms are looked for.
_STALE_FORMS: dict[str, tuple[str, ...]] = {
    "gate": (r"`gate`", r"\ba gate's\b", r"\beach gate's\b", r"\bat a gate\b", r"person-only gate"),
    "goal": (r"\bgoal: beat_", r"`goal:`"),
    "target": (r"episode's target\b", r"`target` is what a right answer"),
    "provenance": (r"`provenance` metadata", r'"provenance": "(recorded|synthetic|override)"'),
    "environment": (r"\bcase\.environment\b",),
    "environments": (r"`environments`", r"benchmark: environments\b", r"check environments\b"),
    "route": (r"\bthe route command\b", r"auto-hillclimb route\b", r"`route` command"),
    # The person-only step after a climb is the release; promote is the step in the loop.
    "promotion": (r"\bpromotion\b",),
    "promotion-check": (r"\bpromotion-check\b",),
    "approve": (r"auto-hillclimb approve\b", r"`approve <", r"the `approve` command"),
    "promote": (r"`promote` ask", r"\bpromote ask\b", r"kind: promote\b", r"\bpromote\.[er]\d"),
    "stopped": (r"goal ended `stopped`",),
    "clears": (r"`clears`",),
    "path:": (r"`path:",),
    # The climb's round is the epoch; a backticked `round` is the `id_scheme` value a run
    # directory declared before the rename keeps, and an agent's tool rounds are its own.
    "round": (r"(?<![\w.$`-])(?<!tool )round(?![\w`-])",),
    "rounds": (r"^\s*rounds:", r"`rounds`"),
    # The cheap stage is the spike run; "cheap first readings" is the ordinary word.
    "cheap": (r"`cheap`", r"\bcheap[ -]stage", r'"cheap"', r"\bsplit: cheap\b", r"--> cheap\b"),
    # The `fake_graph` target's `loop` node keeps `max_rounds` (its evaluator's rounds).
    "max_rounds": (r"(?<![\w\"-])max_rounds(?![\w\"-])",),
}
#: Where an old spelling is the point: the page says it is the old name.
_OLD_NAME_SAID = {
    ("docs/guides/proposer.md", "$noise_floor"),
    ("docs/concepts/vocabulary.md", "scripted user"),
    ("docs/concepts/vocabulary.md", "noise_floor"),
    ("docs/reference/run-directory.md", "base_id"),
    # The hermes agent's own tool rounds, which the brief asks an arm to change.
    ("examples/hermes_budget/brief.md", "round"),
    # The example goal's own words, kept: a goal folder compares its goal on resume.
    ("examples/fake_goal.yaml", "promote"),
    # Case files keep their bytes: the benchmark's hash is taken over them, so a run directory
    # declared on them resumes.
    ("examples/fake_bench/cases.yaml", "cheap"),
    ("examples/auto_mode/cases.yaml", "cheap"),
    # The `fake_graph` target's `loop` node: its evaluator's rounds, not the climb's.
    ("docs/reference/adapters.md", "max_rounds"),
}


def _stale(old: str, kind: str) -> tuple[str, ...]:
    if old in _STALE_FORMS:
        return _STALE_FORMS[old]
    word = re.escape(old)
    # A type is code: only its backticked spelling counts ("## Goal" is a heading).
    return (rf"`{word}`",) if kind == "type" else (rf"(?<![\w.$-]){word}(?![\w-])",)


class TestOldNames:
    def test_given_the_renamed_names_when_the_current_text_is_read_then_no_old_spelling_is_left(
        self,
    ) -> None:
        found = sorted(
            f"{_rel(page)}:{n}: {r.old} (now {r.new})"
            for page in OLD_NAME_PAGES
            for n, line in enumerate(page.read_text("utf-8").splitlines(), 1)
            for r in {(r.old, r.kind): r for r in legacy.RENAMED}.values()
            if (_rel(page), r.old) not in _OLD_NAME_SAID
            and any(re.search(form, line) for form in _stale(r.old, r.kind))
        )
        assert found == []


_KINDS = {
    "targets": "target",
    "benchmarks": "benchmark",
    "proposers": "proposer",
    "failure_classifiers": "failure classifier",
    "owners": "owner",
    "drivers": "driver",
    "users": "user",
}


class TestBundledAdapters:
    def test_given_pyproject_when_its_entry_points_are_read_then_each_has_a_row_and_a_section(
        self,
    ) -> None:
        """Every bundled adapter has a row in the summary table of reference/adapters.md and
        a section whose heading names it (`` `fake` proposer and classifier`` counts)."""
        project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
        page = (REFERENCE / "adapters.md").read_text("utf-8")
        rows = set(re.findall(r"^\| `([a-z_]+)` \| ([a-z ]+) \|", page, re.M))
        headings = re.findall(r"^## `([a-z_]+)` (.+)$", page, re.M)
        wanted = {
            (name, _KINDS[group.removeprefix("auto_hillclimb.")])
            for group, entries in project["entry-points"].items()
            for name in entries
        }
        assert sorted(wanted - rows) == []
        unsectioned = [
            (name, kind)
            for name, kind in wanted
            if not any(h == name and kind.split()[-1] in rest for h, rest in headings)
        ]
        assert unsectioned == []


class TestErrorTable:
    def test_given_core_errors_when_compared_with_the_ports_page_then_each_has_a_row(
        self,
    ) -> None:
        """Every exception `core/errors.py` defines has a row, and each one that does not
        derive from `AutoHillclimbError` is named in the sentence above the table."""
        from auto_hillclimb.core import errors

        body = _sections(REFERENCE / "ports.md")["Errors"]
        rows = set(_first_column(body))
        defined = {
            name: cls
            for name, cls in vars(errors).items()
            if isinstance(cls, type)
            and issubclass(cls, Exception)
            and cls.__module__ == errors.__name__
        }
        assert sorted(set(defined) - {"AutoHillclimbError"} - rows) == []
        outside = [n for n, c in defined.items() if not issubclass(c, errors.AutoHillclimbError)]
        sentence = body.split("|", 1)[0]
        assert [n for n in outside if f"`{n}`" not in sentence] == []


class TestNoReviewMarker:
    def test_given_the_docs_when_read_then_no_page_carries_the_internal_name_review_marker(
        self,
    ) -> None:
        """A name not settled says "the name may change before 1.0", not the internal
        review word."""
        pages = [p for p in CURRENT if p.is_relative_to(DOCS) or p.is_relative_to(ROOT / "src")]
        assert [_rel(p) for p in pages if "PROPOSED" in p.read_text("utf-8")] == []
