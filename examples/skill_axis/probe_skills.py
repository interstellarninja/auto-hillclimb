"""Which skills hermes and pi load for a variant, read from each harness's own loader. Zero spend:
no model is called and no key is real.

    uv run python examples/skill_axis/probe_skills.py [hermes|pi|both]

For each harness it builds the variant in ``home-<harness>/`` (its files and one skill,
``covenant-check``) through the real adapter, lays the run's root the way a cell does, and
plants a decoy skill everywhere else the harness could look: the case folder's own skills
folders, the throwaway home's ``~/.agents/skills``, and (pi) the agent folder's ``skills/``.
Then it asks the harness which skills it would offer the model:

    hermes   the hermes environment's interpreter, with the run's ``HERMES_HOME``, builds the
             skills index of the system prompt (``build_skills_system_prompt``), as the
             driver's agent would, with the toolsets the laid ``config.yaml`` turns on
    pi       pi itself, started with the adapter's own command line in ``--mode rpc``
             instead of ``json`` and with no task, answers ``get_commands``: every skill it
             loaded is a ``skill:<name>`` command. No prompt is sent

Exit status 0 means each harness offers the variant's skill and nothing else: no decoy, and
no skill bundled with the harness (hermes's own ``skills/`` folder of its source).
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

from auto_hillclimb.adapters.common.probe import FAKE_KEYS
from auto_hillclimb.adapters.targets.hermes import HermesTarget, hermes_paths
from auto_hillclimb.adapters.targets.pi import PiTarget, pi_command, pi_paths
from auto_hillclimb.core.types import Arm, Surface, Variant
from auto_hillclimb.services.metering import PriceTableMeter

HERE = Path(__file__).parent
MODEL = "claude-sonnet-5-5"
WANTED = "covenant-check"
DECOY = "---\nname: decoy\ndescription: A skill the variant does not hold.\n---\nNever load me.\n"
BASE = Arm(id="base", kind="base", fingerprint="f")

HERMES_INDEX = """
import json, sys
from agent.prompt_builder import build_skills_system_prompt
from agent.skill_utils import get_skill_search_roots
toolsets = set(json.loads(sys.argv[1]))
tools = {"skills_list", "skill_view", "skill_manage"} if "skills" in toolsets else set()
index = build_skills_system_prompt(available_tools=tools, available_toolsets=toolsets)
roots = [str(d) for _, d in get_skill_search_roots()]
print(json.dumps({"index": index, "roots": roots, "toolsets": sorted(toolsets)}))
"""


def plant(*folders: Path) -> None:
    for folder in folders:
        (folder / "decoy").mkdir(parents=True, exist_ok=True)
        (folder / "decoy" / "SKILL.md").write_text(DECOY, "utf-8")


def bundled_hermes_skills(export: Path) -> set[str]:
    names: set[str] = set()
    for path in (export / "skills").rglob("SKILL.md"):
        for line in path.read_text("utf-8", errors="replace").splitlines()[1:]:
            if line.startswith("name:"):
                names.add(line.split(":", 1)[1].strip().strip("'\""))
                break
            if line.strip() == "---":
                break
    return names


async def probe_hermes(tmp: Path) -> bool:
    python, export = hermes_paths()
    home = HERE / "home-hermes"
    surface = Surface(kind="hermes_home", root=str(home), include=("SOUL.md", "config.yaml"))
    target = HermesTarget(
        surface, PriceTableMeter(), model=MODEL, python=python, source=export, sandbox="none"
    )
    variant = await target.build(home, BASE, tmp / "variant")
    files = target._load(Path(variant.root))
    root, case = tmp / "root", tmp / "case"
    root.mkdir()
    case.mkdir()
    target._lay_out(root, variant, files, "probe")
    plant(
        case / ".hermes" / "skills",
        case / ".agents" / "skills",
        root / "home" / ".agents" / "skills",
    )
    env = target._child_env(root, FAKE_KEYS["anthropic"])
    env = {**env, "PYTHONPATH": str(export)}
    laid = yaml.safe_load((root / "home" / ".hermes" / "config.yaml").read_text("utf-8"))
    toolsets = json.dumps(laid["platform_toolsets"]["cli"])
    done = subprocess.run(
        [str(python), "-c", HERMES_INDEX, toolsets],
        cwd=case,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if done.returncode != 0:
        print(f"hermes: the loader failed:\n{done.stderr[-2000:]}")
        return False
    seen = json.loads(done.stdout.strip().splitlines()[-1])
    index = seen["index"]
    bundled = sorted(name for name in bundled_hermes_skills(export) if f"{name}:" in index)
    print(f"hermes: toolsets {seen['toolsets']}; skill roots {seen['roots']}")
    print(
        f"hermes: offers {WANTED}: {WANTED in index}; decoy: {'decoy' in index}; "
        f"bundled skills offered: {bundled or 'none'}"
    )
    return WANTED in index and "decoy" not in index and not bundled


def _variant(path: Path) -> Variant:
    return Variant(arm_id="base", root=str(path))


async def probe_pi(tmp: Path) -> bool:
    node, export = pi_paths()
    home = HERE / "home-pi"
    surface = Surface(
        kind="pi_agent_folder",
        root=str(home),
        include=("APPEND_SYSTEM.md", "SYSTEM.md", "settings.json"),
    )
    target = PiTarget(
        surface,
        PriceTableMeter(),
        model=MODEL,
        command=pi_command(node, export),
        readable=(export,),
        sandbox="none",
    )
    variant = await target.build(home, BASE, tmp / "variant")
    files = target._load(Path(variant.root))
    root, case = tmp / "root", tmp / "case"
    root.mkdir()
    case.mkdir()
    target._lay_out(root, variant, files)
    agent = root / "home" / ".pi" / "agent"
    plant(
        agent / "skills",
        root / "home" / ".agents" / "skills",
        case / ".agents" / "skills",
        case / ".pi" / "skills",
    )
    argv = target._argv(root, case, files, "probe", False)
    argv = argv[: argv.index("--")]
    argv[argv.index("json")] = "rpc"
    env = {**target._child_env(root, FAKE_KEYS["anthropic"]), "PI_OFFLINE": "1"}
    child = subprocess.Popen(
        argv,
        cwd=case,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert child.stdin is not None and child.stdout is not None
    child.stdin.write(json.dumps({"id": "1", "type": "get_commands"}) + "\n")
    child.stdin.flush()
    names: list[str] | None = None
    try:
        for line in child.stdout:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("type") == "response" and record.get("command") == "get_commands":
                commands = record.get("data", {}).get("commands", [])
                names = sorted(c["name"] for c in commands if c.get("source") == "skill")
                break
    finally:
        child.kill()
        child.wait(timeout=10)
    if names is None:
        said = child.stderr.read() if child.stderr else ""
        print("pi: no answer to get_commands:\n" + said[-2000:])
        return False
    print(f"pi: flags {[a for a in argv if a.startswith('--no-') or a == '--skill']}")
    print(f"pi: skills offered: {names}")
    return names == [f"skill:{WANTED}"]


async def main(which: str) -> int:
    ok = True
    with tempfile.TemporaryDirectory(prefix="ahc-skill-probe-") as folder:
        tmp = Path(folder).resolve()
        if which in ("hermes", "both"):
            (tmp / "h").mkdir()
            ok &= await probe_hermes(tmp / "h")
        if which in ("pi", "both"):
            (tmp / "p").mkdir()
            ok &= await probe_pi(tmp / "p")
    print("ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    os.environ.pop("ANTHROPIC_API_KEY", None)
    sys.exit(asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "both")))
