"""The benchmark contract: what every benchmark adapter must do, as tests any benchmark
inherits. A benchmark's test file subclasses `BenchmarkContract` and supplies a
`BenchmarkKit` from a ``kit`` fixture.

    class TestMyBenchmarkContract(BenchmarkContract):
        @pytest.fixture
        def kit(self, tmp_path: Path) -> BenchmarkKit:
            return BenchmarkKit(make=lambda: MyBenchmark(...), workdirs=tmp_path / "cells")
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from auto_hillclimb.core.ports import BenchmarkAdapter
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, CaseScore, Limits, RunOutcome

__all__ = ["BenchmarkContract", "BenchmarkKit"]

LIMITS = Limits(timeout_s=5.0)


@dataclass
class BenchmarkKit:
    """What a benchmark's test file hands the contract."""

    #: A fresh adapter over the same task set, each time it is called.
    make: Callable[[], BenchmarkAdapter]
    #: A folder under which the contract stages cases, one fresh folder each.
    workdirs: Path
    #: An outcome the scorer must pass, for a case as staged; None: no known answer.
    good: Callable[[Case, CaseInput], RunOutcome] | None = None
    #: What two stagings of one case must agree on; by default all but the folder. A
    #: benchmark that starts a container per staging leaves its name out too.
    alike: Callable[[CaseInput], CaseInput] = lambda staged: staged.model_copy(
        update={"workdir": ""}
    )


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def _passed(score: CaseScore) -> bool:
    return all(c.verdict == "pass" for c in score.criteria) and all(score.gates.values())


class BenchmarkContract:
    """Every benchmark. Not collected on its own: a benchmark's file subclasses it."""

    @pytest.fixture
    def kit(self, tmp_path: Path) -> BenchmarkKit:
        raise NotImplementedError

    def test_given_the_splits_when_listed_then_full_holds_spike_and_held_out_is_apart(
        self, kit: BenchmarkKit
    ) -> None:
        bench = kit.make()
        full = {c.id for c in bench.cases("full")}
        assert full
        assert {c.id for c in bench.cases("spike")} <= full
        assert not {c.id for c in bench.cases("held_out")} & full

    def test_given_two_adapters_on_one_set_when_hashed_then_both_hashes_agree(
        self, kit: BenchmarkKit
    ) -> None:
        first, second = kit.make(), kit.make()
        assert first.content_hash() == second.content_hash() != ""
        assert first.scorer_hash() == second.scorer_hash() != ""
        assert [c.id for c in first.cases("full")] == [c.id for c in second.cases("full")]

    def test_given_a_case_when_staged_twice_then_both_folders_are_alike_and_release_is_safe(
        self, kit: BenchmarkKit
    ) -> None:
        bench = kit.make()
        case = bench.cases("full")[0]
        one, two = kit.workdirs / "one", kit.workdirs / "two"
        one.mkdir(parents=True)
        two.mkdir(parents=True)
        first, second = bench.stage(case, one), bench.stage(case, two)
        assert kit.alike(first) == kit.alike(second)
        assert _tree(one) == _tree(two)
        for staged in (first, first, second):
            bench.release(staged)

    async def test_given_a_known_good_outcome_when_scored_twice_then_it_passes_both_times(
        self, kit: BenchmarkKit
    ) -> None:
        if kit.good is None:
            pytest.skip("the kit has no known answer")
        bench = kit.make()
        case = bench.cases("full")[0]
        workdir = kit.workdirs / "good"
        workdir.mkdir(parents=True)
        staged = bench.stage(case, workdir)
        outcome = kit.good(case, staged)
        first = await bench.score(case, outcome, LIMITS)
        second = await bench.score(case, outcome, LIMITS)
        bench.release(staged)
        assert _passed(first)
        assert first == second
