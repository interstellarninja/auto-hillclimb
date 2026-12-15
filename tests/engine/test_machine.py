"""The climb, end to end on fakes. One class per behaviour of the state machine."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import ClassVar

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeFault, FakeTarget
from auto_hillclimb.core.errors import (
    BenchmarkError,
    ClimbDrift,
    ClimbPaused,
    ClimbRefused,
    TargetError,
)
from auto_hillclimb.core.ports import SearchStrategy
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.thresholds import CONFIRMED, UNCONFIRMED
from auto_hillclimb.core.types import (
    Attempt,
    Binds,
    CaseInput,
    CaseScore,
    CellKey,
    Climb,
    EpochPlan,
    FailureRouting,
    LedgerRow,
    Limits,
    Pool,
    ProposalRecord,
    ProposerBrief,
    ProposerResult,
    RunOutcome,
    Selection,
    Split,
    SplitBy,
    Terminal,
    Threshold,
    Variant,
    arm_fingerprint,
)
from auto_hillclimb.engine.machine import ClimbMachine
from auto_hillclimb.services.budget import BudgetGuard
from auto_hillclimb.services.decisions import DecisionRefused
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.sandbox import DirSandbox
from auto_hillclimb.steering.interactive import release_basis
from auto_hillclimb.steering.strategy import strategy_for
from tests.support import (
    CELL_USD,
    CITES,
    CONCISE,
    METER,
    NO_MANIFEST,
    NOTE,
    OUTSIDE,
    SCRIPT,
    SYMLINK,
    Killed,
    SpyProposer,
    SpyTarget,
    appends,
    cases_path,
    make_climb,
    run_climb,
)

Summary = tuple[str, str | None, int, str, str, bool, int, str, str]


def summary(rows: list[LedgerRow]) -> list[Summary]:
    """The arms' rows; a proposer call's row is asserted on its own (`TestProposerRow`)."""
    return [
        (
            r.arm_id,
            r.parent_id,
            r.epoch,
            r.stage,
            r.status,
            r.selected,
            r.cells,
            f"{r.criteria_passed}/{r.criteria_total}",
            r.reason,
        )
        for r in rows
        if r.kind != "proposer"
    ]


def in_epoch(rows: list[LedgerRow], epoch: int) -> list[LedgerRow]:
    return [r for r in rows if r.epoch == epoch and r.stage != "finalise" and r.kind != "proposer"]


def rewards(rows: list[LedgerRow]) -> dict[str, float | None]:
    return {
        r.arm_id: None if r.mean_reward is None else round(r.mean_reward, 4)
        for r in rows
        if r.stage != "finalise" and r.kind != "proposer"
    }


def terminal_events(ledger: FileLedger) -> list[str]:
    return [str(e["kind"]) for e in ledger.events() if e["event"] == "terminal"]


BASE_ARMS = ("base", "base-repeat")
#: The development cases of the test world; the held-out one never reaches a proposer.
ALL_CASES = ("c1", "c2", "c3")

BASELINE: list[Summary] = [
    ("base", None, 0, "baseline", "scored", False, 3, "1/8", ""),
    ("base-repeat", "base", 0, "baseline", "scored", False, 3, "1/8", ""),
]
EPOCH_1_REFUSED: list[Summary] = [
    ("e1-a3", "base", 1, "check", "refused", False, 0, "0/0", "outside the surface: scorer.py"),
    ("e1-a4", "base", 1, "check", "refused", False, 0, "0/0", "no manifest"),
]


class TestClimbWithAWinner:
    async def test_given_arms_that_help_when_the_climb_runs_then_it_reports_the_winner(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        terminal = await run_climb(make_climb(tmp_path), run)
        ledger = FileLedger(run)
        rows = ledger.rows()
        assert terminal == Terminal(
            kind="reported", reason="a winner cleared the noise reading", winner_id="e2-a1"
        )
        assert summary(rows) == [
            *BASELINE,
            *EPOCH_1_REFUSED,
            ("e1-control", "base", 1, "full", "scored", False, 3, "1/8", ""),
            ("e1-a1", "base", 1, "full", "scored", True, 3, "4/8", ""),
            ("e1-a2", "base", 1, "full", "scored", False, 3, "3/8", ""),
            (
                "e2-a2",
                "e1-a1",
                2,
                "check",
                "refused",
                False,
                0,
                "0/0",
                "symlink in the arm: prompt.txt",
            ),
            ("e2-control", "e1-a1", 2, "full", "scored", False, 3, "4/8", ""),
            ("e2-a1", "e1-a1", 2, "full", "scored", True, 3, "6/8", ""),
            ("base", None, 2, "finalise", "scored", False, 1, "0/2", ""),
            ("e2-a1", "e1-a1", 2, "finalise", "scored", False, 1, "2/2", ""),
        ]
        assert rewards(rows) == {
            "base": 0.1111,
            "base-repeat": 0.1111,
            "e1-a3": None,
            "e1-a4": None,
            "e1-control": 0.1111,
            "e1-a1": 0.5,
            "e1-a2": 0.3333,
            "e2-a2": None,
            "e2-control": 0.5,
            "e2-a1": 0.7778,
        }

    async def test_given_an_epoch_with_a_winner_when_recorded_then_it_is_promoted_once(
        self, tmp_path: Path
    ) -> None:
        """Promote is the step of record where the winner becomes the next harness."""
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path), run)
        await run_climb(make_climb(tmp_path), run)
        events = FileLedger(run).events()
        promoted = [(e["epoch"], e["arm"], e["from"]) for e in events if e["event"] == "promote"]
        names = [e["event"] for e in events]
        assert promoted == [(1, "e1-a1", "base"), (2, "e2-a1", "e1-a1")]
        assert names.index("promote") == names.index("record") + 1

    async def test_given_a_finished_climb_when_its_state_is_read_then_it_holds_the_whole_story(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path), run)
        ledger = FileLedger(run)
        state = ledger.load_state()
        assert (state.noise_reading, state.incumbent_id) == (0.0, "e2-a1")
        assert state.proposals == (
            ProposalRecord(epoch=1, parent_id="base", arm_ids=("e1-a1", "e1-a2", "e1-a3", "e1-a4")),
            ProposalRecord(epoch=2, parent_id="e1-a1", arm_ids=("e2-a1", "e2-a2")),
        )
        assert [(s.epoch, s.prior_incumbent_id, s.winner_id) for s in state.selections] == [
            (1, "base", "e1-a1"),
            (2, "e1-a1", "e2-a1"),
        ]
        assert state.held_out == {"base": 0.0, "e2-a1": 1.0}
        cases = ledger.case_results()
        assert len(cases) == len({c.key for c in cases}) == 23
        assert sum(c.cost_usd for c in cases) == pytest.approx(23 * 0.011)

    async def test_given_a_climb_when_it_runs_then_the_engine_adds_one_control_per_epoch(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path), run)
        ledger = FileLedger(run)
        controls = [ledger.load_arm(r.arm_id) for r in ledger.rows() if r.kind == "control"]
        assert [(a.id, a.parent_id, a.files, a.manifest) for a in controls] == [
            ("e1-control", "base", (), None),
            ("e2-control", "e1-a1", (), None),
        ]

    async def test_given_a_winner_when_the_next_epoch_is_proposed_then_it_starts_from_the_winner(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path), run)
        assert (run / "arms" / "e2-a1" / "patch.diff").read_text() == (
            "--- a/prompt.txt\n+++ b/prompt.txt\n@@ -1,2 +1,3 @@\n"
            " Answer the question that is asked.\n Always cite sources.\n+Show your steps.\n"
        )


NOISY_CASES = """\
cases:
  - id: c1
    split: spike
    prompt: "Summarise."
    criteria:
      - {id: answers, keyword: "answer the question"}
      - {id: cites, keyword: "cite sources"}
      - {id: concise, keyword: "be concise"}
      - {id: steps, keyword: "show your steps"}
  - id: c2
    split: full
    prompt: "List."
    criteria:
      - {id: answers, keyword: "answer the question"}
      - {id: cites, keyword: "cite sources"}
"""
#: The second baseline run loses a criterion on c2: 0.375 against 0.125, a noise of 0.25.
NOISE = FakeFault(kind="omit", case="c2", arm="base-repeat", keyword="answer")


#: Four pass-or-fail cases. The base run fails c1 and the repeat fails c2: equal means, two
#: cases of four that disagree. The A/A shape of the rules epoch, made small.
FLIP_CASES = """\
cases:
""" + "".join(
    f"""  - id: f{i}
    split: full
    prompt: "Answer."
    criteria:
      - {{id: answers, keyword: "answer the question"}}
"""
    for i in range(1, 5)
)
FLIPS = [
    FakeFault(kind="omit", case="f1", arm="base", keyword="answer"),
    FakeFault(kind="omit", case="f2", arm="base-repeat", keyword="answer"),
]


class TestNoiseReadCaseByCase:
    async def test_given_two_runs_that_flip_different_cases_when_read_then_the_floor_counts_them(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cases=FLIP_CASES, max_epochs=1)
        await run_climb(climb, run, script=[[CONCISE]], faults=FLIPS)
        ledger = FileLedger(run)
        assert (rewards(ledger.rows())["base"], rewards(ledger.rows())["base-repeat"]) == (
            0.75,
            0.75,
        )
        assert ledger.load_state().noise_reading == 0.5

    async def test_given_a_one_case_lead_inside_two_flipped_cases_when_run_then_no_arm_wins(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cases=FLIP_CASES, max_epochs=1)
        terminal = await run_climb(climb, run, script=[[CONCISE]], faults=FLIPS)
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert rewards(FileLedger(run).rows())["e1-a1"] == 1.0


class TestHeldOutConfirmsTheWinner:
    async def test_given_a_winner_that_does_not_beat_the_base_held_out_when_run_then_no_winner(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        # The arm's gain on the development cases does not carry to the held-out case.
        unconfirmed = FakeFault(kind="omit", case="h1", arm="e1-a1", keyword="cite")
        terminal = await run_climb(climb, run, script=[[CITES]], faults=[unconfirmed])
        state = FileLedger(run).load_state()
        assert terminal == Terminal(
            kind="reported",
            reason=(
                "e1-a1 cleared the noise reading and did not beat the base on the held-out "
                "set (0.0000 against 0.0000), so it is not the winner"
            ),
        )
        assert state.held_out == {"base": 0.0, "e1-a1": 0.0}
        assert [s.winner_id for s in state.selections] == ["e1-a1"]

    async def test_given_a_winner_that_beats_the_base_held_out_when_run_then_it_wins(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        terminal = await run_climb(make_climb(tmp_path, max_epochs=1), run, script=[[CITES]])
        assert terminal == Terminal(
            kind="reported", reason="a winner cleared the noise reading", winner_id="e1-a1"
        )
        assert FileLedger(run).load_state().held_out == {"base": 0.0, "e1-a1": 0.5}


class NoVerdictBenchmark(FakeBenchmark):
    """A benchmark whose judge gives no verdict on the cells whose folder ends in ``cells``."""

    def __init__(self, path: Path, *, cells: tuple[str, ...]) -> None:
        super().__init__(path)
        self._cells = cells

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        if outcome.workdir and outcome.workdir.endswith(self._cells):
            raise BenchmarkError(f"case {case.id}: the judge gave no verdict twice")
        return await super().score(case, outcome, limits)


class TestInconclusiveCells:
    async def test_given_one_inconclusive_base_cell_within_the_share_when_run_then_it_is_reported(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"max_inconclusive_share": 0.5}
        )
        benchmark = NoVerdictBenchmark(cases_path(climb), cells=("base/c2/0",))
        terminal = await run_climb(climb, run, script=[[CITES]], benchmark=benchmark)
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")
        (base_row,) = [r for r in FileLedger(run).rows() if r.key == ("base", False)]
        assert (base_row.status, base_row.reason, base_row.cells) == (
            "scored",
            "inconclusive on 1 of 3 cells: c2#0",
            3,
        )

    async def test_given_more_inconclusive_cells_than_the_share_when_run_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"max_inconclusive_share": 0.0}
        )
        benchmark = NoVerdictBenchmark(cases_path(climb), cells=("base/c2/0",))
        terminal = await run_climb(climb, run, script=[[CITES]], benchmark=benchmark)
        assert terminal == Terminal(
            kind="failed",
            reason="BaselineFailed: the base arm was not scored on every case: base crashed",
        )
        (base_row,) = [r for r in FileLedger(run).rows() if r.key == ("base", False)]
        assert base_row.reason == (
            "inconclusive on 1 of 3 cells, more than the declared share 0.00: c2#0"
        )


class FactTarget(SpyTarget):
    """Reports, as the fact ``bound``, whether the case is one of ``bound_on``."""

    def __init__(self, climb: Climb, bound_on: tuple[str, ...]) -> None:
        super().__init__(climb)
        self._bound_on = bound_on

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        outcome = await super().run_case(variant, case, limits)
        return outcome.model_copy(update={"facts": {"bound": case.case_id in self._bound_on}})


class TestMechanismBinds:
    """`binds`: the base arm must show the mechanism the race is about before any epoch."""

    async def test_given_a_fact_the_base_rarely_shows_when_run_then_no_epoch_is_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"binds": Binds(fact="bound", min_share=0.5)}
        )
        target = FactTarget(climb, bound_on=("c2",))
        terminal = await run_climb(climb, run, script=[[CITES]], target=target)
        assert terminal == Terminal(
            kind="reported",
            reason=(
                "the mechanism does not bind: the base arm showed bound on 2 of 6 cells, "
                "below the declared share 0.50; no epoch was run"
            ),
        )
        assert {arm for arm, _, _ in target.ran} == {"base", "base-repeat"}
        assert [r.arm_id for r in FileLedger(run).rows()] == ["base", "base-repeat"]

    async def test_given_a_fact_the_base_shows_enough_when_run_then_the_epochs_go_ahead(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"binds": Binds(fact="bound", min_share=0.5)}
        )
        target = FactTarget(climb, bound_on=("c1", "c2"))
        terminal = await run_climb(climb, tmp_path / "run", script=[[CITES]], target=target)
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")


class TestClimbWithNoWinner:
    async def test_given_a_lead_inside_the_noise_when_the_climb_runs_then_no_arm_wins(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cases=NOISY_CASES, max_epochs=1)
        terminal = await run_climb(climb, run, script=[[CONCISE]], faults=[NOISE])
        ledger = FileLedger(run)
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert ledger.load_state().noise_reading == 0.25
        assert rewards(ledger.rows()) == {
            "base": 0.375,
            "base-repeat": 0.125,
            "e1-control": 0.375,
            "e1-a1": 0.5,
        }
        assert [(r.arm_id, r.status, r.selected) for r in in_epoch(ledger.rows(), 1)] == [
            ("e1-control", "scored", False),
            ("e1-a1", "scored", False),
        ]
        assert ledger.load_state().incumbent_id == "base"
        assert "promote" not in [e["event"] for e in ledger.events()]

    async def test_given_the_same_lead_and_no_noise_when_the_climb_runs_then_the_arm_wins(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, cases=NOISY_CASES, max_epochs=1)
        terminal = await run_climb(climb, tmp_path / "run", script=[[CONCISE]])
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")

    async def test_given_no_noise_and_a_lead_below_the_minimum_effect_when_run_then_no_arm_wins(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cases=NOISY_CASES, max_epochs=1).model_copy(
            update={"min_effect": 0.2}
        )
        terminal = await run_climb(climb, run, script=[[CONCISE]])
        state = FileLedger(run).load_state()
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert (state.noise_reading, state.incumbent_id) == (0.0, "base")
        assert [(s.winner_id, s.min_effect) for s in state.selections] == [(None, 0.2)]
        assert state.selections[0].standings[1].lead == pytest.approx(0.125)

    async def test_given_a_proposer_with_nothing_to_offer_when_the_climb_runs_then_it_reports(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        terminal = await run_climb(make_climb(tmp_path), run, script=[])
        assert terminal == Terminal(kind="reported", reason="no arm cleared the noise reading")
        assert [r.arm_id for r in FileLedger(run).rows()] == [
            "base",
            "base-repeat",
            "e1-proposer",
            "e2-proposer",
            "base",
        ]


class TestRefusedArms:
    async def test_given_arms_the_check_refuses_when_the_climb_runs_then_each_is_a_row_and_unbuilt(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        target = SpyTarget(climb)
        await run_climb(climb, run, script=[[OUTSIDE, NO_MANIFEST, SYMLINK, CITES]], target=target)
        rows = FileLedger(run).rows()
        assert summary([r for r in rows if r.status == "refused"]) == [
            (
                "e1-a1",
                "base",
                1,
                "check",
                "refused",
                False,
                0,
                "0/0",
                "outside the surface: scorer.py",
            ),
            ("e1-a2", "base", 1, "check", "refused", False, 0, "0/0", "no manifest"),
            (
                "e1-a3",
                "base",
                1,
                "check",
                "refused",
                False,
                0,
                "0/0",
                "symlink in the arm: prompt.txt",
            ),
        ]
        assert [r.arm_id for r in rows].count("e1-a1") == 1
        assert target.built == ["base", "base-repeat", "e1-control", "e1-a4"]
        assert sorted({arm for arm, _, _ in target.ran}) == [
            "base",
            "base-repeat",
            "e1-a4",
            "e1-control",
        ]
        assert sorted(p.name for p in (run / "variants").iterdir()) == [
            "base",
            "base-repeat",
            "e1-a4",
            "e1-control",
        ]

    async def test_given_only_refused_arms_when_the_epoch_ends_then_no_control_is_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        target = SpyTarget(climb)
        await run_climb(climb, run, script=[[OUTSIDE]], target=target)
        assert [r.arm_id for r in FileLedger(run).rows()] == [
            "base",
            "base-repeat",
            "e1-proposer",
            "e1-a1",
            "base",
        ]
        assert target.built == ["base", "base-repeat"]

    async def test_given_an_arm_changing_two_files_when_one_is_allowed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        two = ScriptedArm(
            append={"prompt.txt": "Cite sources."}, write={"extra.txt": "x"}, manifest=NOTE
        )
        climb = make_climb(tmp_path, max_epochs=1)
        wide = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"include": ("*.txt",)})}
        )
        await run_climb(wide, run, script=[[two]])
        assert [(r.status, r.reason) for r in in_epoch(FileLedger(run).rows(), 1)] == [
            ("refused", "2 files changed; the surface allows 1")
        ]


class TestCrashAndTimeout:
    async def test_given_a_case_that_crashes_and_one_that_hangs_when_run_then_the_climb_goes_on(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        faults = [
            FakeFault(kind="crash", case="c2", arm="e1-a1"),
            FakeFault(kind="hang", case="c3", arm="e1-a2"),
        ]
        terminal = await run_climb(make_climb(tmp_path, case_timeout_s=0.25), run, faults=faults)
        ledger = FileLedger(run)
        assert (terminal.kind, terminal.winner_id) == ("reported", "e2-a1")
        assert [
            (c.key, c.status, c.error) for c in ledger.case_results() if c.status != "scored"
        ] == [
            (("e1-a1", "c2", 0), "crashed", "RuntimeError: fake target crashed on c2"),
            (("e1-a2", "c3", 0), "timeout", "no result within 0.25s"),
        ]
        assert summary([r for r in ledger.rows() if r.epoch == 1 and r.stage == "full"]) == [
            ("e1-control", "base", 1, "full", "scored", False, 3, "1/8", ""),
            ("e1-a1", "base", 1, "full", "crashed", False, 3, "3/6", "crashed on c2#0"),
            ("e1-a2", "base", 1, "full", "timeout", False, 3, "2/5", "timed out on c3#0"),
        ]
        assert summary([r for r in ledger.rows() if r.epoch == 2 and r.stage == "full"]) == [
            ("e2-control", "base", 2, "full", "scored", False, 3, "1/8", ""),
            ("e2-a1", "base", 2, "full", "scored", True, 3, "3/8", ""),
        ]

    async def test_given_an_arm_the_target_cannot_build_when_run_then_it_is_one_crashed_row(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        empty = ScriptedArm(write={"prompt.txt": ""}, manifest=NOTE)
        terminal = await run_climb(make_climb(tmp_path, max_epochs=1), run, script=[[empty, CITES]])
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a2")
        assert summary([r for r in FileLedger(run).rows() if r.arm_id == "e1-a1"]) == [
            (
                "e1-a1",
                "base",
                1,
                "build",
                "crashed",
                False,
                0,
                "0/0",
                "TargetError: arm e1-a1 leaves the harness with no instructions",
            ),
        ]

    async def test_given_a_base_arm_that_crashes_when_run_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        proposer = SpyProposer()
        terminal = await run_climb(
            make_climb(tmp_path),
            run,
            faults=[FakeFault(kind="crash", case="c3")],
            proposer=proposer,
        )
        assert terminal == Terminal(
            kind="failed",
            reason="BaselineFailed: the base arm was not scored on every case: "
            "base crashed, base-repeat crashed",
        )
        assert [(r.arm_id, r.status) for r in FileLedger(run).rows()] == [
            ("base", "crashed"),
            ("base-repeat", "crashed"),
        ]
        assert proposer.epochs == []


class TestSpikeGate:
    async def test_given_an_arm_below_the_spike_gate_when_run_then_it_stops_at_the_spike_stage(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1, spike_gate=0.5)
        target = SpyTarget(climb)
        await run_climb(climb, run, script=[[appends("Be polite."), CITES]], target=target)
        assert summary([r for r in in_epoch(FileLedger(run).rows(), 1)]) == [
            (
                "e1-a1",
                "base",
                1,
                "spike",
                "gated",
                False,
                1,
                "1/3",
                "spike-run reward 0.3333333333333333 is below the gate 0.5",
            ),
            ("e1-control", "base", 1, "full", "scored", False, 3, "1/8", ""),
            ("e1-a2", "base", 1, "full", "scored", True, 3, "4/8", ""),
        ]
        assert [key for key in target.ran if key[0] == "e1-a1"] == [("e1-a1", "c1", 0)]

    async def test_given_an_arm_failing_a_hard_gate_when_run_then_its_reward_does_not_save_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        rewrite = ScriptedArm(write={"prompt.txt": "Cite sources.\nBe concise.\n"}, manifest=NOTE)
        terminal = await run_climb(make_climb(tmp_path, max_epochs=1), run, script=[[rewrite]])
        assert terminal.winner_id is None
        assert summary([r for r in FileLedger(run).rows() if r.arm_id == "e1-a1"]) == [
            ("e1-a1", "base", 1, "spike", "gated", False, 1, "2/3", "hard gate failed: c1:answers"),
        ]


class TestSpikeGateOverTheBase:
    """On the spike case the base passes one criterion of three; "Be polite." changes
    nothing there and citing sources adds one."""

    async def test_given_an_arm_level_with_the_base_when_it_must_beat_it_then_it_is_gated(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"spike_gate_over_incumbent": True, "control": False}
        )
        target = SpyTarget(climb)
        await run_climb(climb, run, script=[[appends("Be polite."), CITES]], target=target)
        assert summary([r for r in in_epoch(FileLedger(run).rows(), 1)]) == [
            (
                "e1-a1",
                "base",
                1,
                "spike",
                "gated",
                False,
                1,
                "1/3",
                "not over the base: spike-run reward 0.3333 against the base's 0.3333 on "
                "the same cases",
            ),
            ("e1-a2", "base", 1, "full", "scored", True, 3, "4/8", ""),
        ]
        assert [key for key in target.ran if key[0] == "e1-a1"] == [("e1-a1", "c1", 0)]

    async def test_given_an_arm_that_passes_and_names_another_when_run_then_both_go_on(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={
                "spike_gate_over_incumbent": True,
                "control": False,
                "spike_carries": {"a2": ("a1", "a3")},
            }
        )
        script = [[appends("Be polite."), CITES, appends("Be kind.")]]
        await run_climb(climb, run, script=script)
        ledger = FileLedger(run)
        assert summary([r for r in in_epoch(ledger.rows(), 1)]) == [
            ("e1-a1", "base", 1, "full", "scored", False, 3, "1/8", ""),
            ("e1-a2", "base", 1, "full", "scored", True, 3, "4/8", ""),
            ("e1-a3", "base", 1, "full", "scored", False, 3, "1/8", ""),
        ]
        carried = [(e["arm"], e["with"]) for e in ledger.events() if e["event"] == "spike_carried"]
        assert carried == [("e1-a1", "e1-a2"), ("e1-a3", "e1-a2")]

    async def test_given_a_carrier_that_is_gated_itself_when_run_then_it_carries_nothing(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={
                "spike_gate_over_incumbent": True,
                "control": False,
                "spike_carries": {"a1": ("a2",)},
            }
        )
        await run_climb(climb, run, script=[[appends("Be polite."), appends("Be kind.")]])
        rows = in_epoch(FileLedger(run).rows(), 1)
        assert [(r.arm_id, r.stage, r.status) for r in rows] == [
            ("e1-a1", "spike", "gated"),
            ("e1-a2", "spike", "gated"),
        ]

    async def test_given_a_named_arm_that_fails_a_hard_gate_when_run_then_it_is_not_carried(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={
                "spike_gate_over_incumbent": True,
                "control": False,
                "spike_carries": {"a2": ("a1",)},
            }
        )
        rewrite = ScriptedArm(write={"prompt.txt": "Be concise.\n"}, manifest=NOTE)
        await run_climb(climb, run, script=[[rewrite, CITES]])
        rows = in_epoch(FileLedger(run).rows(), 1)
        assert [(r.arm_id, r.stage, r.status, r.reason) for r in rows] == [
            ("e1-a1", "spike", "gated", "hard gate failed: c1:answers"),
            ("e1-a2", "full", "scored", ""),
        ]


class TestComparisonSlot:
    async def test_given_the_best_arm_in_a_comparison_slot_when_run_then_the_other_arm_wins(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"comparison_slots": ("a2",), "control": False}
        )
        both = ScriptedArm(
            append={"prompt.txt": "Always cite sources.\nBe concise.\n"}, manifest=NOTE
        )
        await run_climb(climb, run, script=[[CONCISE, both]])
        ledger = FileLedger(run)
        (selection,) = ledger.load_state().selections
        # The epoch selects e1-a1; conciseness is not scored on the held-out case, so the
        # held-out set does not confirm it and the climb ends with no winner.
        assert selection.winner_id == "e1-a1"
        assert [(s.arm_id, s.note) for s in selection.standings] == [
            ("e1-a1", ""),
            ("e1-a2", "comparison only: never selected"),
        ]
        found = rewards(ledger.rows())
        assert (found["e1-a1"], found["e1-a2"]) == (0.3333, 0.7222)


class OverrunTarget(SpyTarget):
    """A target whose one named cell reports a cost far above what was reserved for it."""

    def __init__(self, climb: Climb, *, on: CellKey, cost_usd: float) -> None:
        super().__init__(climb)
        self._on = on
        self._cost_usd = cost_usd

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        outcome = await super().run_case(variant, case, limits)
        if (variant.arm_id, case.case_id, case.trial) == self._on:
            return outcome.model_copy(update={"cost_usd": self._cost_usd})
        return outcome


class TestSpendCap:
    async def test_given_expired_wall_time_when_baseline_starts_then_rows_and_terminal_name_it(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        ledger = FileLedger(tmp_path / "run")
        now = 0.0
        gate = BudgetGuard(
            cap_usd=1.0, cell_estimate_usd=CELL_USD, max_wall_s=1.0, clock=lambda: now
        )
        machine = ClimbMachine(
            climb=climb,
            target=FakeTarget(climb.surface),
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=FakeProposer(SCRIPT),
            strategy=strategy_for(climb),
            ledger=ledger,
            sandbox=DirSandbox(),
            gate=gate,
            meter=METER,
        )
        now = 2.0
        reason = "the wall-time bound (max_wall_s) was reached during the baseline stage"
        assert await machine.run() == Terminal(kind="stopped", reason=reason)
        assert [(r.arm_id, r.status, r.cells, r.reason) for r in ledger.rows()] == [
            ("base", "stopped", 0, reason),
            ("base-repeat", "stopped", 0, reason),
        ]
        assert gate.spent_usd == 0.0

    async def test_given_a_cap_that_runs_out_in_epoch_one_when_run_then_the_climb_stops_under_it(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=0.12)
        target = SpyTarget(climb)
        terminal = await run_climb(climb, run, target=target)
        ledger = FileLedger(run)
        spent = sum(c.cost_usd for c in ledger.case_results())
        assert terminal == Terminal(
            kind="stopped", reason="the spend cap was reached during the full run"
        )
        assert spent == pytest.approx(0.110)
        assert spent <= climb.budget.cap_usd
        assert len(target.ran) == len(ledger.case_results()) == 10
        cut = "the spend cap was reached during the full run"
        assert summary(ledger.rows()) == [
            *BASELINE,
            *EPOCH_1_REFUSED,
            ("e1-control", "base", 1, "full", "stopped", False, 2, "1/5", cut),
            ("e1-a1", "base", 1, "full", "stopped", False, 1, "2/3", cut),
            ("e1-a2", "base", 1, "full", "stopped", False, 1, "2/3", cut),
        ]

    async def test_given_a_cap_that_runs_out_after_a_kept_epoch_when_run_then_no_winner_is_named(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, cap_usd=0.20)
        terminal = await run_climb(climb, tmp_path / "run")
        assert terminal == Terminal(
            kind="stopped",
            reason="the spend cap was reached during the full run",
            winner_id=None,
            leader_id="e1-a1",
        )

    async def test_given_a_cap_that_runs_out_in_the_held_out_set_when_run_then_no_winner_is_named(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, cap_usd=0.25)
        terminal = await run_climb(climb, tmp_path / "run")
        assert terminal == Terminal(
            kind="stopped",
            reason="the spend cap was reached during the finalise stage",
            winner_id=None,
            leader_id="e2-a1",
        )

    async def test_given_a_cell_costing_more_than_reserved_when_run_then_the_climb_is_stopped(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=0.05)
        target = OverrunTarget(climb, on=("base", "c2", 0), cost_usd=0.2)
        proposer = SpyProposer()
        terminal = await run_climb(climb, run, target=target, proposer=proposer)
        ledger = FileLedger(run)
        reason = "the spend cap was passed during the baseline stage: spent 0.2120 of 0.0500 USD"
        assert terminal == Terminal(kind="stopped", reason=reason)
        assert target.ran == [("base", "c1", 0), ("base", "c2", 0)]
        assert [
            (c.case_id, round(c.cost_usd, 6), c.over_ceiling) for c in ledger.case_results()
        ] == [
            ("c1", 0.011, False),
            ("c2", 0.201, True),
        ]
        assert [(r.arm_id, r.status, r.cells, r.reason) for r in ledger.rows()] == [
            ("base", "stopped", 2, reason),
            ("base-repeat", "stopped", 0, reason),
        ]
        assert proposer.epochs == []

    async def test_given_the_last_cell_of_a_climb_passing_the_cap_when_run_then_it_still_stops(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=0.07, max_epochs=1)
        target = OverrunTarget(climb, on=("base-repeat", "c3", 0), cost_usd=0.2)
        terminal = await run_climb(climb, run, target=target, script=[])
        ledger = FileLedger(run)
        reason = "the spend cap was passed during the baseline stage: spent 0.2560 of 0.0700 USD"
        assert terminal == Terminal(kind="stopped", reason=reason)
        assert len(ledger.case_results()) == 6
        assert [(r.arm_id, r.status, r.cells) for r in ledger.rows()] == [
            ("base", "stopped", 3),
            ("base-repeat", "stopped", 3),
        ]

    async def test_given_a_cap_below_the_baseline_when_run_then_no_arm_is_ever_proposed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        proposer = SpyProposer()
        climb = make_climb(tmp_path, cap_usd=0.04)
        terminal = await run_climb(climb, run, proposer=proposer)
        ledger = FileLedger(run)
        assert terminal == Terminal(
            kind="stopped", reason="the spend cap was reached during the baseline stage"
        )
        assert sum(c.cost_usd for c in ledger.case_results()) == pytest.approx(0.033)
        assert [(r.arm_id, r.status, r.cells) for r in ledger.rows()] == [
            ("base", "stopped", 3),
            ("base-repeat", "stopped", 0),
        ]
        assert proposer.epochs == []


class TestKillAndResume:
    @pytest.mark.parametrize("kill_after", [2, 7, 12, 17, 22])
    async def test_given_a_climb_killed_mid_run_when_run_again_then_finished_cells_are_not_rerun(
        self, tmp_path: Path, kill_after: int
    ) -> None:
        climb = make_climb(tmp_path, concurrency=2)
        reference = FileLedger(tmp_path / "reference")
        await run_climb(climb, reference.root)

        run = tmp_path / "run"
        ledger = FileLedger(run)
        proposer = SpyProposer()
        with pytest.raises(Killed):
            await run_climb(
                climb, run, target=SpyTarget(climb, kill_after=kill_after), proposer=proposer
            )
        finished = {c.key for c in ledger.case_results()}
        assert ledger.load_state().terminal is None
        assert 0 < len(finished) <= kill_after

        resumed = SpyTarget(climb)
        terminal = await run_climb(climb, run, target=resumed, proposer=proposer)

        assert finished & set(resumed.ran) == set()
        assert len(resumed.ran) == 23 - len(finished)
        assert proposer.epochs == [1, 2]
        assert terminal == reference.load_state().terminal
        assert ledger.rows() == reference.rows()
        assert ledger.load_state() == reference.load_state()
        assert sorted(ledger.case_results(), key=lambda c: c.key) == sorted(
            reference.case_results(), key=lambda c: c.key
        )


class PreflightTarget(SpyTarget):
    """A target with its own check of the built base arm, which fails with ``problem``."""

    def __init__(self, climb: Climb, problem: str | None) -> None:
        super().__init__(climb)
        self._problem = problem
        self.checked: list[str] = []

    async def preflight(self, variant: Variant) -> None:
        self.checked.append(variant.arm_id)
        if self._problem:
            raise TargetError(self._problem, usage=())


class TestPreflight:
    """A target may check its settings and its readers on the built base, before any cell."""

    async def test_given_a_preflight_that_fails_when_run_then_no_cell_is_run_or_charged(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        target = PreflightTarget(climb, "the model refuses reasoning_effort")
        terminal = await run_climb(climb, run, target=target)
        assert terminal == Terminal(
            kind="failed",
            reason=(
                "BaselineFailed: the target's check of the base arm failed before any cell: "
                "the model refuses reasoning_effort"
            ),
        )
        assert (target.checked, target.ran, FileLedger(run).case_results()) == (["base"], [], [])

    async def test_given_a_preflight_that_passes_when_run_then_it_is_called_once_and_runs_on(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1)
        target = PreflightTarget(climb, None)
        terminal = await run_climb(climb, tmp_path / "run", script=[[CITES]], target=target)
        assert (terminal.kind, target.checked) == ("reported", ["base"])


class TestQuarantine:
    """A defective case leaves a frozen set by declaration, with a reason, never mid-race."""

    async def test_given_a_quarantined_case_when_run_then_it_is_never_staged(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"quarantine": {"c3": "its answer is in the prompt; no tool is needed"}}
        )
        target = SpyTarget(climb)
        await run_climb(climb, run, script=[[CITES]], target=target)
        assert {case for _, case, _ in target.ran} == {"c1", "c2", "h1"}
        assert {r.case_id for r in FileLedger(run).case_results()} == {"c1", "c2", "h1"}

    async def test_given_a_quarantine_when_declared_then_the_case_set_hash_is_new(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        held = climb.model_copy(update={"quarantine": {"c3": "a defect"}})
        assert climb.case_set_hash("b") == "b"
        assert held.case_set_hash("b") not in ("b", climb.case_set_hash("b"))
        assert held.case_set_hash("b") == held.model_copy().case_set_hash("b")

    async def test_given_a_running_climb_when_a_case_is_quarantined_then_the_run_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        held = climb.model_copy(update={"quarantine": {"c3": "a defect"}})
        with pytest.raises(ClimbDrift, match="quarantine"):
            await run_climb(held, run, target=SpyTarget(held))

    async def test_given_a_quarantine_of_an_unknown_case_when_run_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"quarantine": {"c9": "a defect"}})
        with pytest.raises(ClimbRefused, match="quarantines a case the benchmark has not: c9"):
            await run_climb(climb, tmp_path / "run")


class TestDeclare:
    async def test_given_a_run_directory_when_resumed_with_a_changed_climb_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        ledger = FileLedger(run)
        before = (ledger.load_state(), ledger.rows(), ledger.case_results())
        target = SpyTarget(climb)
        with pytest.raises(ClimbDrift, match=r"climb\.json: budget$"):
            await run_climb(make_climb(tmp_path, cap_usd=100.0), run, target=target)
        assert (ledger.load_state(), ledger.rows(), ledger.case_results()) == before
        assert target.ran == []

    async def test_given_a_surface_file_changed_after_start_when_resumed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        ledger = FileLedger(run)
        before = (ledger.load_state(), ledger.rows(), ledger.case_results())
        (Path(climb.surface.root) / "prompt.txt").write_text("Answer briefly.\n", "utf-8")
        target = SpyTarget(climb)
        with pytest.raises(ClimbDrift, match="the base's surface changed since the climb began"):
            await run_climb(climb, run, target=target)
        assert (ledger.load_state(), ledger.rows(), ledger.case_results()) == before
        assert target.ran == []

    async def test_given_a_new_climb_when_run_then_the_base_fingerprint_is_its_surface_hash(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.engine.checks import surface_hash

        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        await run_climb(climb, run)
        ledger = FileLedger(run)
        base_hash = ledger.load_state().base_hash
        assert base_hash == surface_hash(climb.surface)
        assert ledger.load_arm("base").fingerprint == base_hash
        assert base_hash != arm_fingerprint(None, ())
        other = make_climb(tmp_path / "other", max_epochs=1)
        (Path(other.surface.root) / "prompt.txt").write_text("Answer briefly.\n", "utf-8")
        assert surface_hash(other.surface) != base_hash

    async def test_given_a_run_directory_from_before_the_base_hash_when_resumed_then_it_runs(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        ledger = FileLedger(run)
        ledger.save_state(ledger.load_state().model_copy(update={"base_hash": None}))
        arm = ledger.load_arm("base")
        ledger.save_arm(arm.model_copy(update={"fingerprint": arm_fingerprint(None, ())}))
        terminal = await run_climb(climb, run)
        assert terminal.kind == "reported"
        assert ledger.load_state().base_hash is None
        assert {r.fingerprint for r in ledger.rows() if r.arm_id == "base"} == {
            arm_fingerprint(None, ())
        }

    async def test_given_an_edited_climb_file_when_resumed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        with pytest.raises(Killed):
            await run_climb(climb, run, target=SpyTarget(climb, kill_after=4))
        stored = json.loads((run / "climb.json").read_text())
        stored["budget"]["cap_usd"] = 100.0
        (run / "climb.json").write_text(json.dumps(stored))
        with pytest.raises(ClimbDrift, match="was edited after the climb was declared"):
            await run_climb(make_climb(tmp_path, cap_usd=100.0), run)

    async def test_given_a_surface_the_target_does_not_expose_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        other = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"include": ("**/*",)})}
        )
        with pytest.raises(ClimbRefused, match="not the surface the target exposes"):
            await run_climb(other, tmp_path / "run", target=SpyTarget(climb))
        assert (tmp_path / "run").exists() is False

    async def test_given_a_case_the_benchmark_lacks_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"case_ids": ("c1", "nope")})
        with pytest.raises(ClimbRefused, match="no case named: nope"):
            await run_climb(climb, tmp_path / "run")
        assert (tmp_path / "run").exists() is False

    async def test_given_chosen_case_ids_when_the_climb_runs_then_only_those_cases_are_scored(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"case_ids": ("c1", "c2")})
        await run_climb(climb, run, script=[[CITES]])
        assert sorted({c.case_id for c in FileLedger(run).case_results()}) == ["c1", "c2"]


class TestUnconfirmedWinner:
    """A winner no held-out case could confirm ends ``reported`` with a reason that says so,
    and is never released."""

    async def test_given_case_ids_keeping_no_held_out_case_when_an_arm_wins_then_it_is_unconfirmed(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"case_ids": ("c1", "c2")})
        terminal = await run_climb(climb, run, script=[[CITES]])
        assert terminal == Terminal(kind="reported", reason=UNCONFIRMED, winner_id="e1-a1")
        assert FileLedger(run).load_state().held_out == {}
        with pytest.raises(DecisionRefused, match="not confirmed on a held-out set"):
            release_basis(run)

    async def test_given_a_held_out_case_when_an_arm_wins_then_the_reason_is_unchanged(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1)
        terminal = await run_climb(climb, run, script=[[CITES]])
        assert terminal == Terminal(kind="reported", reason=CONFIRMED, winner_id="e1-a1")


class TamperingProposer(SpyProposer):
    """A proposer that reaches outside its working copy and edits the benchmark."""

    def __init__(self, climb: Climb) -> None:
        super().__init__()
        self._cases = cases_path(climb)

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        with self._cases.open("a") as handle:
            handle.write("# an easier benchmark\n")
        return await super().propose(workcopy, brief, n)


class SwappedJudgeBenchmark(FakeBenchmark):
    """A benchmark whose judge model is swapped once it has scored ``swap_after`` cells: the
    cases and the rubric stay the same, only who marks them changes."""

    def __init__(self, path: Path, *, swap_after: int) -> None:
        super().__init__(path)
        self._swap_after = swap_after
        self._scored = 0

    async def score(self, case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore:
        score = await super().score(case, outcome, limits)
        self._scored += 1
        if self._scored == self._swap_after:
            self._judge_model = "another-judge"
        return score


class TestFrozenEvaluation:
    async def test_given_a_benchmark_changed_after_declare_when_a_stage_starts_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        target = SpyTarget(climb)
        terminal = await run_climb(climb, run, target=target, proposer=TamperingProposer(climb))
        assert terminal == Terminal(
            kind="failed",
            reason="EvaluationDrift: the benchmark changed since the climb was declared",
        )
        assert sorted({arm for arm, _, _ in target.ran}) == ["base", "base-repeat"]
        assert target.built == ["base", "base-repeat", "e1-control", "e1-a1", "e1-a2"]
        left = "the climb failed before this arm was staged: EvaluationDrift"
        assert summary(FileLedger(run).rows()) == [
            *BASELINE,
            *EPOCH_1_REFUSED,
            ("e1-control", "base", 1, "build", "abandoned", False, 0, "0/0", left),
            ("e1-a1", "base", 1, "build", "abandoned", False, 0, "0/0", left),
            ("e1-a2", "base", 1, "build", "abandoned", False, 0, "0/0", left),
        ]

    async def test_given_a_judge_changed_after_declare_when_a_stage_starts_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        target = SpyTarget(climb)
        benchmark = SwappedJudgeBenchmark(cases_path(climb), swap_after=6)
        terminal = await run_climb(climb, run, target=target, benchmark=benchmark)
        assert terminal == Terminal(
            kind="failed",
            reason="EvaluationDrift: the scorer changed since the climb was declared",
        )
        assert sorted({arm for arm, _, _ in target.ran}) == ["base", "base-repeat"]
        assert FileLedger(run).load_climb().benchmark_hash == benchmark.content_hash()

    async def test_given_a_pinned_hash_that_is_not_the_benchmarks_when_run_then_the_climb_fails(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"benchmark_hash": "0" * 64})
        target = SpyTarget(climb)
        terminal = await run_climb(climb, tmp_path / "run", target=target)
        assert (terminal.kind, target.ran) == ("failed", [])

    async def test_given_a_proposer_when_it_is_called_then_its_copy_holds_only_surface_and_ledger(
        self, tmp_path: Path
    ) -> None:
        proposer = SpyProposer()
        await run_climb(make_climb(tmp_path, max_epochs=1), tmp_path / "run", proposer=proposer)
        assert proposer.seen == [
            [
                "arms/a1/tree/prompt.txt",
                "arms/a2/tree/prompt.txt",
                "arms/a3/tree/prompt.txt",
                "arms/a4/tree/prompt.txt",
                *sorted(
                    f"feedback/{arm}__{case}__t0.md" for arm in BASE_ARMS for case in ALL_CASES
                ),
                "ledger/cases.jsonl",
                "ledger/ledger.jsonl",
            ]
        ]


class TestOneTerminal:
    async def test_given_a_finished_climb_when_run_again_then_no_second_terminal_is_written(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        first = await run_climb(climb, run)
        ledger = FileLedger(run)
        rows = ledger.rows()
        target, proposer = SpyTarget(climb), SpyProposer()
        second = await run_climb(climb, run, target=target, proposer=proposer)
        assert second == first
        assert terminal_events(ledger) == ["reported"]
        assert (target.built, target.ran, proposer.epochs) == ([], [], [])
        assert ledger.rows() == rows

    @pytest.mark.parametrize(
        ("cap_usd", "faults", "kind"),
        [
            (0.12, [], "stopped"),
            (1.0, [FakeFault(kind="crash", case="c3")], "failed"),
        ],
    )
    async def test_given_a_stopped_or_failed_climb_when_run_again_then_its_terminal_stands(
        self, tmp_path: Path, cap_usd: float, faults: list[FakeFault], kind: str
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, cap_usd=cap_usd)
        first = await run_climb(climb, run, faults=faults)
        second = await run_climb(climb, run)
        assert (first.kind, second) == (kind, first)
        assert terminal_events(FileLedger(run)) == [kind]


class TestPause:
    async def test_given_a_limit_of_one_new_cell_when_run_then_it_pauses_with_no_terminal(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        target = SpyTarget(climb)
        proposer = SpyProposer()
        with pytest.raises(ClimbPaused, match="paused during the baseline stage"):
            await run_climb(climb, run, target=target, proposer=proposer, max_new_cells=1)
        ledger = FileLedger(run)
        assert target.ran == [("base", "c1", 0)]
        assert [r.key for r in ledger.case_results()] == [("base", "c1", 0)]
        assert ledger.rows() == []
        assert ledger.load_state().terminal is None
        assert terminal_events(ledger) == []
        assert proposer.epochs == []

    async def test_given_a_limit_that_ends_with_the_baseline_when_run_then_no_proposer_is_called(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path)
        proposer = SpyProposer()
        with pytest.raises(ClimbPaused, match="paused before the epoch 1 proposer call"):
            await run_climb(climb, run, proposer=proposer, max_new_cells=6)
        ledger = FileLedger(run)
        assert summary(ledger.rows()) == BASELINE
        assert ledger.load_state().noise_reading == 0.0
        assert ledger.load_state().terminal is None
        assert proposer.epochs == []

    async def test_given_a_paused_climb_when_resumed_then_the_ledger_is_an_unpaused_runs(
        self, tmp_path: Path
    ) -> None:
        paused, straight = tmp_path / "paused", tmp_path / "straight"
        climb = make_climb(tmp_path)
        target = SpyTarget(climb)
        with pytest.raises(ClimbPaused):
            await run_climb(climb, paused, target=target, max_new_cells=4)
        with pytest.raises(ClimbPaused):
            await run_climb(climb, paused, target=target, max_new_cells=2)
        terminal = await run_climb(climb, paused, target=target)
        assert terminal == await run_climb(climb, straight)
        assert len(target.ran) == len(set(target.ran)) == len(FileLedger(straight).case_results())
        assert FileLedger(paused).rows() == FileLedger(straight).rows()


class TestProposerRow:
    async def test_given_a_epoch_when_the_proposer_returns_then_its_call_is_one_ledger_row(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        await run_climb(make_climb(tmp_path, max_epochs=1), run)
        rows = [r for r in FileLedger(run).rows() if r.kind == "proposer"]
        assert rows == [
            LedgerRow(
                arm_id="e1-proposer",
                parent_id="base",
                kind="proposer",
                epoch=1,
                stage="propose",
                status="proposed",
                changes="4 arm(s) proposed",
                fingerprint="",
            )
        ]

    async def test_given_a_session_file_when_the_proposer_returns_then_it_is_kept_by_each_arm(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"

        class Talkative(SpyProposer):
            async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
                result = await super().propose(workcopy, brief, n)
                (workcopy / "session.jsonl").write_text('{"said": "hello"}\n', "utf-8")
                return result.model_copy(
                    update={"session_path": str(workcopy / "session.jsonl"), "cost_usd": 0.01}
                )

        await run_climb(make_climb(tmp_path, max_epochs=1), run, proposer=Talkative())
        kept = sorted(p.relative_to(run).as_posix() for p in run.rglob("session.jsonl"))
        assert kept == [
            "arms/e1-a1/session.jsonl",
            "arms/e1-a2/session.jsonl",
            "arms/e1-a3/session.jsonl",
            "arms/e1-a4/session.jsonl",
            "proposals/epoch-1/session.jsonl",
        ]
        assert (run / "arms/e1-a1/session.jsonl").read_text("utf-8") == '{"said": "hello"}\n'
        (row,) = [r for r in FileLedger(run).rows() if r.kind == "proposer"]
        assert (row.cost_usd, row.status) == (0.01, "proposed")


class TestSingleBaseline:
    """`noise_reading: none`: the base arm is scored once and nothing can be selected."""

    async def test_given_no_noise_reading_when_the_climb_runs_then_the_base_is_scored_once(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"noise_reading": "none"})
        target = SpyTarget(climb)
        await run_climb(climb, run, target=target)
        ledger = FileLedger(run)
        assert [r.arm_id for r in ledger.rows() if r.stage == "baseline"] == ["base"]
        assert sorted({arm for arm, _, _ in target.ran if arm.startswith("base")}) == ["base"]
        assert ledger.load_state().noise_reading is None

    async def test_given_no_noise_reading_when_an_arm_leads_then_no_arm_is_selected(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"noise_reading": "none"})
        terminal = await run_climb(climb, run)
        ledger = FileLedger(run)
        rows = ledger.rows()
        assert terminal == Terminal(
            kind="reported",
            reason="the noise reading was not measured, so no arm could be selected",
        )
        assert rewards(rows)["e1-a1"] == 0.5
        assert [r.arm_id for r in rows if r.selected] == []
        (selection,) = ledger.load_state().selections
        assert (selection.winner_id, selection.noise_reading) == (None, None)
        assert selection.reason == (
            "the noise reading was not measured (the base arm was scored once), so no lead "
            "over base can be told from noise and no arm is selected"
        )
        assert ledger.load_state().incumbent_id == "base"


class TestEpochWithoutAControl:
    async def test_given_control_off_when_a_epoch_runs_then_no_control_arm_is_built_or_run(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"control": False})
        target = SpyTarget(climb)
        await run_climb(climb, run, target=target)
        rows = FileLedger(run).rows()
        assert [r.arm_id for r in rows if r.kind == "control"] == []
        assert [arm for arm in target.built if "control" in arm] == []
        assert sorted({arm for arm, _, _ in target.ran}) == [
            "base",
            "base-repeat",
            "e1-a1",
            "e1-a2",
        ]


class _MetadataBenchmark(FakeBenchmark):
    """The fake benchmark with metadata on its cases."""

    def __init__(self, path: Path, metadata: Mapping[str, Mapping[str, JsonValue]]) -> None:
        super().__init__(path)
        self._metadata = metadata

    def cases(self, split: Split) -> tuple[Case, ...]:
        return tuple(
            c.model_copy(update={"metadata": dict(self._metadata.get(c.id, {}))})
            for c in super().cases(split)
        )


class TestSplitBy:
    """The held-out set is checked against the search cases before anything is declared."""

    ENTITIES: ClassVar[dict[str, dict[str, JsonValue]]] = {
        "c1": {"entity": "acme"},
        "c2": {"entity": "birch"},
        "c3": {"entity": "cedar"},
        "h1": {"entity": "acme"},
    }

    async def test_given_a_held_out_case_sharing_an_entity_when_run_then_nothing_is_declared(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path).model_copy(update={"split_by": SplitBy(disjoint=("entity",))})
        benchmark = _MetadataBenchmark(cases_path(climb), self.ENTITIES)
        with pytest.raises(ClimbRefused, match=r"entity 'acme' is in both .*: c1 and h1"):
            await run_climb(climb, run, benchmark=benchmark)
        assert not (run / "climb.json").exists()

    async def test_given_the_leaking_case_quarantined_when_run_then_the_climb_runs(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"split_by": SplitBy(disjoint=("entity",)), "quarantine": {"c1": "leaks"}}
        )
        benchmark = _MetadataBenchmark(cases_path(climb), self.ENTITIES)
        terminal = await run_climb(climb, tmp_path / "run", script=[[CITES]], benchmark=benchmark)
        assert terminal.kind == "reported"

    async def test_given_a_synthetic_held_out_case_when_run_undeclared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        benchmark = _MetadataBenchmark(cases_path(climb), {"h1": {"origin": "synthetic"}})
        with pytest.raises(ClimbRefused, match="held-out case h1 is synthetic"):
            await run_climb(climb, tmp_path / "run", benchmark=benchmark)


class TestThresholdsInTheClimb:
    async def test_given_goal_both_when_a_bar_is_missed_on_the_held_out_set_then_no_winner(
        self, tmp_path: Path
    ) -> None:
        bar = Threshold(metric="criterion:concise", op=">=", value=1.0)
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"thresholds": (bar,), "win_rule": "both"}
        )
        both = appends("Be concise and show your steps.")
        terminal = await run_climb(climb, tmp_path / "run", script=[[both]])
        assert terminal == Terminal(
            kind="reported",
            reason=(
                "e1-a1 cleared the noise reading and its held-out cells miss a threshold: "
                "criterion:concise not measured >= 1.0000, so it is not the winner"
            ),
        )

    async def test_given_goal_both_when_every_bar_holds_on_held_out_then_the_winner_stands(
        self, tmp_path: Path
    ) -> None:
        bar = Threshold(metric="criterion:cites", op=">=", value=1.0, hard=True)
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={"thresholds": (bar,), "win_rule": "both"}
        )
        terminal = await run_climb(climb, tmp_path / "run", script=[[CITES]])
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a1")


class TestSlicesInTheWorkingCopy:
    async def test_given_slice_by_when_proposed_then_the_working_copy_holds_slices(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path, max_epochs=1).model_copy(
            update={
                "failure_routing": FailureRouting(
                    slice_by=("family",), levers={"cites": "wording", "steps": "structure"}
                )
            }
        )
        meta: dict[str, dict[str, JsonValue]] = {
            "c1": {"family": "terms"},
            "c2": {"family": "dates"},
            "c3": {"family": "dates"},
        }
        proposer = SpyProposer(script=[[CITES]])
        await run_climb(
            climb,
            tmp_path / "run",
            proposer=proposer,
            benchmark=_MetadataBenchmark(cases_path(climb), meta),
        )
        assert "feedback/slices.md" in proposer.seen[0]


class ReadingProposer(SpyProposer):
    """Keeps what ``feedback/slots.md`` said at each call, or None when it was not there."""

    def __init__(self, script: list[list[ScriptedArm]]) -> None:
        super().__init__(script)
        self.slots: list[str | None] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        path = workcopy / "feedback" / "slots.md"
        self.slots.append(path.read_text("utf-8") if path.is_file() else None)
        return await super().propose(workcopy, brief, n)


class TestSlotsFromSlices:
    async def test_given_slots_from_slices_when_proposed_then_each_slot_aims_at_one_slice(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(
            slice_by=("family",), levers={"cites": "wording"}, slots_from="slices"
        )
        climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=3).model_copy(
            update={"failure_routing": routing}
        )
        meta: dict[str, dict[str, JsonValue]] = {
            "c1": {"family": "terms"},
            "c2": {"family": "dates"},
            "c3": {"family": "dates"},
        }
        proposer = ReadingProposer([[CITES]])
        await run_climb(
            climb,
            tmp_path / "run",
            proposer=proposer,
            benchmark=_MetadataBenchmark(cases_path(climb), meta),
        )
        assert proposer.slots[0] == (
            "# One slice of the misses per slot\n"
            "\n"
            "Each slot aims its arm at one slice, largest first. Every arm is still scored on "
            "every case.\n"
            "\n"
            "- a1: family = dates: 2 of 2 cases failed (67% of the misses): c2, c3. "
            "Levers: wording\n"
            "- a2: family = terms: 1 of 1 cases failed (33% of the misses): c1. "
            "Levers: wording\n"
            "- a3: no slice left; aim it where the evidence points\n"
        )

    async def test_given_slices_without_slots_from_when_proposed_then_no_slot_is_aimed(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(slice_by=("family",))
        climb = make_climb(tmp_path, max_epochs=1).model_copy(update={"failure_routing": routing})
        meta: dict[str, dict[str, JsonValue]] = {"c2": {"family": "dates"}}
        proposer = ReadingProposer([[CITES]])
        await run_climb(
            climb,
            tmp_path / "run",
            proposer=proposer,
            benchmark=_MetadataBenchmark(cases_path(climb), meta),
        )
        assert proposer.slots == [None]


class _NamingStrategy:
    """The race, except that each epoch names its last scored candidate the incumbent."""

    def __init__(self, inner: SearchStrategy) -> None:
        self._inner = inner

    def plan(self, pool: Pool, epoch: int) -> EpochPlan:
        return self._inner.plan(pool, epoch)

    def select(
        self, pool: Pool, attempts: Sequence[Attempt], noise_reading: float | None
    ) -> Selection:
        selection = self._inner.select(pool, attempts, noise_reading)
        named = [a.arm_id for a in attempts if pool.arm(a.arm_id).kind == "candidate"]
        return selection.model_copy(update={"incumbent_id": named[-1]})


class TestStrategyNamesTheIncumbent:
    async def test_given_a_strategy_naming_an_incumbent_when_epochs_run_then_the_next_starts_there(
        self, tmp_path: Path
    ) -> None:
        run = tmp_path / "run"
        climb = make_climb(tmp_path, max_epochs=2)
        machine = ClimbMachine(
            climb=climb,
            target=FakeTarget(climb.surface),
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=FakeProposer(SCRIPT),
            strategy=_NamingStrategy(strategy_for(climb)),
            ledger=FileLedger(run),
            sandbox=DirSandbox(),
            gate=BudgetGuard(cap_usd=1.0, cell_estimate_usd=CELL_USD),
            meter=METER,
        )
        await machine.run()
        state = FileLedger(run).load_state()
        assert [(p.epoch, p.parent_id) for p in state.proposals] == [(1, "base"), (2, "e1-a2")]
        assert [(s.winner_id, s.incumbent_id) for s in state.selections] == [
            ("e1-a1", "e1-a2"),
            ("e2-a1", "e2-a1"),
        ]
        assert state.incumbent_id == "e2-a1"
