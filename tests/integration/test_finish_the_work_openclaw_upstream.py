"""The upstream finish-the-work climb on openclaw
(`examples/finish_the_work/openclaw-upstream.yaml`), at no spend: it is the shared climb of
`openclaw.yaml` with openclaw's own workspace template as the base home; its brief fills; the
home's `AGENTS.md` and `SOUL.md` are byte for byte what openclaw 2026.12.1 seeds into a new
workspace. Where that openclaw is installed, its own code says so, the real target builds the
base from the home at zero cells, an arm that edits the template's automation text passes the
arm check and the build, and an arm on `SOUL.md` or a second file is refused. No key is set, so
no model is called."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.brief import check_brief
from auto_hillclimb.adapters.targets.openclaw.factory import openclaw_paths
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.components import open_components, target_components
from auto_hillclimb.core.records import Arm, FileChange, Manifest, arm_fingerprint
from auto_hillclimb.engine.checks import check_arm

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "examples" / "finish_the_work"
DECLARATION = FOLDER / "openclaw-upstream.yaml"
VERSION = "2026.12.1"
#: sha256 of the two files as openclaw 2026.12.1 seeds them (its templates, front matter removed).
SEEDED = {
    "AGENTS.md": "58ad1695f7b327adeb3a0f4e7b1ee3d5d3eb1aa6e3b89e5006ca94876f30da43",
    "SOUL.md": "f1ca0312afae15dee389671c566cb25c11290ccc344f4a97d306f7d9af85a438",
}
#: The two sections the brief lets an arm change, and a line of each as upstream has it.
SECTIONS = ("## Session Ownership and Follow-through", "## Automations - Be Proactive")
QUIET = (
    "**Stay quiet (`NO_REPLY`) when:** it is 23:00-08:00 unless urgent; the human is clearly "
    "busy; nothing is new; the last check was less than 30 minutes ago.\n"
)
ADDED = QUIET + "\n**Never stay quiet about a check you could not do:** say what failed.\n"

_OPEN = re.compile(r"---[^\S\n]*\n")
_CLOSE = re.compile(r"(?:^|\n)---[^\S\n]*(?:\n|(?![\s\S]))")


def seeded(template: str) -> str:
    """A template as openclaw writes it into a new workspace (`loadWorkspaceTemplate`): the
    front matter block taken off, then the leading whitespace."""
    text = template.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")
    opening = _OPEN.match(text)
    closing = _CLOSE.search(text[opening.end() :]) if opening else None
    if opening is None or closing is None:
        return template
    return re.sub(r"^\s+", "", text[opening.end() + closing.end() :])


def _home() -> Path:
    return FOLDER / load_climb(DECLARATION).surface.root


def _installed() -> tuple[Path, Path]:
    node, entry = openclaw_paths()
    package = entry.parent / "package.json"
    if not node.is_file() or not package.is_file():
        pytest.skip("openclaw is not installed here (auto-hillclimb target fetch openclaw)")
    if json.loads(package.read_text("utf-8")).get("version") != VERSION:
        pytest.skip(f"the installed openclaw is not {VERSION}")
    return node, entry.parent


def _arm(files: dict[str, str]) -> Arm:
    changes = tuple(FileChange(path=p, content=c) for p, c in sorted(files.items()))
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=changes,
        manifest=Manifest(changes="one paragraph added", provenance="hand-made, for the test"),
        fingerprint=arm_fingerprint("base", changes),
    )


class TestDeclaration:
    def test_given_the_upstream_declaration_then_it_is_the_openclaw_climb_on_the_template(
        self,
    ) -> None:
        upstream, local = load_climb(DECLARATION), load_climb(FOLDER / "openclaw.yaml")
        same = (
            *("target", "mode", "route", "topology", "benchmark", "proposer", "reward_id"),
            *("verifier", "arms_per_epoch", "noise_reading", "control", "split_by"),
            *("thresholds", "budget", "target_options"),
        )
        for field in same:
            assert getattr(upstream, field) == getattr(local, field), field
        # The case set is named by the same keys as openclaw.yaml, so both move together.
        assert upstream.benchmark_options == local.benchmark_options
        assert (upstream.surface.kind, upstream.surface.include) == (
            "openclaw_home",
            ("AGENTS.md",),
        )
        assert upstream.surface.max_files_changed == 1
        options = dict(upstream.proposer_options)
        assert Path(str(options.pop("prompt_path"))).name == "openclaw-upstream-brief.md"
        assert options == dict(local.proposer_options)
        local_home = FOLDER / local.surface.root
        assert (_home() / "openclaw.json").read_bytes() == (
            local_home / "openclaw.json"
        ).read_bytes()

    def test_given_the_home_then_its_files_are_the_ones_openclaw_seeds(self) -> None:
        home = _home()
        assert sorted(p.name for p in home.iterdir()) == ["AGENTS.md", "SOUL.md", "openclaw.json"]
        for name, digest in SEEDED.items():
            assert hashlib.sha256((home / name).read_bytes()).hexdigest() == digest, name
        agents = (home / "AGENTS.md").read_text("utf-8")
        assert all(agents.count(f"\n{section}\n") == 1 for section in SECTIONS)
        assert agents.count(QUIET) == 1

    def test_given_the_brief_then_every_blank_fills_and_it_names_the_manifest(self) -> None:
        check_brief(FOLDER / "openclaw-upstream-brief.md")


class TestOnTheInstalledProgram:
    def test_given_openclaws_templates_then_the_home_is_what_they_seed(self) -> None:
        node, package = _installed()
        templates = package / "docs" / "reference" / "templates"
        home = _home()
        for name in SEEDED:
            assert seeded((templates / name).read_text("utf-8")) == (home / name).read_text("utf-8")
        # openclaw's own reading: an untouched seeded file does not differ from its template.
        module = next(
            path
            for path in sorted((package / "dist").glob("workspace-*.mjs"))
            if "function fileDiffersFromTemplate" in path.read_text("utf-8")
        )
        alias = re.search(r"fileDiffersFromTemplate as (\w+)", module.read_text("utf-8"))
        assert alias is not None
        script = (
            f"const m = await import({json.dumps(module.as_uri())});"
            "const out = {};"
            f"for (const f of {json.dumps(sorted(SEEDED))})"
            f" out[f] = await m.{alias.group(1)}(process.argv[1], f);"
            "console.log(JSON.stringify(out));"
        )
        done = subprocess.run(
            [str(node), "--input-type=module", "-e", script, str(home)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            env={"PATH": "/usr/bin:/bin", "HOME": str(home), "DO_NOT_TRACK": "1"},
        )
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout.strip().splitlines()[-1]) == dict.fromkeys(SEEDED, False)

    def test_given_zero_cells_when_run_then_the_base_is_the_seeded_workspace(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _installed()
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        code = main(["run", str(DECLARATION), "--max-cells", "0", "--runs-dir", str(tmp_path)])
        assert code == 0, capsys.readouterr().err
        run = tmp_path / "finish-the-work-openclaw-upstream"
        for name in (*SEEDED, "openclaw.json"):
            assert (run / "variants" / "base" / name).read_bytes() == (_home() / name).read_bytes()
        assert not (run / "cases.jsonl").exists()

    def test_given_arms_when_checked_and_built_then_only_the_template_edit_is_accepted(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _installed()
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        climb = load_climb(DECLARATION)
        target = compose(climb).target
        declared = target_components(target)
        components = open_components(climb.surface, declared)
        base = _home()
        edited = (base / "AGENTS.md").read_text("utf-8").replace(QUIET, ADDED)

        def check(arm: Arm) -> str | None:
            def parent(path: str) -> str | None:
                file = base / path
                return file.read_text("utf-8") if file.is_file() else None

            return check_arm(climb.surface, arm, components, parent, declared=declared)

        assert check(_arm({"AGENTS.md": edited})) is None
        soul = (base / "SOUL.md").read_text("utf-8") + "Finish the work.\n"
        assert "outside the surface: SOUL.md" in str(check(_arm({"SOUL.md": soul})))
        assert "outside the surface" in str(
            check(_arm({"AGENTS.md": edited, "openclaw.json": "{}\n"}))
        )
        variant = asyncio.run(target.build(base, _arm({"AGENTS.md": edited}), tmp_path / "e1-a1"))
        assert (Path(variant.root) / "AGENTS.md").read_text("utf-8") == edited
        assert (Path(variant.root) / "SOUL.md").read_bytes() == (base / "SOUL.md").read_bytes()
