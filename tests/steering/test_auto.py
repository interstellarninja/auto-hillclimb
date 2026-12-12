"""Auto steering on fakes: a driver chains climbs toward a goal (A-1), escalates at a named hold
(A-3), and is held by the steering, not by its own good behaviour: the goal's budget, the
template's evaluation, the baseline, the holds, the halt flag and the spend window. A goal is
a replay of ``drive.jsonl``; a driver call is reserved and settled at the choke point."""

from __future__ import annotations

import contextlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.drivers.scripted import ScriptedDriver, load_script
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.proposers.fake import create as fake_proposer
from auto_hillclimb.adapters.targets.fake import FAKE_MODEL
from auto_hillclimb.core.auto import (
    AutoGoal,
    ClimbSummary,
    DriveEntry,
    DriverStep,
    DriverTurn,
    DriverView,
    GoalEnd,
)
from auto_hillclimb.core.errors import ClimbDrift, ClimbRefused
from auto_hillclimb.core.types import (
    BASE_ARM_ID,
    BASE_REPEAT_ARM_ID,
    Climb,
    ReservationEntry,
    Terminal,
    UsageRow,
    WidenedFrom,
)
from auto_hillclimb.services.decisions import DecisionRefused, OwnerRecord
from auto_hillclimb.services.goals import GoalRecord, goal_dir
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.standing import SpendWindow, clear_halt, halt, set_window
from auto_hillclimb.steering.auto import AutoResult, render_goal, run_auto
from auto_hillclimb.steering.interactive import decide, release
from auto_hillclimb.steering.workflow import run_workflow
from tests.support import (
    CITES,
    CONCISE,
    METER,
    STEPS,
    Killed,
    SpyTarget,
    cases_path,
    clock,
    make_climb,
)

T0 = datetime(2026, 12, 9, 12, tzinfo=UTC)
GOAL_ID = "goal"
C1, C2, C3 = "goal-c1", "goal-c2", "goal-c3"

DEFAULT_SCRIPT: tuple[tuple[ScriptedArm, ...], ...] = ((CITES, CONCISE), (STEPS,))


def _now() -> datetime:
    return T0


def climb_step(**given: object) -> DriverStep:
    return DriverStep.model_validate({"kind": "climb", "template": "prompt", **given})


def hold_step(hold: str, subject: str) -> DriverStep:
    return DriverStep(kind="hold", hold=hold, subject=subject)


STOP = DriverStep(kind="stop", reason="done")


class FakeDriver:
    """Answers its steps in order, records every view, and can report a cost or raise."""

    def __init__(
        self,
        steps: Sequence[DriverStep],
        *,
        cost_usd: float | None = 0.0,
        usage: Sequence[UsageRow] = (),
        fail_at: int | None = None,
        kill_at: int | None = None,
    ) -> None:
        self._steps = list(steps)
        self._cost = cost_usd
        self._usage = tuple(usage)
        self._fail_at = fail_at
        self._kill_at = kill_at
        self.views: list[DriverView] = []

    async def step(self, view: DriverView) -> DriverTurn:
        self.views.append(view)
        if view.step == self._kill_at:
            raise Killed
        if view.step == self._fail_at:
            raise RuntimeError("the model said nothing")
        step = self._steps[view.step - 1] if view.step <= len(self._steps) else STOP
        return DriverTurn(step=step, cost_usd=self._cost, usage=self._usage)


class ClimbRunner:
    """Runs a climb on the fakes, as `api/auto.py` does with the real adapters."""

    def __init__(self, *, kill_after: int | None = None) -> None:
        self.kill_after = kill_after
        self.ran: list[str] = []

    async def __call__(self, climb: Climb, run_dir: Path) -> Terminal:
        self.ran.append(climb.id)
        epochs = climb.proposer_options.get("epochs")
        proposer = fake_proposer(climb, METER) if epochs else FakeProposer(DEFAULT_SCRIPT)
        target = SpyTarget(climb, kill_after=self.kill_after)
        self.kill_after = None
        return await run_workflow(
            climb,
            run_dir=run_dir,
            target=target,
            benchmark=FakeBenchmark(cases_path(climb)),
            proposer=proposer,
            meter=METER,
            clock=clock,
        )


def template(tmp: Path, **given: object) -> Climb:
    made = make_climb(tmp / "world", max_epochs=1)
    return made.model_copy(update=given) if given else made


def goal(**given: object) -> AutoGoal:
    body: dict[str, object] = {
        "id": GOAL_ID,
        "goal": "raise the pass rate",
        "cap_usd": 5.0,
        "max_steps": 8,
        "templates": {"prompt": "climb.yaml"},
    }
    body.update(given)
    return AutoGoal.model_validate(body)


async def pursue(
    tmp: Path,
    driver: object,
    *,
    the_goal: AutoGoal | None = None,
    templates: dict[str, Climb] | None = None,
    runner: ClimbRunner | None = None,
) -> AutoResult:
    return await run_auto(
        the_goal or goal(),
        templates or {"prompt": template(tmp)},
        driver,  # type: ignore[arg-type]
        runner or ClimbRunner(),
        runs_root=tmp / "runs",
        meter=METER,
        now=_now,
    )


def entries(tmp: Path) -> list[DriveEntry]:
    return GoalRecord(goal_dir(tmp / "runs", GOAL_ID)).entries()


def statuses(tmp: Path) -> list[tuple[int, str, str | None]]:
    return [(e.step, e.status, e.climb_id) for e in entries(tmp)]


def reasons(tmp: Path) -> list[str]:
    return [e.reason for e in entries(tmp)]


def prompt_of(tmp: Path, climb_id: str, arm_id: str) -> str:
    ledger = FileLedger(tmp / "runs" / climb_id)
    return (ledger.variant_dir(arm_id) / "prompt.txt").read_text("utf-8")


class TestDelegatedGoal:
    """A-1: the driver runs climbs until the goal or the budget, each from the incumbent."""

    async def test_given_a_chain_when_pursued_then_each_climb_starts_from_the_last_incumbent(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), climb_step(source_climb=C1), STOP])
        result = await pursue(tmp_path, driver)
        assert result.end == GoalEnd(
            kind="done", reason="done", at=T0.isoformat(), steps=3, climbs=(C1, C2)
        )
        assert statuses(tmp_path) == [(1, "started", C1), (2, "started", C2), (3, "done", None)]
        c1_winner = FileLedger(tmp_path / "runs" / C1).load_state().terminal
        assert c1_winner is not None and c1_winner.winner_id == "e1-a1"
        surface = goal_dir(tmp_path / "runs", GOAL_ID) / "surfaces" / C2
        assert (surface / "prompt.txt").read_text("utf-8") == prompt_of(tmp_path, C1, "e1-a1")
        c2 = FileLedger(tmp_path / "runs" / C2).load_climb()
        assert c2.surface.root == str(surface.resolve())

    async def test_given_climbs_when_the_driver_is_shown_them_then_it_sees_no_held_out_result(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), STOP])
        await pursue(tmp_path, driver)
        view = driver.views[1]
        state = FileLedger(tmp_path / "runs" / C1).load_state()
        spent = round(sum(c.cost_usd for c in FileLedger(tmp_path / "runs" / C1).case_results()), 6)
        lead = next(s.lead for s in state.selections[0].standings if s.arm_id == "e1-a1")
        assert view.climbs == (
            ClimbSummary(
                id=C1,
                template="prompt",
                status="reported",
                winner_id="e1-a1",
                epochs=1,
                kept_lead=lead,
                spent_usd=spent,
                cap_usd=1.0,
            ),
        )
        assert (view.committed_usd, view.left_usd, view.step) == (1.0, 4.0, 2)
        assert "held" not in view.model_dump_json()

    async def test_given_every_climb_when_its_ledger_is_read_then_the_baseline_ran_first(
        self, tmp_path: Path
    ) -> None:
        await pursue(tmp_path, FakeDriver([climb_step(), climb_step(source_climb=C1)]))
        for climb_id in (C1, C2):
            ledger = FileLedger(tmp_path / "runs" / climb_id)
            arms = [r.arm_id for r in ledger.case_results()]
            assert arms[:6] == [BASE_ARM_ID] * 3 + [BASE_REPEAT_ARM_ID] * 3
            assert ledger.load_state().noise_reading is not None

    async def test_given_allowed_overrides_when_a_climb_starts_then_only_those_differ(
        self, tmp_path: Path
    ) -> None:
        epochs = [[{"append": {"prompt.txt": "Show your steps."}}]]
        step = climb_step(
            overrides={
                "topology": "archive",
                "arms_per_epoch": 1,
                "max_epochs": 2,
                "proposer_options": {"epochs": epochs},
            }
        )
        await pursue(tmp_path, FakeDriver([step]))
        declared = FileLedger(tmp_path / "runs" / C1).load_climb()
        base = template(tmp_path)
        expected = base.model_copy(
            update={
                "id": C1,
                "topology": "archive",
                "arms_per_epoch": 1,
                "budget": base.budget.model_copy(update={"max_epochs": 2}),
                "proposer_options": {"epochs": epochs},
                "benchmark_hash": declared.benchmark_hash,
                "scorer_hash": declared.scorer_hash,
            }
        )
        assert declared == expected

    async def test_given_a_line_when_asked_for_then_it_runs_one_arm_and_no_control(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver(
            [
                climb_step(overrides={"topology": "line", "arms_per_epoch": 2}),
                climb_step(overrides={"topology": "line"}),
            ]
        )
        await pursue(tmp_path, driver)
        assert [s for _, s, _ in statuses(tmp_path)] == ["refused", "started", "done"]
        assert reasons(tmp_path)[0] == (
            "the overrides make no valid climb: a line runs one arm an epoch and no control: "
            "declare arms_per_epoch: 1 and control: false"
        )
        declared = FileLedger(tmp_path / "runs" / C1).load_climb()
        assert (declared.topology, declared.arms_per_epoch, declared.control) == (
            "line",
            1,
            False,
        )


class TestTheDriverCannot:
    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("benchmark", "other"),
            ("benchmark_options", {"path": "/elsewhere.yaml"}),
            ("case_ids", ["c1"]),
            ("quarantine", {"c2": "too hard"}),
            ("reward_id", "other"),
            ("thresholds", []),
            ("split_by", None),
            ("verifier", "rule"),
            ("noise_reading", "none"),
            ("control", False),
            ("budget", {"cap_usd": 100.0}),
            ("cap_usd", 100.0),
            ("surface", {"root": "/elsewhere"}),
            ("goal", "both"),
            ("min_effect", 0.0),
            ("route", "red"),
            ("floor", {}),
            ("harness", {}),
            ("scope", {}),
        ],
    )
    async def test_given_an_override_outside_the_list_when_judged_then_it_is_refused(
        self, tmp_path: Path, key: str, value: object
    ) -> None:
        result = await pursue(tmp_path, FakeDriver([climb_step(overrides={key: value})]))
        assert statuses(tmp_path) == [(1, "refused", None), (2, "done", None)]
        assert reasons(tmp_path)[0] == (
            "a driver may set only arms_per_epoch, max_epochs, proposer_options, topology; not "
            f"{key}: the evaluation, the budget and the baseline are the template's"
        )
        assert sorted(p.name for p in (tmp_path / "runs").iterdir()) == ["goals"]
        assert result.end is not None and result.end.climbs == ()

    async def test_given_caps_past_the_goal_budget_when_a_climb_is_asked_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), climb_step()])
        await pursue(tmp_path, driver, the_goal=goal(cap_usd=1.5))
        assert statuses(tmp_path) == [
            (1, "started", C1),
            (2, "refused", None),
            (3, "done", None),
        ]
        assert reasons(tmp_path)[1] == (
            "its cap of 1.0000 USD is more than the goal has left (0.5000 of 1.5000)"
        )

    async def test_given_a_changed_goal_when_resumed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        await pursue(tmp_path, FakeDriver([STOP]), the_goal=goal(cap_usd=1.5))
        with pytest.raises(ClimbDrift, match=r"cap_usd changed"):
            await pursue(tmp_path, FakeDriver([STOP]), the_goal=goal(cap_usd=50.0))

    async def test_given_a_changed_template_when_resumed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        await pursue(tmp_path, FakeDriver([STOP]))
        changed = {"prompt": template(tmp_path, min_effect=0.0)}
        with pytest.raises(ClimbDrift, match=r"template prompt changed"):
            await pursue(tmp_path, FakeDriver([STOP]), templates=changed)

    @pytest.mark.parametrize(
        ("given", "message"),
        [
            ({"noise_reading": "none"}, "declare noise_reading: repeat"),
            ({"control": False}, "declare control: true"),
        ],
    )
    async def test_given_a_template_that_skips_the_baseline_when_loaded_then_it_is_refused(
        self, tmp_path: Path, given: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=message):
            await pursue(
                tmp_path, FakeDriver([STOP]), templates={"prompt": template(tmp_path, **given)}
            )
        assert not (tmp_path / "runs").exists()

    async def test_given_a_halt_when_a_goal_starts_then_no_driver_call_is_made(
        self, tmp_path: Path
    ) -> None:
        halt(tmp_path / "runs", "spend review", at=T0.isoformat())
        driver = FakeDriver([climb_step()])
        result = await pursue(tmp_path, driver)
        assert (result.end, driver.views, statuses(tmp_path)) == (None, [], [])
        assert result.paused.startswith("halted before the next driver call: ")

    async def test_given_a_halt_set_during_a_climb_when_it_ends_then_the_next_call_waits(
        self, tmp_path: Path
    ) -> None:
        runner = ClimbRunner()

        async def then_halt(climb: Climb, run_dir: Path) -> Terminal:
            terminal = await runner(climb, run_dir)
            halt(tmp_path / "runs", "stop after this one", at=T0.isoformat())
            return terminal

        driver = FakeDriver([climb_step(), climb_step(source_climb=C1)])
        result = await pursue(tmp_path, driver, runner=then_halt)  # type: ignore[arg-type]
        assert (result.end, [v.step for v in driver.views]) == (None, [1])
        assert clear_halt(tmp_path / "runs")
        resumed = await pursue(tmp_path, FakeDriver([climb_step(), climb_step(source_climb=C1)]))
        assert resumed.end is not None and resumed.end.climbs == (C1, C2)

    async def test_given_a_halt_when_an_unfinished_climb_would_resume_then_it_waits(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(Killed):
            await pursue(tmp_path, FakeDriver([climb_step()]), runner=ClimbRunner(kill_after=2))
        halt(tmp_path / "runs", "spend review", at=T0.isoformat())
        runner = ClimbRunner()
        result = await pursue(tmp_path, FakeDriver([climb_step()]), runner=runner)
        assert (result.end, runner.ran) == (None, [])
        assert result.paused.startswith(f"halted before climb {C1}: ")

    async def test_given_a_spend_window_when_a_climb_would_pass_it_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        set_window(tmp_path / "runs", SpendWindow(usd=1.05, days=7))
        await pursue(tmp_path, FakeDriver([climb_step(), climb_step()]))
        assert [s for _, s, _ in statuses(tmp_path)] == ["started", "refused", "done"]
        assert reasons(tmp_path)[1].startswith(f"the spend window of {tmp_path / 'runs'} allows ")

    async def test_given_a_hold_name_it_made_up_when_judged_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([hold_step("approve", C1), hold_step("public", "push the branch")])
        await pursue(tmp_path, driver)
        assert reasons(tmp_path)[:2] == [
            "no hold named 'approve'",
            "a hold's subject is an id or a reference, not text",
        ]

    async def test_given_a_simulated_owner_when_it_answers_a_hold_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        await pursue(tmp_path, FakeDriver([hold_step("public", "pull-request:42")]))
        folder = goal_dir(tmp_path / "runs", GOAL_ID)
        (ask,) = OwnerRecord(folder).pending()
        with pytest.raises(DecisionRefused, match="only a person may answer"):
            decide(folder, ask.id, "approve", now=T0, by="simulated:bot")
        assert OwnerRecord(folder).decisions() == []


class TestGates:
    """A-3: the driver stops and hands a decision to a person."""

    async def test_given_an_issue_pick_when_asked_then_the_goal_waits_for_a_person(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([hold_step("issue_pick", "issue#12"), climb_step()])
        result = await pursue(tmp_path, driver)
        folder = goal_dir(tmp_path / "runs", GOAL_ID)
        (ask,) = OwnerRecord(folder).pending()
        assert (ask.kind, ask.subject, ask.person_only, ask.batch) == (
            "hold",
            "issue_pick:issue#12",
            True,
            "hold-1",
        )
        assert ask.summary == (
            "goal goal, step 1: the driver asks a person to approve climbing on issue issue#12; "
            "the loop never acts on it itself, and the goal waits until a person answers"
        )
        assert (result.end, result.pending, len(driver.views)) == (None, [(folder, ask)], 1)
        again = FakeDriver([hold_step("issue_pick", "issue#12"), climb_step()])
        assert (await pursue(tmp_path, again)).end is None
        assert again.views == []
        decide(folder, ask.id, "refuse", "not this sprint", now=T0)
        resumed = FakeDriver([hold_step("issue_pick", "issue#12"), STOP])
        ended = await pursue(tmp_path, resumed)
        assert [v.step for v in resumed.views] == [2]
        assert [g.answer for g in resumed.views[0].holds] == ["refuse"]
        assert ended.end is not None and ended.end.kind == "done"

    async def test_given_a_promotion_of_an_unconfirmed_climb_when_asked_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([hold_step("release", C1), hold_step("release", "other-climb")])
        await pursue(tmp_path, driver)
        assert reasons(tmp_path)[:2] == [
            f"{C1} is not a climb of this goal",
            "other-climb is not a climb of this goal",
        ]


class TestDriverSpend:
    """Invariant 3: a driver call reserves through the choke point and is charged."""

    async def test_given_a_driver_that_costs_when_the_budget_runs_out_then_the_goal_ends(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(template="none")] * 9, cost_usd=0.3)
        result = await pursue(tmp_path, driver, the_goal=goal(cap_usd=1.0, driver_estimate_usd=0.3))
        assert result.end == GoalEnd(
            kind="budget",
            reason="the goal's budget cannot cover the next driver call",
            at=T0.isoformat(),
            steps=3,
        )
        assert [e.cost_usd for e in entries(tmp_path)] == [0.3, 0.3, 0.3]
        journal = GoalRecord(goal_dir(tmp_path / "runs", GOAL_ID)).reservations()
        assert [(e.event, e.key[1]) for e in journal] == [
            ("open", "step-1"),
            ("close", "step-1"),
            ("open", "step-2"),
            ("close", "step-2"),
            ("open", "step-3"),
            ("close", "step-3"),
        ]

    async def test_given_driver_spend_when_a_climb_is_asked_then_both_count_against_the_budget(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), climb_step()], cost_usd=0.3)
        await pursue(tmp_path, driver, the_goal=goal(cap_usd=2.0, driver_estimate_usd=0.3))
        assert reasons(tmp_path)[1] == (
            "its cap of 1.0000 USD is more than the goal has left (0.4000 of 2.0000)"
        )

    async def test_given_usage_and_no_cost_when_settled_then_the_meter_prices_it(
        self, tmp_path: Path
    ) -> None:
        usage = [UsageRow(model=FAKE_MODEL, input_tokens=100_000, output_tokens=50_000)]
        await pursue(tmp_path, FakeDriver([STOP], cost_usd=None, usage=usage))
        assert [e.cost_usd for e in entries(tmp_path)] == [0.2]

    async def test_given_an_unpriced_model_when_settled_then_it_is_charged_its_reservation(
        self, tmp_path: Path
    ) -> None:
        usage = [UsageRow(model="no-such-model", input_tokens=10)]
        await pursue(
            tmp_path,
            FakeDriver([STOP], cost_usd=None, usage=usage),
            the_goal=goal(driver_estimate_usd=0.25),
        )
        (entry,) = entries(tmp_path)
        assert (entry.cost_usd, entry.status) == (0.25, "done")
        assert entry.reason.endswith("so it is charged what was reserved")

    async def test_given_a_driver_that_raises_when_called_then_it_is_charged_and_the_goal_fails(
        self, tmp_path: Path
    ) -> None:
        result = await pursue(
            tmp_path, FakeDriver([], fail_at=1), the_goal=goal(driver_estimate_usd=0.25)
        )
        assert result.end is not None
        assert (result.end.kind, result.end.reason) == (
            "failed",
            "RuntimeError: the model said nothing",
        )
        assert [e.cost_usd for e in entries(tmp_path)] == [0.25]

    async def test_given_a_call_lost_in_flight_when_resumed_then_it_is_charged_and_asked_again(
        self, tmp_path: Path
    ) -> None:
        the_goal = goal(cap_usd=1.0, driver_estimate_usd=0.4)
        with pytest.raises(Killed):
            await pursue(tmp_path, FakeDriver([STOP], kill_at=1), the_goal=the_goal)
        driver = FakeDriver([STOP], cost_usd=0.4)
        result = await pursue(tmp_path, driver, the_goal=the_goal)
        journal = GoalRecord(goal_dir(tmp_path / "runs", GOAL_ID)).reservations()
        assert journal == [
            ReservationEntry(event="open", key=("driver", "step-1", 0), amount=0.4),
            ReservationEntry(event="lost", key=("driver", "step-1", 0), amount=0.4),
            ReservationEntry(event="open", key=("driver", "step-1", 0), amount=0.4),
            ReservationEntry(event="close", key=("driver", "step-1", 0), amount=0.4),
        ]
        assert ([v.driver_spent_usd for v in driver.views], result.end is not None) == (
            [0.4],
            True,
        )


class TestReplay:
    """Invariant 6: a recorded step is never asked for again; an interrupted goal writes the
    same files as one run straight through."""

    STEPS = (climb_step(), climb_step(source_climb=C1), climb_step(source_climb=C2), STOP)

    @staticmethod
    def _files(tmp: Path) -> dict[str, str]:
        runs = tmp / "runs"
        out = {
            "drive.jsonl": (goal_dir(runs, GOAL_ID) / "drive.jsonl").read_text("utf-8"),
            "end.json": (goal_dir(runs, GOAL_ID) / "end.json").read_text("utf-8"),
        }
        for climb_id in (C1, C2, C3):
            for name in ("ledger.jsonl", "climb.json"):
                out[f"{climb_id}/{name}"] = (
                    (runs / climb_id / name).read_text("utf-8").replace(str(tmp), "<tmp>")
                )
        return out

    async def test_given_an_interrupted_goal_when_resumed_then_it_writes_the_same_files(
        self, tmp_path: Path
    ) -> None:
        straight, broken = tmp_path / "straight", tmp_path / "broken"
        for folder in (straight, broken):
            folder.mkdir()
        await pursue(straight, FakeDriver(self.STEPS))
        asked: list[int] = []
        runs = [
            (FakeDriver(self.STEPS), ClimbRunner(kill_after=4)),  # killed inside climb 1
            (FakeDriver(self.STEPS, kill_at=3), ClimbRunner()),  # killed inside driver call 3
            (FakeDriver(self.STEPS), ClimbRunner()),
        ]
        for driver, runner in runs:
            with contextlib.suppress(Killed):
                await pursue(broken, driver, runner=runner)
            asked += [v.step for v in driver.views]
        # Step 3 died in flight, before its answer was recorded: it is the one asked again.
        assert asked == [1, 2, 3, 3, 4]
        assert self._files(broken) == self._files(straight)

    async def test_given_an_ended_goal_when_run_again_then_the_driver_is_not_called(
        self, tmp_path: Path
    ) -> None:
        first = await pursue(tmp_path, FakeDriver([STOP]))
        again = FakeDriver([climb_step()])
        second = await pursue(tmp_path, again)
        assert (second.end, again.views) == (first.end, [])


class TestEndToEnd:
    async def test_given_a_scripted_driver_when_it_pursues_a_goal_then_a_person_ends_it(
        self, tmp_path: Path
    ) -> None:
        script = tmp_path / "driver.yaml"
        epochs = [
            [
                {
                    "append": {"prompt.txt": "Show your steps."},
                    "manifest": {"changes": "Ask for steps", "provenance": "a test"},
                }
            ]
        ]
        script.write_text(
            yaml.safe_dump(
                {
                    "name": "steady",
                    "steps": [
                        {"kind": "climb", "template": "prompt"},
                        {
                            "kind": "climb",
                            "template": "prompt",
                            "source_climb": C1,
                            "overrides": {
                                "arms_per_epoch": 1,
                                "proposer_options": {"epochs": epochs},
                            },
                        },
                        {"kind": "hold", "hold": "release", "subject": C2},
                        {"kind": "stop", "reason": "promoted"},
                    ],
                }
            ),
            "utf-8",
        )
        driver = ScriptedDriver(load_script(script))
        paused = await pursue(tmp_path, driver)
        run = tmp_path / "runs" / C2
        (ask,) = OwnerRecord(run).pending()
        assert (paused.end, paused.pending, ask.kind, ask.person_only) == (
            None,
            [(run, ask)],
            "release",
            True,
        )
        assert paused.paused == (
            f"step 3: the release hold waits for a person (ask {ask.id} in {run})"
        )
        assert release(run, now=T0).status == "asked"
        with pytest.raises(DecisionRefused, match="only a person may answer"):
            decide(run, ask.id, "approve", now=T0, by="simulated:steady")
        decide(run, ask.id, "approve", now=T0)
        written = release(run, now=T0)
        assert written.status == "written" and written.patch is not None
        assert written.patch.read_text("utf-8").count("+Show your steps.") == 1
        ended = await pursue(tmp_path, ScriptedDriver(load_script(script)))
        assert ended.end == GoalEnd(
            kind="done", reason="promoted", at=T0.isoformat(), steps=4, climbs=(C1, C2)
        )
        assert render_goal(tmp_path / "runs", GOAL_ID) == (
            "goal goal\n"
            f"  step 1: climb from prompt: started {C1} (reported, winner e1-a1)\n"
            f"  step 2: climb from prompt after {C1}: started {C2} (reported, winner e1-a1)\n"
            f"  step 3: hold release {C2}: asked ask {ask.id}\n"
            "  step 4: stop: done\n"
            "ended: done: promoted\n"
        )

    async def test_given_steps_run_out_when_the_driver_keeps_going_then_the_goal_ends(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(template="none")] * 5)
        result = await pursue(tmp_path, driver, the_goal=goal(max_steps=2))
        assert result.end is not None
        assert (result.end.kind, result.end.reason, len(driver.views)) == (
            "steps",
            "the goal allows 2 driver answers",
            2,
        )


class TestWidenStep:
    """A widen step (``source_climb`` with the ``case_ids`` override) is the one way a driver
    changes the cases: an earlier climb's winner, run on every case or more cases than it
    was, as an ordinary climb that names its source."""

    NARROW = ("c1", "c2")

    def narrowed(self, tmp: Path) -> dict[str, Climb]:
        return {"prompt": template(tmp, case_ids=self.NARROW)}

    @staticmethod
    def widen(cases: object = ()) -> DriverStep:
        return climb_step(source_climb=C1, overrides={"case_ids": list(cases)})  # type: ignore[call-overload]

    async def test_given_a_narrowed_winner_when_widened_then_it_runs_on_every_case(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), self.widen(), STOP])
        result = await pursue(tmp_path, driver, templates=self.narrowed(tmp_path))
        assert result.end is not None and result.end.climbs == (C1, C2)
        c1 = FileLedger(tmp_path / "runs" / C1)
        assert c1.load_state().terminal.winner_id == "e1-a1"  # type: ignore[union-attr]
        c2 = FileLedger(tmp_path / "runs" / C2).load_climb()
        surface = goal_dir(tmp_path / "runs", GOAL_ID) / "surfaces" / C2
        assert (c2.case_ids, c2.widened_from, c2.surface.root) == (
            (),
            WidenedFrom(climb=C1, arm_id="e1-a1", case_ids=self.NARROW),
            str(surface.resolve()),
        )
        assert (surface / "prompt.txt").read_text("utf-8") == prompt_of(tmp_path, C1, "e1-a1")
        cells = FileLedger(tmp_path / "runs" / C2).case_results()
        assert [c.arm_id for c in cells][:6] == [BASE_ARM_ID] * 3 + [BASE_REPEAT_ARM_ID] * 3
        assert sorted({c.case_id for c in cells}) == ["c1", "c2", "c3", "h1"]
        assert [(c.id, c.source_climb, c.case_ids) for c in driver.views[2].climbs] == [
            (C1, None, self.NARROW),
            (C2, C1, ()),
        ]
        assert (
            render_goal(tmp_path / "runs", GOAL_ID)
            .splitlines()[2]
            .startswith(f"  step 2: climb from prompt widening {C1}: started {C2} (")
        )

    async def test_given_a_declared_wider_set_when_widened_then_it_runs_those_cases(
        self, tmp_path: Path
    ) -> None:
        driver = FakeDriver([climb_step(), self.widen(["c1", "c2", "c3"]), STOP])
        await pursue(tmp_path, driver, templates=self.narrowed(tmp_path))
        c2 = FileLedger(tmp_path / "runs" / C2)
        assert c2.load_climb().case_ids == ("c1", "c2", "c3")
        assert sorted({c.case_id for c in c2.case_results()}) == ["c1", "c2", "c3"]

    @pytest.mark.parametrize(
        ("cases", "reason"),
        [
            (
                ["c1", "c2"],
                f"a widen step runs every case or more than the 2 of {C1}: case_ids must hold "
                "all of them and more",
            ),
            (
                ["c3", "h1"],
                f"a widen step runs every case or more than the 2 of {C1}: case_ids must hold "
                "all of them and more",
            ),
            ("c3", "the overrides make no valid climb: case_ids: a list of case ids"),
        ],
    )
    async def test_given_cases_no_wider_when_widened_then_it_is_refused(
        self, tmp_path: Path, cases: object, reason: str
    ) -> None:
        step = climb_step(source_climb=C1, overrides={"case_ids": cases})
        await pursue(tmp_path, FakeDriver([climb_step(), step]), templates=self.narrowed(tmp_path))
        assert statuses(tmp_path) == [(1, "started", C1), (2, "refused", None), (3, "done", None)]
        assert reasons(tmp_path)[1] == reason
        assert not (tmp_path / "runs" / C2).exists()

    async def test_given_a_source_on_every_case_when_widened_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        await pursue(tmp_path, FakeDriver([climb_step(), self.widen()]))
        assert reasons(tmp_path)[1] == f"{C1} runs every case already: there is nothing to widen"

    async def test_given_an_interrupted_widen_step_when_resumed_then_it_writes_the_same_files(
        self, tmp_path: Path
    ) -> None:
        steps = [climb_step(), self.widen(), STOP]
        straight, broken = tmp_path / "straight", tmp_path / "broken"
        for folder in (straight, broken):
            folder.mkdir()
        await pursue(straight, FakeDriver(steps), templates=self.narrowed(straight))
        for driver, runner in [
            (FakeDriver(steps, kill_at=2), ClimbRunner()),  # killed before step 2 is recorded
            (FakeDriver(steps), ClimbRunner(kill_after=4)),  # killed inside the widened climb
            (FakeDriver(steps), ClimbRunner()),
        ]:
            with contextlib.suppress(Killed):
                await pursue(broken, driver, templates=self.narrowed(broken), runner=runner)

        def files(tmp: Path) -> list[str]:
            runs = tmp / "runs"
            return [
                (goal_dir(runs, GOAL_ID) / "drive.jsonl").read_text("utf-8"),
                *(
                    (runs / C2 / name).read_text("utf-8").replace(str(tmp), "<tmp>")
                    for name in ("climb.json", "ledger.jsonl")
                ),
            ]

        assert files(broken) == files(straight)
