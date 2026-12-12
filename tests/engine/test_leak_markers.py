"""The grader-content tripwire: a benchmark's declared grader text refused on the surface, in
the proposer's working copy and in an arm, naming the marker and the file."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import ScriptedArm
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.leaks import LeakMarkers, find_leak
from auto_hillclimb.core.ports import LeakMarked
from auto_hillclimb.core.types import Arm, FileChange, Manifest, Surface
from auto_hillclimb.engine.checks import check_arm
from auto_hillclimb.services.ledger import FileLedger
from tests.support import cases_path, make_climb, run_climb

NOTE = Manifest(changes="what", provenance="where from")
MARKERS = LeakMarkers(strings=("looked for 'cite sources'",), globs=("solution/solve.sh",))
SURFACE = Surface(kind="prompt", root="/h", include=("prompt.txt", "notes/*"), max_files_changed=2)


class _Marked(FakeBenchmark):
    def __init__(self, path: Path, markers: LeakMarkers = MARKERS) -> None:
        super().__init__(path)
        self._markers = markers

    def leak_markers(self) -> LeakMarkers:
        return self._markers


def arm(*files: tuple[str, str], manifest: Manifest = NOTE) -> Arm:
    return Arm(
        id="e1-a1",
        kind="candidate",
        files=tuple(FileChange(path=p, content=c) for p, c in files),
        manifest=manifest,
        fingerprint="f",
    )


class TestFindLeak:
    def test_given_a_marker_in_a_files_text_when_scanned_then_it_and_the_file_are_named(
        self,
    ) -> None:
        files = [("a.md", "fine"), ("b.md", "the judge looked for 'cite sources' here")]
        assert find_leak(MARKERS, files) == "marker \"looked for 'cite sources'\" in b.md"

    def test_given_a_path_whose_tail_matches_a_glob_when_scanned_then_the_glob_is_named(
        self,
    ) -> None:
        assert find_leak(MARKERS, [("evidence/task1/solution/solve.sh", None)]) == (
            "evidence/task1/solution/solve.sh matches the grader glob 'solution/solve.sh'"
        )
        assert find_leak(MARKERS, [("solve.sh", "x"), ("solutions/solve.sh", "x")]) is None

    def test_given_no_markers_when_scanned_then_nothing_fires(self) -> None:
        assert find_leak(None, [("solution/solve.sh", "x")]) is None
        assert find_leak(LeakMarkers(), [("solution/solve.sh", "x")]) is None

    def test_given_a_short_marker_when_declared_then_it_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            LeakMarkers(strings=("pass",))


class TestArmCheck:
    def test_given_an_arm_holding_grader_text_when_checked_then_it_is_refused_naming_it(
        self,
    ) -> None:
        leaked = arm(("prompt.txt", "Do what the judge looked for 'cite sources' says."))
        assert check_arm(SURFACE, leaked, markers=MARKERS) == (
            "grader text in the arm: marker \"looked for 'cite sources'\" in prompt.txt"
        )
        assert check_arm(SURFACE, leaked) is None

    def test_given_a_manifest_holding_grader_text_when_checked_then_it_is_refused(self) -> None:
        told = Manifest(changes="cite", provenance="the judge looked for 'cite sources'")
        assert check_arm(SURFACE, arm(("prompt.txt", "Cite."), manifest=told), markers=MARKERS) == (
            "grader text in the arm: marker \"looked for 'cite sources'\" in manifest.json"
        )

    def test_given_an_arm_adding_a_graders_file_when_checked_then_it_is_refused(self) -> None:
        surface = SURFACE.model_copy(update={"include": ("**",)})
        assert check_arm(surface, arm(("notes/solution/solve.sh", "x")), markers=MARKERS) == (
            "grader text in the arm: notes/solution/solve.sh matches the grader glob "
            "'solution/solve.sh'"
        )


class TestInAClimb:
    async def test_given_grader_text_under_the_surface_when_declared_then_refused_free(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        (Path(climb.surface.root) / "prompt.txt").write_text(
            "Give what the grader looked for 'cite sources' wants.\n", "utf-8"
        )
        benchmark = _Marked(cases_path(climb))
        assert isinstance(benchmark, LeakMarked)
        with pytest.raises(ClimbRefused) as refused:
            await run_climb(climb, tmp_path / "run", benchmark=benchmark)
        assert str(refused.value) == (
            "grader text under the surface's root: marker \"looked for 'cite sources'\" in "
            "prompt.txt"
        )

    async def test_given_feedback_that_carries_grader_text_when_proposing_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1)
        run = tmp_path / "run"
        terminal = await run_climb(
            climb,
            run,
            script=((ScriptedArm(append={"prompt.txt": "Cite."}, manifest=NOTE),),),
            benchmark=_Marked(cases_path(climb)),
        )
        assert terminal.kind == "failed"
        assert terminal.reason.startswith(
            "SandboxError: grader text in the proposer's working copy: marker "
            "\"looked for 'cite sources'\" in feedback/"
        )
        assert FileLedger(run).load_state().proposals == ()

    async def test_given_markers_that_never_appear_when_climbed_then_nothing_changes(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1)
        quiet = LeakMarkers(strings=("a phrase no file holds",), globs=("solution/solve.sh",))
        terminal = await run_climb(
            climb,
            tmp_path / "run",
            script=((ScriptedArm(append={"prompt.txt": "Always cite sources."}, manifest=NOTE),),),
            benchmark=_Marked(cases_path(climb), quiet),
        )
        assert terminal.kind == "reported"
