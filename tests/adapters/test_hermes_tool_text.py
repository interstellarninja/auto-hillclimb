"""The ``tool_text`` component of the hermes target: ``tool_text.yaml`` read and checked, an
arm that changes more than text refused, the file handed to the driver, and the driver's
registry patch, which changes description strings and nothing a tool does."""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import tarfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from auto_hillclimb.adapters.targets.hermes import factory
from auto_hillclimb.adapters.targets.hermes.adapter import DRIVER_PATH, TOOL_TEXT_JSON
from auto_hillclimb.adapters.targets.hermes.container import (
    TOOL_TEXT_IN,
    driver_command,
    run_files,
)
from auto_hillclimb.adapters.targets.hermes.surface import (
    COMPONENTS,
    TOOL_TEXT_FILE,
    load_home,
    load_tool_text,
)
from auto_hillclimb.core.components import open_components
from auto_hillclimb.core.errors import ArmRefused, TargetError
from auto_hillclimb.core.types import Arm, Climb, FileChange
from auto_hillclimb.services.metering import PriceTableMeter
from tests.adapters.test_hermes_target import World

TOOL_TEXT = """\
read_file:
  description: Read a text file. Read the whole file before you write about it.
  parameters:
    path: The file to read, relative to the case folder.
write_file:
  description: Write a text file, replacing what is there.
"""


def _driver() -> ModuleType:
    """The driver as a module: it imports nothing of hermes until it runs a turn."""
    spec = importlib.util.spec_from_file_location("hermes_driver_under_test", DRIVER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


driver = _driver()


def candidate(*files: FileChange) -> Arm:
    return Arm(id="e1-a1", parent_id="base", kind="candidate", files=files, fingerprint="f")


@pytest.fixture
def world(tmp_path: Path) -> World:
    made = World(tmp_path)
    (made.base / TOOL_TEXT_FILE).write_text(TOOL_TEXT, "utf-8")
    return made


class TestTheFile:
    def test_given_the_component_when_declared_then_it_is_the_one_file_on_the_tool_text_axis(
        self,
    ) -> None:
        on_axis = [c for c in COMPONENTS if c.axis == "tool_text"]
        assert [(c.name, c.include) for c in on_axis] == [("tool_text", (TOOL_TEXT_FILE,))]

    def test_given_a_home_with_tool_text_when_loaded_then_each_tool_holds_its_text(
        self, world: World
    ) -> None:
        home = load_home(world.base)
        assert sorted(home.tool_text) == ["read_file", "write_file"]
        assert home.tool_text["read_file"].parameters == {
            "path": "The file to read, relative to the case folder."
        }
        assert home.tool_text["write_file"].description == (
            "Write a text file, replacing what is there."
        )
        assert json.loads(home.tool_text_json)["write_file"] == {
            "description": "Write a text file, replacing what is there.",
            "parameters": {},
        }

    def test_given_a_home_without_tool_text_when_loaded_then_its_fingerprint_is_unchanged(
        self, world: World
    ) -> None:
        with_text = load_home(world.base)
        (world.base / TOOL_TEXT_FILE).unlink()
        without = load_home(world.base)
        assert without.tool_text == {}
        assert without.tool_text_json == ""
        assert with_text.fingerprint != without.fingerprint

    @pytest.mark.parametrize(
        ("text", "refusal"),
        [
            ("- read_file\n", "must map each tool's name to its text"),
            ("read_file:\n  description: x\n  type: object\n", "refused: type"),
            ("read_file:\n  parameters:\n    path:\n      type: string\n", "non-empty text"),
            ("read_file:\n  description: 3\n", "non-empty text"),
            ("read_file:\n  description: ''\n", "non-empty text"),
            ("read_file: {}\n", "must hold description, parameters or both"),
            ("'../x':\n  description: x\n", "is not a tool's name"),
            ("read_file: [\n", "is not valid YAML"),
        ],
    )
    def test_given_a_file_that_says_more_than_text_when_loaded_then_it_is_refused(
        self, tmp_path: Path, text: str, refusal: str
    ) -> None:
        (tmp_path / TOOL_TEXT_FILE).write_text(text, "utf-8")
        with pytest.raises(TargetError, match=refusal):
            load_tool_text(tmp_path)


class TestTheDeclaration:
    def test_given_a_climb_that_opens_tool_text_when_declared_then_the_component_is_opened(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "python").write_text("", "utf-8")
        monkeypatch.setenv(factory.HERMES_PYTHON_ENV, str(tmp_path / "python"))
        monkeypatch.setenv(factory.HERMES_EXPORT_ENV, str(tmp_path / "absent"))
        climb = Climb.model_validate(
            {
                "id": "c",
                "target": "hermes",
                "benchmark": "fake",
                "proposer": "fake",
                "reward_id": "criterion_pass_rate",
                "arms_per_epoch": 1,
                "surface": {
                    "kind": "hermes_home",
                    "root": "home",
                    "include": [TOOL_TEXT_FILE],
                    "components": ["tool_text"],
                },
                "budget": {
                    "cap_usd": 1.0,
                    "max_epochs": 1,
                    "case_timeout_s": 60,
                    "trials": 1,
                    "cell_estimate_usd": 0.1,
                },
                "target_options": {"model": "claude-sonnet-5-5"},
            }
        )
        target = factory.create(climb, PriceTableMeter())
        opened = open_components(climb.surface, target.components())
        assert [(c.name, c.axis) for c in opened] == [("tool_text", "tool_text")]


class TestTheArmCheck:
    async def test_given_an_arm_that_changes_only_text_when_built_then_it_is_a_new_variant(
        self, world: World
    ) -> None:
        target = world.target("ok")
        base = await world.variant(target)
        changed = TOOL_TEXT.replace("Read the whole file", "Read every page")
        built = await target.build(
            world.base,
            candidate(FileChange(path=TOOL_TEXT_FILE, content=changed)),
            world.run / "variants" / "e1-a1",
        )
        assert built.handle["fingerprint"] != base.handle["fingerprint"]

    @pytest.mark.parametrize(
        ("content", "refusal"),
        [
            (TOOL_TEXT + "patch:\n  description: Edit a file.\n", "adds the tool patch"),
            (TOOL_TEXT.split("write_file:")[0], "drops the tool write_file"),
            (
                TOOL_TEXT.replace(
                    "    path: The file to read, relative to the case folder.\n",
                    "    path: The file.\n    offset: Where to start.\n",
                ),
                "adds the argument read_file.offset",
            ),
            (
                TOOL_TEXT.replace(
                    "write_file:\n  description: Write a text file, replacing what is there.\n",
                    "write_file:\n  parameters:\n    content: The text.\n",
                ),
                "drops write_file's description",
            ),
            (None, "drops the tool read_file"),
        ],
    )
    async def test_given_an_arm_that_changes_which_tools_or_arguments_when_built_then_refused(
        self, world: World, content: str | None, refusal: str
    ) -> None:
        with pytest.raises(ArmRefused, match=refusal):
            await world.target("ok").build(
                world.base,
                candidate(FileChange(path=TOOL_TEXT_FILE, content=content)),
                world.run / "variants" / "e1-a1",
            )

    async def test_given_a_base_without_the_file_when_an_arm_adds_one_then_it_is_refused(
        self, world: World
    ) -> None:
        (world.base / TOOL_TEXT_FILE).unlink()
        with pytest.raises(ArmRefused, match="never which tools and arguments it names"):
            await world.target("ok").build(
                world.base,
                candidate(FileChange(path=TOOL_TEXT_FILE, content=TOOL_TEXT)),
                world.run / "variants" / "e1-a1",
            )


class TestTheRun:
    async def test_given_a_variant_with_tool_text_when_run_then_the_driver_is_handed_it(
        self, world: World
    ) -> None:
        await world.run_case("ok")
        seen = world.seen()
        root = Path(seen["home"]).parent
        at = seen["argv"].index("--tool-text")
        assert seen["argv"][at + 1] == str(root / TOOL_TEXT_JSON)
        assert json.loads(seen["tool_text"]) == json.loads(load_home(world.base).tool_text_json)
        # Beside the home, never in it: hermes itself reads nothing of it.
        assert seen["home_files"] == ["SOUL.md", "config.yaml"]
        run = next(r for r in world.trace() if r["kind"] == "run")
        assert run["tool_text"] == ["read_file", "write_file"]

    async def test_given_a_variant_without_tool_text_when_run_then_nothing_is_handed(
        self, world: World
    ) -> None:
        (world.base / TOOL_TEXT_FILE).unlink()
        await world.run_case("ok")
        assert "--tool-text" not in world.seen()["argv"]
        assert "tool_text" not in next(r for r in world.trace() if r["kind"] == "run")

    def test_given_tool_text_when_run_in_a_container_then_the_file_and_the_flag_go_in(
        self, tmp_path: Path
    ) -> None:
        script = tmp_path / "driver.py"
        script.write_text("pass\n", "utf-8")
        with tarfile.open(fileobj=io.BytesIO(run_files("s", "c", "t", script, '{"a": {}}'))) as tar:
            assert "tool_text.json" in tar.getnames()
        with tarfile.open(fileobj=io.BytesIO(run_files("s", "c", "t", script))) as tar:
            assert "tool_text.json" not in tar.getnames()
        argv = driver_command("box", "/app", 60, "ANTHROPIC_API_KEY", tool_text=True)
        assert argv[argv.index("--tool-text") + 1] == TOOL_TEXT_IN
        assert "--tool-text" not in driver_command("box", "/app", 60, "ANTHROPIC_API_KEY")


# The driver's side, against a stand-in of hermes's registry.


@dataclass(eq=False)
class Entry:
    """The fields of hermes's ``ToolEntry`` the patch reads or writes."""

    name: str
    schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], str]
    description: str = ""
    dynamic_schema_overrides: Callable[[], dict[str, Any]] | None = None
    toolset: str = "file"
    extra: dict[str, Any] = field(default_factory=dict)


class Registry:
    def __init__(self, *entries: Entry) -> None:
        self.entries = {e.name: e for e in entries}

    def get_entry(self, name: str) -> Entry | None:
        return self.entries.get(name)


def _read(args: dict[str, Any]) -> str:
    return json.dumps({"read": args.get("path"), "limit": args.get("limit", 500)})


def _write(args: dict[str, Any]) -> str:
    return json.dumps({"wrote": args.get("path"), "bytes": len(str(args.get("content", "")))})


def _patch(args: dict[str, Any]) -> str:
    return json.dumps({"patched": args.get("path"), "with": args.get("old_string")})


def _schema(name: str, description: str, **args: str) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {
                arg: {"type": "string", "description": text, "minLength": 1}
                for arg, text in args.items()
            },
            "required": sorted(args)[:1],
        },
    }


def _registry() -> Registry:
    def openai_patch() -> dict[str, Any]:
        return {
            "description": "Edit with a V4A patch or a replacement.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "the file"},
                    "patch": {"type": "string", "description": "a V4A patch"},
                },
            },
        }

    return Registry(
        Entry(
            "read_file",
            _schema("read_file", "Read a file.", path="the file", limit="how many lines"),
            _read,
            "Read a file.",
        ),
        Entry("write_file", _schema("write_file", "Write a file.", path="p", content="c"), _write),
        Entry(
            "patch",
            _schema("patch", "Edit a file.", path="the file", old_string="the old text"),
            _patch,
            dynamic_schema_overrides=openai_patch,
        ),
    )


def _without_text(schema: Any) -> Any:
    """``schema`` with every description taken out."""
    if isinstance(schema, dict):
        return {k: _without_text(v) for k, v in schema.items() if k != "description"}
    if isinstance(schema, list):
        return [_without_text(v) for v in schema]
    return schema


CALLS: dict[str, list[dict[str, Any]]] = {
    "read_file": [{"path": "documents/a.txt"}, {"path": "b.md", "limit": 10}, {}],
    "write_file": [{"path": "output/memo.md", "content": "hello"}, {"path": "x"}],
    "patch": [{"path": "output/memo.md", "old_string": "a", "new_string": "b"}],
}

TEXT: dict[str, dict[str, Any]] = {
    "read_file": {"description": "Read the whole file.", "parameters": {"path": "Where it is."}},
    "patch": {"description": "Change part of a file.", "parameters": {"patch": "The patch."}},
}


class TestTheDriverPatch:
    def test_given_tool_text_when_laid_over_the_registry_then_each_tool_does_what_it_did(
        self,
    ) -> None:
        registry = _registry()
        before = {
            name: [e.handler(args) for args in CALLS[name]] for name, e in registry.entries.items()
        }
        handlers = {name: e.handler for name, e in registry.entries.items()}
        shapes = {name: _without_text(e.schema) for name, e in registry.entries.items()}
        originals = {name: copy.deepcopy(e.schema) for name, e in registry.entries.items()}

        changed = driver.apply_tool_text(registry, TEXT)

        assert changed == ["patch", "read_file"]
        for name, entry in registry.entries.items():
            assert entry.handler is handlers[name]
            assert [entry.handler(args) for args in CALLS[name]] == before[name]
            assert _without_text(entry.schema) == shapes[name]
        assert registry.entries["write_file"].schema == originals["write_file"]

    def test_given_tool_text_when_laid_over_then_the_descriptions_are_the_variants(
        self,
    ) -> None:
        registry = _registry()
        driver.apply_tool_text(registry, TEXT)
        read = registry.entries["read_file"]
        assert read.schema["description"] == "Read the whole file."
        assert read.description == "Read the whole file."
        assert read.schema["parameters"]["properties"]["path"]["description"] == "Where it is."
        assert read.schema["parameters"]["properties"]["limit"]["description"] == "how many lines"

    def test_given_a_tool_whose_text_follows_the_provider_when_laid_then_its_overrides_carry_it(
        self,
    ) -> None:
        registry = _registry()
        driver.apply_tool_text(registry, TEXT)
        overrides = registry.entries["patch"].dynamic_schema_overrides
        assert overrides is not None
        given = overrides()
        assert given["description"] == "Change part of a file."
        assert given["parameters"]["properties"]["patch"]["description"] == "The patch."
        assert _without_text(given) == _without_text(
            _registry().entries["patch"].dynamic_schema_overrides()  # type: ignore[misc]
        )

    @pytest.mark.parametrize(
        ("text", "refusal"),
        [
            ({"read_files": {"description": "x"}}, "a tool hermes does not have: read_files"),
            ({"read_file": {"parameters": {"offset": "x"}}}, "does not take: offset"),
            ({"read_file": {"description": "x", "enum": ["a"]}}, "holds more than text"),
        ],
    )
    def test_given_text_hermes_has_no_place_for_when_laid_then_nothing_is_changed(
        self, text: dict[str, Any], refusal: str
    ) -> None:
        registry = _registry()
        before = {name: copy.deepcopy(e.schema) for name, e in registry.entries.items()}
        with pytest.raises(driver.ToolTextError, match=refusal):
            driver.apply_tool_text(registry, {"write_file": {"description": "y"}, **text})
        assert {name: e.schema for name, e in registry.entries.items()} == before


class TestTheRequest:
    @pytest.mark.parametrize(
        "tool",
        [
            {"type": "function", "function": _schema("read_file", "Read.", path="the file")},
            {
                "name": "read_file",
                "description": "Read.",
                "input_schema": _schema("x", "", path="the file")["parameters"],
            },
            {"type": "function", **_schema("read_file", "Read.", path="the file")},
        ],
        ids=["chat_completions", "anthropic", "responses"],
    )
    def test_given_a_tool_in_any_providers_shape_when_read_then_its_text_is_found(
        self, tool: dict[str, Any]
    ) -> None:
        assert driver.tool_definition(tool) == ("read_file", "Read.", {"path": "the file"})

    def test_given_a_tool_list_when_checked_then_text_that_did_not_reach_it_is_named(
        self,
    ) -> None:
        tools = [
            {"type": "function", "function": _schema("read_file", "Read.", path="Where it is.")},
        ]
        assert driver.check_tool_text(tools, TEXT) == ["read_file (description)"]
        good = {"read_file": {"description": "Read.", "parameters": {"path": "Where it is."}}}
        # patch is not in this run's toolsets: not checked.
        assert driver.check_tool_text(tools, {**good, "patch": TEXT["patch"]}) == []

    def test_given_model_calls_when_recorded_then_the_first_requests_tools_are_said_once(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        recorder = driver.CallRecorder()
        tools = [{"name": "read_file", "description": "Read.", "input_schema": {}}]
        for _ in range(2):
            recorder.request(({"model": "m", "tools": tools},), {})
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert lines == [
            {
                "type": "request_tools",
                "tools": {"read_file": {"description": "Read.", "parameters": {}}},
            }
        ]
