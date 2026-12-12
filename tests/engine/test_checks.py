from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.core.errors import EvaluationDrift
from auto_hillclimb.core.reward import CriterionPassRate
from auto_hillclimb.core.types import Arm, FileChange, Manifest, Surface, arm_fingerprint
from auto_hillclimb.engine.checks import (
    check_arm,
    control_arm,
    scorer_identity,
    verify_frozen,
)
from tests.support import cases_path, make_climb

SURFACE = Surface(
    kind="config", root="/h", include=("prompt.txt", "skills/*.md"), max_files_changed=2
)
NOTE = Manifest(changes="what", provenance="where from")


def arm(*paths: str, manifest: Manifest | None = NOTE, **extra: tuple[str, ...]) -> Arm:
    return Arm(
        id="e1-a1",
        parent_id="base",
        kind="candidate",
        files=tuple(FileChange(path=p, content="x") for p in paths),
        manifest=manifest,
        fingerprint="f",
        **extra,
    )


class TestCheckArm:
    def test_given_an_arm_inside_the_surface_when_checked_then_it_may_be_built(self) -> None:
        assert check_arm(SURFACE, arm("prompt.txt", "skills/a.md")) is None

    def test_given_a_file_outside_the_surface_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm("prompt.txt", "bench/scorer.py")) == (
            "outside the surface: bench/scorer.py"
        )

    def test_given_a_path_that_climbs_out_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm("skills/../../engine.md")) == (
            "outside the surface: skills/../../engine.md"
        )

    def test_given_a_symlink_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm("prompt.txt", symlinks=("skills/a.md",))) == (
            "symlink in the arm: skills/a.md"
        )

    def test_given_a_non_text_file_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm(binary=("prompt.txt",))) == (
            "non-text file in the arm: prompt.txt"
        )

    def test_given_no_manifest_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm("prompt.txt", manifest=None)) == "no manifest"

    def test_given_a_manifest_without_what_changed_when_checked_then_it_is_refused(self) -> None:
        blank = Manifest(changes="  ", provenance="p")
        assert check_arm(SURFACE, arm("prompt.txt", manifest=blank)) == (
            "the manifest does not say what changed"
        )

    def test_given_a_manifest_without_provenance_when_checked_then_it_is_refused(self) -> None:
        blank = Manifest(changes="c", provenance="")
        assert check_arm(SURFACE, arm("prompt.txt", manifest=blank)) == (
            "the manifest states no provenance"
        )

    def test_given_more_files_than_allowed_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm("prompt.txt", "skills/a.md", "skills/b.md")) == (
            "3 files changed; the surface allows 2"
        )

    def test_given_a_manifest_and_no_change_when_checked_then_it_is_refused(self) -> None:
        assert check_arm(SURFACE, arm()) == "the arm changes nothing"


class TestControlArm:
    def test_given_a_parent_when_the_control_is_made_then_it_has_no_change(self) -> None:
        parent = Arm(id="e1-a1", parent_id="base", kind="candidate", fingerprint="pf")
        assert control_arm(parent, "e2") == Arm(
            id="e2-control",
            parent_id="e1-a1",
            kind="control",
            fingerprint=arm_fingerprint("pf", ()),
        )


class TestVerifyFrozen:
    def test_given_the_declared_hashes_when_verified_then_nothing_is_raised(
        self, tmp_path: Path
    ) -> None:
        reward = CriterionPassRate()
        climb = make_climb(tmp_path)
        benchmark = FakeBenchmark(cases_path(climb))
        declared = climb.model_copy(
            update={
                "benchmark_hash": benchmark.content_hash(),
                "scorer_hash": scorer_identity(benchmark, reward),
            }
        )
        verify_frozen(declared, benchmark, reward)

    def test_given_a_changed_benchmark_and_scorer_when_verified_then_both_are_named(
        self, tmp_path: Path
    ) -> None:
        reward = CriterionPassRate()
        climb = make_climb(tmp_path)
        benchmark = FakeBenchmark(cases_path(climb))
        declared = climb.model_copy(
            update={
                "benchmark_hash": benchmark.content_hash(),
                "scorer_hash": scorer_identity(benchmark, reward),
            }
        )
        with cases_path(climb).open("a") as handle:
            handle.write("# an easier case\n")
        with pytest.raises(EvaluationDrift) as raised:
            verify_frozen(declared, benchmark, CriterionPassRate(version=2))
        assert str(raised.value) == (
            "the benchmark changed since the climb was declared; "
            "the scorer changed since the climb was declared"
        )
