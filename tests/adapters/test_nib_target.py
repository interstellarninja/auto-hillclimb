"""The nib target: its surface, where it may run (macOS sandbox or a container, never
unconfined), the $0 pricing of a local model in the engine's own meter, and a whole climb on
the fake benchmark with a stand-in ``nib`` that echoes its task. No model, no network."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import stat
import sys
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.common import process_target
from auto_hillclimb.adapters.common.trace import TraceWriter, read_trace, trajectory_facts
from auto_hillclimb.adapters.targets.nib import adapter as nib_adapter
from auto_hillclimb.adapters.targets.nib import factory as nib_factory
from auto_hillclimb.adapters.targets.nib.adapter import NibTarget, in_container
from auto_hillclimb.adapters.targets.nib.surface import load_home
from auto_hillclimb.adapters.targets.nib.usage import StreamReader
from auto_hillclimb.api.cli import main
from auto_hillclimb.core.errors import ClimbRefused, TargetError
from auto_hillclimb.core.types import CaseInput, Climb, Limits, UsageRow, Variant
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "temperature: 0.2\n"
STAND_IN = """#!{python}
import json, sys
task = sys.stdin.read().strip()
print(json.dumps({{"type": "content_delta", "text": task}}))
print(json.dumps({{"type": "response", "text": task}}))
print(json.dumps({{"type": "usage", "prompt_tokens": 10, "completion_tokens": 5,
                  "total_tokens": 15, "turns": 1}}))
"""


def make(root: Path, config: str = CONFIG) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "instructions.md").write_text("Answer briefly.\n", "utf-8")
    (root / "config.yaml").write_text(config, "utf-8")
    return root


def climb(tmp_path: Path, **options: object) -> Climb:
    return Climb.model_validate(
        {
            "id": "nib-c",
            "target": "nib",
            "benchmark": "fake",
            "proposer": "fake",
            "reward_id": "criterion_pass_rate",
            "arms_per_epoch": 1,
            "surface": {
                "kind": "home",
                "root": str(make(tmp_path / "h")),
                "include": ["instructions.md", "config.yaml"],
            },
            "budget": {
                "cap_usd": 1.0,
                "max_epochs": 1,
                "case_timeout_s": 60,
                "trials": 1,
                "cell_estimate_usd": 0.01,
            },
            "target_options": {"model": "any-local-gguf", "base_url": "http://127.0.0.1:1/v1"}
            | options,
        }
    )


@pytest.fixture
def unconfined_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Linux host: no macOS sandbox, and not inside a container."""
    monkeypatch.setattr(process_target, "use_sandbox", lambda mode: False)
    monkeypatch.setattr(nib_adapter, "in_container", lambda *a, **k: False)


@pytest.fixture
def in_a_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process_target, "use_sandbox", lambda mode: False)
    monkeypatch.setattr(nib_adapter, "in_container", lambda *a, **k: True)


class TestSurface:
    def test_given_a_valid_folder_when_loaded_then_it_is_read(self, tmp_path: Path) -> None:
        home = load_home(make(tmp_path / "v"))
        assert home.instructions == "Answer briefly."

    def test_given_a_key_a_variant_may_not_set_when_loaded_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(TargetError, match="may not set: mcp"):
            load_home(make(tmp_path / "v", CONFIG + "mcp: {}\n"))

    def test_given_the_declarations_keys_in_the_file_when_loaded_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(TargetError, match=r"model.*declaration owns it"):
            load_home(make(tmp_path / "v", CONFIG + "model: x\n"))
        with pytest.raises(TargetError, match=r"base_url.*declaration owns it"):
            load_home(make(tmp_path / "w", CONFIG + "base_url: http://h/v1\n"))

    def test_given_a_stray_file_when_loaded_then_it_is_refused(self, tmp_path: Path) -> None:
        root = make(tmp_path / "v")
        (root / "extra.sh").write_text("x", "utf-8")
        with pytest.raises(TargetError, match=r"extra\.sh"):
            load_home(root)


class TestWhereItRuns:
    def test_given_a_host_that_is_neither_sandboxed_nor_a_container_when_declared_then_refused(
        self, tmp_path: Path, unconfined_host: None
    ) -> None:
        with pytest.raises(ClimbRefused, match="neither"):
            nib_factory.create(climb(tmp_path), PriceTableMeter())

    def test_given_a_container_when_declared_then_the_target_is_built(
        self, tmp_path: Path, in_a_container: None
    ) -> None:
        target = nib_factory.create(climb(tmp_path), PriceTableMeter())
        assert isinstance(target, NibTarget)
        assert target.confinement() is not None

    async def test_given_an_unconfined_host_when_a_run_starts_then_it_fails_before_the_child(
        self, tmp_path: Path, unconfined_host: None
    ) -> None:
        target = NibTarget(
            climb(tmp_path).surface,
            PriceTableMeter(),
            model="m",
            base_url="http://127.0.0.1:1/v1",
            command=sys.executable,
        )
        assert target.confinement() is None
        with pytest.raises(TargetError, match="neither"):
            await target.preflight(Variant(arm_id="base", root=str(make(tmp_path / "v"))))

    def test_given_the_macos_sandbox_when_the_server_is_not_loopback_then_it_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(process_target, "use_sandbox", lambda mode: True)
        with pytest.raises(ClimbRefused, match="not loopback"):
            nib_factory.create(
                climb(tmp_path, base_url="http://192.0.2.7:8080/v1"), PriceTableMeter()
            )
        nib_factory.create(climb(tmp_path / "ok"), PriceTableMeter())

    def test_given_a_root_with_container_markers_when_asked_then_it_is_a_container(
        self, tmp_path: Path
    ) -> None:
        assert not in_container(tmp_path)
        (tmp_path / "proc" / "1").mkdir(parents=True)
        (tmp_path / "proc" / "1" / "cgroup").write_text("0::/docker/abc\n", "utf-8")
        assert in_container(tmp_path)
        other = tmp_path / "other"
        other.mkdir()
        (other / ".dockerenv").touch()
        assert in_container(other)
        podman = tmp_path / "podman"
        (podman / "run").mkdir(parents=True)
        (podman / "run" / ".containerenv").touch()
        assert in_container(podman)

    def test_given_only_a_container_variable_when_declared_then_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("container", "1")
        monkeypatch.setattr(process_target, "use_sandbox", lambda mode: False)
        monkeypatch.setattr(nib_adapter, "in_container", lambda: in_container(tmp_path))
        with pytest.raises(ClimbRefused, match="neither"):
            nib_factory.create(climb(tmp_path), PriceTableMeter())


class TestTask:
    @pytest.mark.parametrize("field", ["instructions.md", "prompt", "context"])
    async def test_given_multiline_text_when_run_then_refused_before_launch(
        self, tmp_path: Path, in_a_container: None, field: str
    ) -> None:
        target = nib_factory.create(climb(tmp_path), PriceTableMeter())
        root = make(tmp_path / "v")
        text = "first\n    second"
        if field == "instructions.md":
            (root / field).write_text(text, "utf-8")
        workdir = tmp_path / "work"
        case = CaseInput(
            case_id="c",
            prompt=text if field == "prompt" else "Read this",
            context=text if field == "context" else None,
            workdir=str(workdir),
        )
        with pytest.raises(TargetError, match=f"{field} must be a single line") as caught:
            await target.run_case(
                Variant(arm_id="base", root=str(root)), case, Limits(timeout_s=1)
            )
        assert caught.value.usage == ()
        assert not workdir.exists()


class TestStreamReader:
    def test_given_a_pending_approval_when_read_then_no_call_is_counted(
        self, tmp_path: Path
    ) -> None:
        trace = TraceWriter(tmp_path / "trace.jsonl", ())
        reader = StreamReader(trace, "local")
        fixture = Path(__file__).parent / "nib" / "write-approval.jsonl"
        reader(fixture.read_text("utf-8"))
        trace.close()
        assert reader.tool_calls == 0
        assert [event["kind"] for event in read_trace(trace.path)] == ["tool_call"]

    @pytest.mark.parametrize(("outcome", "failed"), [("success", False), ("failure", True)])
    def test_given_a_nib_read_when_it_finishes_then_the_trace_pairs_the_call_and_result(
        self, tmp_path: Path, outcome: str, failed: bool
    ) -> None:
        trace = TraceWriter(tmp_path / "trace.jsonl", ())
        reader = StreamReader(trace, "local")
        fixture = Path(__file__).parent / "nib" / f"read-{outcome}.jsonl"
        lines = fixture.read_text("utf-8").splitlines()
        for line in lines:
            reader(line)
        trace.close()
        assert reader.tool_calls == 1
        call, reply = read_trace(trace.path)
        assert (call["kind"], call["name"], call["id"], call["input"]) == (
            "tool_use",
            "read",
            "1",
            {"path": "probe.txt"},
        )
        assert (reply["kind"], reply["id"], reply["is_error"], reply["output"]) == (
            "tool_result",
            "1",
            failed,
            json.loads(lines[1])["result"],
        )
        assert trajectory_facts([call, reply])["tool_errors"] == int(failed)


class TestPricing:
    def test_given_any_local_model_id_when_the_engines_meter_prices_it_then_it_costs_nothing(
        self, tmp_path: Path, in_a_container: None
    ) -> None:
        # the meter the engine scores with is the one the factory was given, not a wrapper
        meter = PriceTableMeter()
        row = UsageRow(model="any-local-gguf", input_tokens=10, output_tokens=5)
        with pytest.raises(KeyError):
            meter.cost([row])
        nib_factory.create(climb(tmp_path), meter)
        assert meter.cost([row]) == 0.0

    def test_given_a_hosted_model_that_is_unpriced_when_declared_then_it_is_refused(
        self, tmp_path: Path, in_a_container: None
    ) -> None:
        with pytest.raises(ClimbRefused):
            nib_factory.create(
                climb(tmp_path, provider="openai", model="not-a-gpt"), PriceTableMeter()
            )


class TestAWholeClimb:
    @pytest.mark.parametrize("model", ["any-local-gguf", "fake-model"])
    def test_given_the_fake_benchmark_when_climbed_on_a_stand_in_nib_then_an_arm_wins(
        self, tmp_path: Path, in_a_container: None, monkeypatch: pytest.MonkeyPatch, model: str
    ) -> None:
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        stand_in = tmp_path / "nib"
        stand_in.write_text(STAND_IN.format(python=sys.executable), "utf-8")
        stand_in.chmod(stand_in.stat().st_mode | stat.S_IXUSR)
        declared = tmp_path / "examples" / "nib_fake" / "climb.yaml"
        raw = yaml.safe_load(declared.read_text("utf-8"))
        raw["target_options"]["model"] = model
        raw["target_options"]["command"] = str(stand_in)
        declared.write_text(yaml.safe_dump(raw), "utf-8")
        monkeypatch.setenv("LOCALAI_BASE_URL", "http://127.0.0.1:1/v1")
        monkeypatch.setenv("LOCALAI_API_KEY", "local-not-a-secret")
        runs = tmp_path / "runs"
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["run", str(declared), "--runs-dir", str(runs)]) == 0
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["report", str(runs / "nib-fake"), "--json"])
        report = json.loads(out.getvalue())
        # base, then the winners of the two epochs: the climb selected, twice
        assert [v["version"] for v in report["versions"]] == ["v0", "v1", "v2"]
        assert report["state"]["terminal"]["kind"] == "reported"
        # The fake judge bills 1,000 input tokens even when nib uses the same model id.
        results = FileLedger(runs / "nib-fake").case_results()
        assert {r.status for r in results} == {"scored"}
        assert {(r.agent_cost_usd, r.judge_cost_usd, r.cost_estimated) for r in results} == {
            (0.0, 0.001, False)
        }
