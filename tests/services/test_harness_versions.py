"""Harness versions: the base is v0, each arm an epoch kept the next, derived from the record."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.types import ClimbState, Selection
from auto_hillclimb.services.lineage import harness_versions, versioned
from auto_hillclimb.services.report import report_document, report_run
from auto_hillclimb.services.status import climb_status, render_status

ROOT = Path(__file__).resolve().parents[2]
OLD_RUN = ROOT / "tests" / "integration" / "golden" / "old-names" / "run"


def kept(epoch: int, winner: str | None, incumbent: str | None = None) -> Selection:
    return Selection(
        epoch=epoch,
        prior_incumbent_id="base",
        winner_id=winner,
        noise_reading=0.0,
        incumbent_id=incumbent,
    )


def state(*selections: Selection) -> ClimbState:
    return ClimbState(climb_id="c", climb_fingerprint="f", selections=selections)


class TestHarnessVersions:
    def test_given_no_epoch_kept_an_arm_when_read_then_only_the_base_is_v0(self) -> None:
        assert harness_versions(state(kept(1, None))) == {"base": "v0"}

    def test_given_epochs_kept_in_order_when_read_then_each_kept_arm_is_the_next_version(
        self,
    ) -> None:
        recorded = state(kept(3, "e3-a2"), kept(1, "e1-a1"), kept(2, None))
        assert harness_versions(recorded) == {"base": "v0", "e1-a1": "v1", "e3-a2": "v2"}

    def test_given_an_arm_kept_again_when_read_then_it_keeps_its_first_version(self) -> None:
        recorded = state(kept(1, "e1-a1"), kept(2, "e2-a1"), kept(3, None, incumbent="e1-a1"))
        assert harness_versions(recorded) == {"base": "v0", "e1-a1": "v1", "e2-a1": "v2"}

    def test_given_an_arm_when_versioned_then_the_version_stands_beside_its_id(self) -> None:
        versions = {"base": "v0", "e1-a1": "v1"}
        assert (versioned("e1-a1", versions), versioned("e9-a1", versions)) == (
            "v1 (e1-a1)",
            "e9-a1",
        )


class TestVersionsShown:
    def test_given_a_run_directory_from_before_versions_when_reported_then_they_are_shown(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        shutil.copytree(OLD_RUN, run)
        lines = report_run(run).splitlines()
        assert lines[3:5] == [
            "winner     v2 (r2-a1)",
            "versions   v0 (base), v1 (r1-a1), v2 (r2-a1)",
        ]
        assert report_document(run)["versions"] == [
            {"version": "v0", "arm_id": "base"},
            {"version": "v1", "arm_id": "r1-a1"},
            {"version": "v2", "arm_id": "r2-a1"},
        ]

    def test_given_an_ended_climb_when_status_is_read_then_the_winner_has_its_version(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        shutil.copytree(ROOT / "examples", tmp_path / "examples")
        runs = tmp_path / "runs"
        main(["run", str(tmp_path / "examples" / "fake_climb.yaml"), "--runs-dir", str(runs)])
        status = climb_status(runs / "fake-climb")
        assert (status.winner_id, status.winner_version) == ("e2-a1", "v2")
        assert "winner     v2 (e2-a1)\n" in render_status(status)
