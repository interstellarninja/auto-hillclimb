"""The ``tool_text`` component on the real hermes, at zero spend: no model answers and no key
is real.

    uv run python examples/tool_text_hermes/probe_tool_text.py [--write-home]

Three readings, each against hermes itself:

    stock      the driver's ``--print-tool-text`` in a laid home: the text of every tool the
               home's toolsets turn on, as hermes builds its tool list for the home's model
               and provider. It must equal ``home/tool_text.yaml`` (``--write-home`` writes
               it there instead, for a new hermes)
    behaviour  in the hermes environment, each tool of the ``file`` and ``todo`` toolsets is
               called through hermes's own dispatch (``handle_function_call``, which checks
               the arguments against the schema), in a fresh folder, before and after an
               arm's text is laid over the registry: every result must be the same
    request    an arm that rewrites the ``read_file`` description and one argument's help is
               built through the real adapter and run once with a fake key: hermes builds the
               request, the driver reads its tools (``request_tools``) as it goes out, and
               the provider refuses it with a 401. The arm's text must be what the request
               held, every other tool's text hermes's own, and nothing may be left on the
               machine (the readings of `adapters/common/probe.py`)

Exit status 0 means all three held.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from auto_hillclimb.adapters.common.probe import FAKE_KEY, snapshot
from auto_hillclimb.adapters.targets.hermes import ROOT_PREFIX, HermesTarget, hermes_paths
from auto_hillclimb.adapters.targets.hermes.adapter import DRIVER_PATH
from auto_hillclimb.adapters.targets.hermes.surface import TOOL_TEXT_FILE
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import Arm, CaseInput, FileChange, Limits, Surface
from auto_hillclimb.services.metering import PriceTableMeter

HERE = Path(__file__).parent
HOME = HERE / "home"
MODEL = "claude-sonnet-5-5"
BASE = Arm(id="base", kind="base", fingerprint="f")
MARK = "Read the whole file before you write about it; a summary of part of it is not a reading."
ARG_MARK = "The file to read, relative to the case folder (for example documents/a.txt)."

#: Run by the hermes environment's interpreter, once without the arm's text and once with it,
#: each in a fresh process (hermes keeps per-process state, such as a search's root).
BEHAVIOUR = r"""
import importlib, json, os, sys
sys.path.insert(0, sys.argv[3])
driver = importlib.import_module("driver")
importlib.import_module("tools.schemas")
calls = importlib.import_module("tools.calls")
registry = importlib.import_module("tools.registry").registry
text = json.loads(sys.argv[1])
CALLS = [
    ("read_file", {"path": "documents/a.txt"}),
    ("read_file", {"path": "documents/a.txt", "offset": 2, "limit": 1}),
    ("read_file", {"path": "documents/missing.txt"}),
    ("read_file", {}),
    ("search_files", {"pattern": "covenant", "target": "content"}),
    ("search_files", {"pattern": "*.txt", "target": "files"}),
    ("write_file", {"path": "output/memo.md", "content": "# Memo\nThe ratio is 2.1.\n"}),
    ("write_file", {"path": "output/memo.md"}),
    ("patch", {"path": "output/memo.md", "old_string": "2.1", "new_string": "2.4"}),
    ("patch", {"path": "output/memo.md", "old_string": "absent", "new_string": "x"}),
    ("read_file", {"path": "output/memo.md"}),
]

name = sys.argv[4]
folder = os.path.join(sys.argv[2], name)
os.makedirs(os.path.join(folder, "documents"))
with open(os.path.join(folder, "documents", "a.txt"), "w") as f:
    f.write("line one\nthe covenant ratio\nline three\n")
os.chdir(folder)
os.environ["TERMINAL_CWD"] = folder
changed = driver.apply_tool_text(registry, text) if text else []
driver._clear_tool_definitions()
said = []
for tool, args in CALLS:
    out = calls.handle_function_call(tool, dict(args), task_id="probe")
    said.append(str(out).replace(folder, "<case>"))
print(json.dumps({"changed": changed, "said": said, "calls": CALLS}))
"""


class _Block(yaml.SafeDumper):
    """Text with line breaks as a literal block: the file a person edits reads as prose."""


_Block.add_representer(
    str,
    lambda dumper, value: dumper.represent_scalar(
        "tag:yaml.org,2002:str", value, style="|" if "\n" in value else None
    ),
)


def as_yaml(text: dict[str, dict[str, Any]]) -> str:
    body = {
        name: {
            **({"description": t["description"]} if t.get("description") else {}),
            **(
                {"parameters": {a: h for a, h in t["parameters"].items() if h}}
                if any(t["parameters"].values())
                else {}
            ),
        }
        for name, t in sorted(text.items())
    }
    return yaml.dump(body, Dumper=_Block, sort_keys=False, allow_unicode=True, width=100)


def target() -> HermesTarget:
    python, export = hermes_paths()
    surface = Surface(kind="hermes_home", root=str(HOME), include=(TOOL_TEXT_FILE,))
    return HermesTarget(
        surface,
        PriceTableMeter(),
        model=MODEL,
        python=python,
        source=export,
        environ={"ANTHROPIC_API_KEY": FAKE_KEY},
    )


async def stock(tmp: Path, write_home: bool) -> dict[str, dict[str, Any]] | None:
    """hermes's own text for the home's toolsets, read in a laid home without the variant's
    tool text."""
    hermes = target()
    home = tmp / "home"
    home.mkdir()
    for name in ("SOUL.md", "config.yaml"):
        (home / name).write_text((HOME / name).read_text("utf-8"), "utf-8")
    variant = await hermes.build(home, BASE, tmp / "variant")
    files = hermes._load(Path(variant.root))
    root = tmp / "root"
    root.mkdir()
    hermes._lay_out(root, variant, files, "probe")
    python, _ = hermes_paths()
    done = subprocess.run(
        [str(python), str(DRIVER_PATH), "--print-tool-text"],
        cwd=root,
        env=hermes._child_env(root, ""),
        capture_output=True,
        text=True,
        timeout=180,
    )
    if done.returncode != 0:
        print(f"stock: the driver failed:\n{done.stderr[-2000:]}")
        return None
    text: dict[str, dict[str, Any]] = json.loads(done.stdout.strip().splitlines()[-1])
    print(f"stock: {len(text)} tools: {', '.join(sorted(text))}")
    written = as_yaml(text)
    if write_home:
        (HOME / TOOL_TEXT_FILE).write_text(written, "utf-8")
        print(f"stock: wrote home/{TOOL_TEXT_FILE}")
    on_file = yaml.safe_load((HOME / TOOL_TEXT_FILE).read_text("utf-8"))
    same = on_file == yaml.safe_load(written)
    print(f"stock: home/{TOOL_TEXT_FILE} is hermes's own text: {same}")
    return text if same else None


def arm_text() -> str:
    text = yaml.safe_load((HOME / TOOL_TEXT_FILE).read_text("utf-8"))
    text["read_file"]["description"] = MARK + "\n" + text["read_file"]["description"]
    text["read_file"]["parameters"]["path"] = ARG_MARK
    return as_yaml(text)


def behaviour(tmp: Path) -> bool:
    python, _ = hermes_paths()
    text = yaml.safe_load(arm_text())
    folder = tmp / "behaviour"
    folder.mkdir()
    home = folder / "home"
    (home / ".hermes").mkdir(parents=True)
    env = {
        "HOME": str(home),
        "HERMES_HOME": str(home / ".hermes"),
        "TMPDIR": str(folder),
        "PATH": "/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "en_US.UTF-8",
    }
    seen: dict[str, Any] = {}
    for phase, laid in (("before", {}), ("after", text)):
        done = subprocess.run(
            [
                str(python),
                "-c",
                BEHAVIOUR,
                json.dumps(laid),
                str(folder),
                str(DRIVER_PATH.parent),
                phase,
            ],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if done.returncode != 0:
            print(f"behaviour: the {phase} script failed:\n{done.stderr[-2000:]}")
            return False
        said = json.loads(done.stdout.strip().splitlines()[-1])
        seen.update({phase: said["said"], "calls": said["calls"]})
        seen["changed"] = said["changed"] or seen.get("changed", [])
    same = seen["before"] == seen["after"]
    for (tool, args), before, after in zip(
        seen["calls"], seen["before"], seen["after"], strict=True
    ):
        mark = "same" if before == after else "DIFFERENT"
        print(f"behaviour: {tool}({json.dumps(args)[:60]}) {mark}: {before[:90]}")
        if before != after:
            print(f"  before: {before}\n  after:  {after}")
    print(f"behaviour: text laid over {seen['changed']}; every result the same: {same}")
    return same


async def request(tmp: Path, stock_text: dict[str, dict[str, Any]]) -> bool:
    hermes = target()
    readings = {
        "a hermes home in the person's home": lambda: (
            {str(Path.home() / ".hermes")} if (Path.home() / ".hermes").exists() else set()
        )
    }
    before = snapshot("hermes", "hermes|driver.py", ROOT_PREFIX, readings)
    run = tmp / "run"
    await hermes.build(HOME, BASE, run / "variants" / "base")
    variant = await hermes.build(
        HOME,
        Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path=TOOL_TEXT_FILE, content=arm_text()),),
            fingerprint="f",
        ),
        run / "variants" / "e1-a1",
    )
    workdir = run / "work" / "t0"
    (workdir / "documents").mkdir(parents=True)
    (workdir / "documents" / "note.txt").write_text("hello\n", "utf-8")
    case = CaseInput(case_id="probe", prompt="Read documents/note.txt.", workdir=str(workdir))
    refused = False
    try:
        await hermes.run_case(variant, case, Limits(timeout_s=120.0))
        print("request: answered (it should have been refused)")
    except TargetError as exc:
        refused = "401" in str(exc)
        print(f"request: {exc}")
    records = [
        json.loads(line) for line in (workdir / "trace.jsonl").read_text("utf-8").splitlines()
    ]
    sent = next((r["tools"] for r in records if r["kind"] == "request_tools"), None)
    laid = next((r for r in records if r["kind"] == "tool_text"), None)
    leaked = [
        str(p.relative_to(run))
        for p in run.rglob("*")
        if p.is_file() and FAKE_KEY.encode() in p.read_bytes()
    ]
    after = snapshot("hermes", "hermes|driver.py", ROOT_PREFIX, readings)
    if sent is None:
        print("request: no request_tools record: hermes built no request")
        return False
    read = sent.get("read_file", {})
    arm_ok = read.get("description", "").startswith(MARK) and (
        read.get("parameters", {}).get("path") == ARG_MARK
    )
    others = {name: t for name, t in sent.items() if name != "read_file"}
    stock_ok = all(
        stock_text.get(name, {}).get("description") == t["description"]
        for name, t in others.items()
    )
    clean = not leaked
    for name, was in before.items():
        new = sorted(after[name] - was)
        clean = clean and not new
        print(f"request: {name}: new {new}")
    print(f"request: the tools in the request: {', '.join(sorted(sent))}")
    print(f"request: the driver laid the text over: {laid and laid.get('laid')}")
    print(f"request: read_file's description begins: {read.get('description', '')[:100]!r}")
    print(f"request: read_file.path: {read.get('parameters', {}).get('path')!r}")
    print(f"request: the arm's text was sent: {arm_ok}; every other tool's own: {stock_ok}")
    print(f"request: refused by the provider: {refused}; files holding the key: {leaked or 'none'}")
    return arm_ok and stock_ok and refused and clean


async def main(write_home: bool) -> int:
    with tempfile.TemporaryDirectory(prefix="ahc-tool-text-probe-") as folder:
        tmp = Path(folder).resolve()
        (tmp / "s").mkdir()
        stock_text = await stock(tmp / "s", write_home)
        ok = stock_text is not None
        ok = behaviour(tmp) and ok
        ok = ok and stock_text is not None and await request(tmp, stock_text)
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    os.environ.pop("ANTHROPIC_API_KEY", None)
    sys.exit(asyncio.run(main("--write-home" in sys.argv[1:])))
