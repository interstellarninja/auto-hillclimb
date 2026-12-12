"""The upstream finish-the-work climb on hermes (`examples/finish_the_work/hermes-upstream.yaml`),
at no spend: it is the shared climb of `hermes.yaml` with one hermes source file on the surface
instead of `SOUL.md`; its brief fills; and, where hermes is fetched at the pinned upstream commit
(`target fetch hermes --ref e7111ebe0b`), the real target builds its base from that export, an
arm that edits the "Finishing the job" block passes the arm check, hermes's own tests and the
build, and an arm that touches anything else is refused. No key is set, so no model is called."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.brief import check_brief
from auto_hillclimb.adapters.common.options import CACHE_DIR
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose, load_climb
from auto_hillclimb.core.components import open_components, target_components
from auto_hillclimb.core.records import Arm, FileChange, Manifest, arm_fingerprint
from auto_hillclimb.engine.checks import check_arm

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "examples" / "finish_the_work"
DECLARATION = FOLDER / "hermes-upstream.yaml"
SOURCE_FILE = "hermes-src/agent/prompt_builder.py"
REF = "e7111ebe0b"
FETCHED = CACHE_DIR / "targets" / "hermes" / REF
COMMIT = "e7111ebe0b854aca1853349912d4f6d09bc9745f"
#: The last sentence of the block an arm may change, as upstream has it at REF.
BLOCK_END = '"produce. Reporting a blocker honestly is always better than inventing a result."\n)'
ADDED = (
    '"produce. Reporting a blocker honestly is always better than inventing a result.\\n"\n'
    '    "Never end your turn on an announced next step: make the call now. If you stop with '
    'work undone, "\n'
    '    "say plainly what is unfinished and why."\n)'
)


def _fetched() -> Path:
    record = FETCHED / "fetched.json"
    if not record.is_file() or json.loads(record.read_text("utf-8"))["commit"] != COMMIT:
        pytest.skip(f"hermes {REF} is not fetched: auto-hillclimb target fetch hermes --ref {REF}")
    return FETCHED


@pytest.fixture
def pinned(monkeypatch: pytest.MonkeyPatch) -> Path:
    """The three hermes variables pointed at the pinned export, as `target fetch` prints them."""
    dest = _fetched()
    monkeypatch.setenv("AUTO_HILLCLIMB_HERMES_PYTHON", str(dest / "hermes-env" / "bin" / "python"))
    monkeypatch.setenv("AUTO_HILLCLIMB_HERMES_EXPORT", str(dest / "hermes-src"))
    test_python = dest / "hermes-test-env" / "bin" / "python"
    monkeypatch.setenv("AUTO_HILLCLIMB_HERMES_TEST_PYTHON", str(test_python))
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return dest


def _arm(files: dict[str, str]) -> Arm:
    changes = tuple(FileChange(path=p, content=c) for p, c in sorted(files.items()))
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=changes,
        manifest=Manifest(changes="one sentence added", provenance="hand-made, for the test"),
        fingerprint=arm_fingerprint("base", changes),
    )


class TestDeclaration:
    def test_given_the_upstream_declaration_then_it_is_the_hermes_climb_on_hermes_source(
        self,
    ) -> None:
        upstream, local = load_climb(DECLARATION), load_climb(FOLDER / "hermes.yaml")
        same = (
            *("target", "mode", "route", "topology", "benchmark", "proposer", "reward_id"),
            *("verifier", "arms_per_epoch", "noise_reading", "control", "split_by"),
            *("thresholds", "budget", "benchmark_options"),
        )
        for field in same:
            assert getattr(upstream, field) == getattr(local, field), field
        assert upstream.surface.include == (SOURCE_FILE,)
        assert upstream.surface.max_files_changed == 1
        for key in ("model", "max_agent_cost_usd", "sandbox"):
            assert upstream.target_options[key] == local.target_options[key], key
        assert upstream.target_options["source_tests"]
        options = dict(upstream.proposer_options)
        assert Path(str(options.pop("prompt_path"))).name == "upstream-brief.md"
        assert options == dict(local.proposer_options)
        # The home is hermes's stock persona: the base arm is the agent a hermes user gets.
        soul = (FOLDER / upstream.surface.root / "SOUL.md").read_text("utf-8")
        assert soul.startswith("You are Hermes Agent, built by Nous Research.")

    def test_given_the_brief_then_every_blank_fills_and_it_names_the_manifest(self) -> None:
        check_brief(FOLDER / "upstream-brief.md")


class TestOnThePinnedExport:
    def test_given_zero_cells_when_run_then_the_base_is_built_from_the_pinned_export(
        self, pinned: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["run", str(DECLARATION), "--max-cells", "0", "--runs-dir", str(tmp_path)])
        assert code == 0, capsys.readouterr().err
        base = tmp_path / "finish-the-work-hermes-upstream" / "variants" / "base"
        built = (base / SOURCE_FILE).read_bytes()
        assert built == (pinned / SOURCE_FILE).read_bytes()
        assert (base / "hermes-ref" / "tests" / "fixtures" / "prompt_surface").is_dir()
        assert not (tmp_path / "finish-the-work-hermes-upstream" / "cases.jsonl").exists()

    def test_given_arms_when_checked_and_built_then_only_the_guidance_edit_is_accepted(
        self, pinned: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["run", str(DECLARATION), "--max-cells", "0", "--runs-dir", str(tmp_path)]) == 0
        capsys.readouterr()
        run = tmp_path / "finish-the-work-hermes-upstream"
        base = run / "variants" / "base"
        climb = load_climb(DECLARATION)
        target = compose(climb).target
        declared = target_components(target)
        components = open_components(climb.surface, declared)
        text = (base / SOURCE_FILE).read_text("utf-8")
        assert text.count(BLOCK_END) == 1
        edited = text.replace(BLOCK_END, ADDED)

        def check(arm: Arm) -> str | None:
            def parent(path: str) -> str | None:
                file = base / path
                return file.read_text("utf-8") if file.is_file() else None

            return check_arm(climb.surface, arm, components, parent, declared=declared)

        assert check(_arm({SOURCE_FILE: edited})) is None
        soul = (base / "SOUL.md").read_text("utf-8") + "Finish the work.\n"
        assert "outside the surface: SOUL.md" in str(check(_arm({"SOUL.md": soul})))
        other = "hermes-src/agent/system_prompt.py"
        assert "outside the surface" in str(check(_arm({SOURCE_FILE: edited, other: "x\n"})))

        variant = asyncio.run(
            target.build(base, _arm({SOURCE_FILE: edited}), run / "variants" / "e1-a1")
        )
        clone = Path(variant.handle["source"])
        assert "passed" in variant.handle["checks"], variant.handle["checks"]
        assert (clone / "agent" / "prompt_builder.py").read_text("utf-8") == edited
        # The export the base and the other climbs read is never written to.
        assert (pinned / SOURCE_FILE).read_text("utf-8") == text
        assert os.path.realpath(clone) != os.path.realpath(pinned / "hermes-src")
