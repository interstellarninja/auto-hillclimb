"""The shape every process target takes (`adapters/common/process_target.py`): one base
class, the same hooks and the same module split in hermes, pi and openclaw."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.process_target import Launch, ProcessTarget
from auto_hillclimb.adapters.common.trace import TraceWriter, read_trace
from auto_hillclimb.adapters.targets.hermes import HermesTarget
from auto_hillclimb.adapters.targets.openclaw import OpenclawTarget
from auto_hillclimb.adapters.targets.pi import PiTarget
from auto_hillclimb.core.types import Surface
from auto_hillclimb.services.metering import PriceTableMeter

TARGETS = {"hermes": HermesTarget, "pi": PiTarget, "openclaw": OpenclawTarget}
HOOKS = ("_load", "_lay_out", "_argv", "_child_env", "_conclude")
MODULES = ("adapter", "factory", "surface", "usage")


class TestTheShape:
    @pytest.mark.parametrize("name", sorted(TARGETS))
    def test_given_a_process_target_when_read_then_it_supplies_every_hook_itself(
        self, name: str
    ) -> None:
        target = TARGETS[name]
        assert issubclass(target, ProcessTarget)
        assert [hook for hook in HOOKS if hook in vars(target)] == list(HOOKS)
        assert name == target.WHO
        assert f"ahc-{name}-" == target.ROOT_PREFIX

    @pytest.mark.parametrize("name", sorted(TARGETS))
    def test_given_a_process_target_when_its_package_is_read_then_the_modules_are_the_same(
        self, name: str
    ) -> None:
        for module in MODULES:
            importlib.import_module(f"auto_hillclimb.adapters.targets.{name}.{module}")


class Minimal(ProcessTarget[object]):  # type: ignore[type-var]
    WHO = "minimal"
    ROOT_PREFIX = "ahc-minimal-"


class TestLaunch:
    async def test_given_a_failed_layout_when_launched_then_the_root_goes_and_it_reads_cancelled(
        self, tmp_path: Path
    ) -> None:
        target = Minimal(
            Surface(kind="t", root=str(tmp_path), include=("a",)),
            PriceTableMeter(),
            model="m",
        )
        root = tmp_path / "root"
        root.mkdir()
        trace = TraceWriter(tmp_path / "trace.jsonl", ())
        cleaned: list[bool] = []

        def prepare() -> Launch:
            raise RuntimeError("the layout failed")

        with pytest.raises(RuntimeError, match="the layout failed"):
            await target._launch(
                root,
                trace,
                workdir=tmp_path,
                deadline_s=5.0,
                prepare=prepare,
                stored=lambda: None,
                cleanup=lambda: cleaned.append(True),
            )
        assert not root.exists()
        assert cleaned == [True]
        records = read_trace(tmp_path / "trace.jsonl")
        assert [(r["kind"], r["stop"], r["home_removed"]) for r in records] == [
            ("outcome", "cancelled", True)
        ]

    async def test_given_a_child_when_launched_then_its_exit_store_and_guard_come_back(
        self, tmp_path: Path
    ) -> None:
        target = Minimal(
            Surface(kind="t", root=str(tmp_path), include=("a",)),
            PriceTableMeter(),
            model="m",
        )
        root = tmp_path / "root"
        root.mkdir()
        lines: list[str] = []
        ran = await target._launch(
            root,
            TraceWriter(tmp_path / "trace.jsonl", ()),
            workdir=tmp_path,
            deadline_s=30.0,
            prepare=lambda: Launch(
                [sys.executable, "-c", "print('hi')"], {}, lines.append, lambda: ""
            ),
            stored=lambda: "store",
        )
        assert (ran.exit.returncode, ran.tripped, ran.stored, ran.removed) == (0, [], "store", True)
        assert lines == ["hi"]
