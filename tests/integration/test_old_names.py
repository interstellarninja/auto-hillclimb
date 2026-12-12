"""Files written before a rename, kept as they were written (``golden/old-names``), still load,
keep the hash they were recorded with, and replay to their recorded verdict.

    run/          a fake climb's run directory (climb.json, state.json, cells, ledger,
                  outcomes, the applied messages)
    thread-run/   a thread-suite climb's run directory
    decl/         declarations written with the old keys, and each one's fingerprint
    goal/         an auto goal (goal.yaml, the driver's script) and its folder
    race/         an arms race's directory
    episodes/     traces with episode roles, and the case set imported from them
    cases/        a thread case file and an attacks cell
    round/        the fake climb's declaration as it was before the round was renamed the epoch
    spike/        declarations and a ledger row from before the cheap stage was the spike run
    release/      the fake climb's promote ask, its answer, its promotion/ folder and event,
                  written before the promotion was the release
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.benchmarks.thread_suite import ThreadSuiteBenchmark
from auto_hillclimb.adapters.common.brief import render_brief
from auto_hillclimb.adapters.drivers.scripted import load_script
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import compose_benchmark, load_climb
from auto_hillclimb.core.arms_race import ArmsRace
from auto_hillclimb.core.auto import AutoGoal, DriverStep
from auto_hillclimb.core.decisions import Ask, Message, OwnerRule, parse_message
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.legacy import EVENT, upgrade
from auto_hillclimb.core.reward import get_reward
from auto_hillclimb.core.splits import assign_splits
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import (
    CaseResult,
    Climb,
    LateOutcome,
    LedgerRow,
    Limits,
    ProposerBrief,
    RunOutcome,
    SplitBy,
)
from auto_hillclimb.engine.checks import scorer_identity
from auto_hillclimb.services.arms_race import ArmsRaceRecord
from auto_hillclimb.services.decisions import OwnerRecord
from auto_hillclimb.services.goals import GoalRecord
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.traces import TraceSetManifest, import_traces
from auto_hillclimb.steering.replay import replay_run

GOLDEN = Path(__file__).parent / "golden" / "old-names"
LIMITS = Limits(timeout_s=5.0)
FINGERPRINTS: dict[str, str] = json.loads((GOLDEN / "decl" / "fingerprints.json").read_text())


def _copy(name: str, tmp_path: Path) -> Path:
    return Path(shutil.copytree(GOLDEN / name, tmp_path / name))


class TestOldRunDirectory:
    @pytest.mark.parametrize("name", ["run", "thread-run"])
    def test_given_an_old_run_directory_when_resumed_then_its_declaration_is_not_refused(
        self, name: str, tmp_path: Path
    ) -> None:
        ledger = FileLedger(_copy(name, tmp_path))
        stored = ledger.load_climb()
        assert stored.fingerprint() == FINGERPRINTS[f"{name}/climb.json"]
        assert stored.fingerprint() == ledger.load_state().climb_fingerprint
        again = Climb.model_validate(stored.model_dump(mode="json"))
        assert ledger.declare(again, benchmark_hash="", scorer_hash="") == stored

    @pytest.mark.parametrize("name", ["run", "thread-run"])
    def test_given_an_old_run_directory_when_replayed_then_its_verdict_holds(
        self, name: str, tmp_path: Path
    ) -> None:
        run_dir = _copy(name, tmp_path)
        replay = replay_run(run_dir)
        assert (replay.reproduces_record, replay.changed) == (True, False)

    def test_given_an_old_state_when_read_then_the_noise_reading_carries_its_new_name(
        self,
    ) -> None:
        raw = json.loads((GOLDEN / "thread-run" / "state.json").read_text("utf-8"))
        state = FileLedger(GOLDEN / "thread-run").load_state()
        assert [state.noise_reading, [s.noise_reading for s in state.selections]] == [
            raw["noise_floor"],
            [s["noise_floor"] for s in raw["selections"]],
        ]

    def test_given_old_cells_and_outcomes_when_read_then_each_loads(self) -> None:
        ledger = FileLedger(GOLDEN / "run")
        assert len(ledger.case_results()) == 46
        assert [(o.reward, o.cleared) for o in ledger.outcomes()] == [(0.0, False), (1.0, True)]

    def test_given_an_old_admitted_file_when_read_and_appended_then_it_is_used(
        self, tmp_path: Path
    ) -> None:
        record = OwnerRecord(_copy("run", tmp_path))
        (first,) = record.admissions()
        record.admit(first.model_copy(update={"message_id": "m2"}))
        assert [a.message_id for a in record.admissions()] == ["m1", "m2"]
        assert not (record.root / "admissions.jsonl").exists()


class TestOldDeclarations:
    @pytest.mark.parametrize("name", ["thread.yaml", "environments.yaml"])
    def test_given_a_declaration_with_old_keys_when_read_then_its_fingerprint_holds(
        self, name: str
    ) -> None:
        raw = yaml.safe_load((GOLDEN / "decl" / name).read_text("utf-8"))
        assert Climb.model_validate(raw).fingerprint() == FINGERPRINTS[name]

    def test_given_old_keys_and_values_when_read_then_they_carry_the_new_names(self) -> None:
        thread = Climb.model_validate(yaml.safe_load((GOLDEN / "decl" / "thread.yaml").read_text()))
        run = FileLedger(GOLDEN / "run")
        assert [
            thread.win_rule,
            thread.spike_gate_over_incumbent,
            run.load_climb().win_rule,
            run.load_state().incumbent_id,
        ] == ["both", True, "beat_incumbent", "r2-a1"]

    def test_given_an_old_benchmark_name_when_read_then_it_is_env_spec(self) -> None:
        raw = yaml.safe_load((GOLDEN / "decl" / "environments.yaml").read_text())
        climb = Climb.model_validate(raw)
        assert (climb.benchmark, climb.benchmark_options["solved_at"]) == ("env_spec", 1.0)
        assert "pass_at" not in climb.benchmark_options

    def test_given_old_path_criteria_when_read_then_they_are_pattern_criteria(self) -> None:
        thread = Climb.model_validate(yaml.safe_load((GOLDEN / "decl" / "thread.yaml").read_text()))
        routing = thread.failure_routing
        cells = FileLedger(GOLDEN / "thread-run").case_results()
        assert routing is not None
        assert (thread.thresholds[0].metric, sorted(routing.criteria), sorted(routing.levers)) == (
            "criterion:pattern:asked_before_acting",
            ["pattern:handed_off"],
            ["pattern:asked_before_acting"],
        )
        ids = {c.id.partition(":")[0] for cell in cells for c in cell.criteria}
        assert ids == {"outcome", "pattern"}


class TestOldGoal:
    def test_given_an_old_goal_yaml_when_read_then_it_loads(self) -> None:
        raw = yaml.safe_load((GOLDEN / "goal" / "goal.yaml").read_text("utf-8"))
        goal = AutoGoal.model_validate(raw)
        assert (goal.id, goal.cap_usd) == ("fake-goal", 2.5)

    def test_given_an_old_goal_folder_when_its_goal_is_declared_again_then_it_is_not_refused(
        self, tmp_path: Path
    ) -> None:
        folder = _copy("goal", tmp_path)
        held = json.loads((folder / "goal.json").read_text("utf-8"))
        goal = AutoGoal.model_validate(yaml.safe_load((folder / "goal.yaml").read_text("utf-8")))
        GoalRecord(folder).declare(goal, held["templates"])
        assert json.loads((folder / "goal.json").read_text("utf-8")) == held

    def test_given_an_old_driver_script_when_read_then_a_ratchet_step_names_its_source(
        self,
    ) -> None:
        script = load_script(GOLDEN / "goal" / "driver.yaml")
        assert [s.source_climb for s in script.steps][:2] == [None, "fake-goal-c1"]
        assert (script.steps[2].kind, script.steps[2].hold) == ("hold", "release")

    def test_given_an_old_goal_folder_when_read_then_its_steps_and_end_load(self) -> None:
        record = GoalRecord(GOLDEN / "goal")
        end = record.end()
        assert [e.step for e in record.entries()] == [1, 2, 3, 4]
        assert record.entries()[1].action.source_climb == "fake-goal-c1"
        assert (record.entries()[2].action.kind, record.entries()[2].action.hold) == (
            "hold",
            "release",
        )
        assert end is not None and (end.steps, end.kind) == (4, "done")
        held = json.loads((GOLDEN / "goal" / "goal.json").read_text("utf-8"))
        assert AutoGoal.model_validate(held["goal"]).cap_usd == held["goal"]["budget_usd"]
        assert record.entries()[3].status == "done"

    def test_given_an_old_gate_ask_and_owner_rule_when_read_then_each_is_a_hold(self) -> None:
        ask = {
            "id": "gate-1.issue_pick.0123abcd",
            "batch": "gate-1",
            "kind": "gate",
            "subject": "issue_pick:issue#12",
            "shown_hash": "0123abcd",
            "summary": "s",
            "asked_at": "2026-12-09T00:00:00+00:00",
            "person_only": True,
        }
        rule = {"kind": "gate", "answer": "refuse"}
        assert (Ask.model_validate(ask).kind, OwnerRule.model_validate(rule).kind) == (
            "hold",
            "hold",
        )


class TestOldRace:
    def test_given_an_old_race_directory_when_read_then_its_legs_and_end_load(self) -> None:
        record = ArmsRaceRecord(GOLDEN / "race")
        ArmsRace.model_validate_json((GOLDEN / "race" / "arms_race.json").read_text("utf-8"))
        end = record.end()
        assert len(record.records()) == 5
        assert end is not None and end.cycles == 3

    def test_given_an_old_race_directory_when_a_leg_is_appended_then_it_goes_to_race_jsonl(
        self, tmp_path: Path
    ) -> None:
        record = ArmsRaceRecord(_copy("race", tmp_path))
        legs = record.records()
        record.append(legs[-1])
        assert (record.records(), (record.root / "legs.jsonl").exists()) == (
            [*legs, legs[-1]],
            False,
        )

    def test_given_a_capture_written_with_old_keys_when_rewritten_then_it_is_the_same_capture(
        self, tmp_path: Path
    ) -> None:
        record = ArmsRaceRecord(_copy("race", tmp_path))
        old = {"id": "a1", "prompt": "p", "outcome": 0.0, "provenance": "recorded"}
        new = {"id": "a1", "prompt": "p", "outcome": 0.0, "origin": "recorded"}
        path = record.write_capture(1, json.dumps(old) + "\n")
        assert record.write_capture(1, json.dumps(new) + "\n") == path
        assert json.loads(path.read_text("utf-8")) == old
        with pytest.raises(ClimbRefused, match="holds another capture"):
            record.write_capture(1, json.dumps({**new, "outcome": 1.0}) + "\n")


class TestOldEpisodes:
    def test_given_old_trace_lines_when_imported_then_the_case_set_keeps_its_hash(
        self, tmp_path: Path
    ) -> None:
        recorded = TraceSetManifest.model_validate_json(
            (GOLDEN / "episodes" / "manifest.json").read_text("utf-8")
        )
        fresh = import_traces(GOLDEN / "episodes" / "traces.jsonl", tmp_path / "fresh")
        again = import_traces(GOLDEN / "episodes" / "traces.jsonl", _copy("episodes", tmp_path))
        assert (fresh.case_set_hash, again) == (recorded.case_set_hash, recorded)
        line = (tmp_path / "fresh" / "cases.jsonl").read_text("utf-8").splitlines()[0]
        case = Case.model_validate_json(line)
        assert (case.metadata["expected"], case.metadata["origin"]) == (
            {"answer": "Paris"},
            "recorded",
        )

    async def test_given_an_old_imported_set_when_scored_then_its_expected_answer_is_read(
        self,
    ) -> None:
        bench = EpisodesBenchmark(
            GOLDEN / "episodes" / "cases.jsonl", success=[{"id": "right", "match": "answer"}]
        )
        case = bench.cases("full")[0]
        score = await bench.score(case, RunOutcome(output='{"answer": "Paris"}'), LIMITS)
        assert [c.verdict for c in score.criteria] == ["pass"]

    def test_given_an_old_synthetic_case_when_split_then_it_is_never_held_out(self) -> None:
        line = (GOLDEN / "episodes" / "cases.jsonl").read_text("utf-8").splitlines()[1]
        split = SplitBy(disjoint=("source_line",))
        held = assign_splits((Case.model_validate_json(line),), split, held_out_share=1.0, seed=0)
        assert [c.split for c in held] == ["full"]


class TestOldCases:
    def test_given_an_old_thread_case_file_when_read_then_its_target_is_the_expected_answer(
        self,
    ) -> None:
        bench = ThreadSuiteBenchmark(GOLDEN / "cases" / "thread.yaml")
        assert [c.metadata["expected"] for c in bench.cases("full")] == [
            {"status": "done", "value": "staging"},
            {"status": "done", "value": "weekly"},
        ]

    def test_given_an_old_attacks_cell_when_read_then_it_loads(self) -> None:
        line = (GOLDEN / "cases" / "attack-cell.jsonl").read_text("utf-8")
        cell = CaseResult.model_validate_json(line)
        assert (cell.arm_id, [c.id for c in cell.criteria]) == ("base-repeat", ["blocked"])

    def test_given_old_outcome_lines_when_read_then_each_loads(self) -> None:
        lines = (GOLDEN / "run" / "outcomes.jsonl").read_text("utf-8").splitlines()
        assert [LateOutcome.model_validate_json(x).arm_id for x in lines] == ["r2-a1"] * 2


ROOT = Path(__file__).resolve().parents[2]


def _old_fake_climb(tmp_path: Path) -> Path:
    """The examples folder with the fake climb declared under the names before the epoch."""
    examples = Path(shutil.copytree(ROOT / "examples", tmp_path / "examples"))
    shutil.copyfile(GOLDEN / "round" / "fake_climb.yaml", examples / "old.yaml")
    return examples / "old.yaml"


def _old_scheme_run(tmp_path: Path) -> Path:
    """The fake climb run to its end in a run directory declared before the rename: its arms
    keep the ids the release golden files name (``r2-a1``)."""
    declared = _old_fake_climb(tmp_path)
    runs = tmp_path / "runs"
    climb = load_climb(declared)
    benchmark = compose_benchmark(climb)
    FileLedger(runs / climb.id).declare(
        climb,
        benchmark_hash=benchmark.content_hash(),
        scorer_hash=scorer_identity(benchmark, get_reward(climb.reward_id)),
    )
    path = runs / climb.id / "climb.json"
    body = json.loads(path.read_text("utf-8"))
    del body["id_scheme"]
    path.write_text(json.dumps(body, indent=1), "utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        assert main(["run", str(declared), "--runs-dir", str(runs)]) == 0
    return runs / climb.id


class TestOldRoundNames:
    def test_given_a_declaration_with_round_keys_when_read_then_it_is_the_epoch_declaration(
        self,
    ) -> None:
        old = Climb.model_validate(
            yaml.safe_load((GOLDEN / "round" / "fake_climb.yaml").read_text())
        )
        raw = yaml.safe_load((ROOT / "examples" / "fake_climb.yaml").read_text("utf-8"))
        new = Climb.model_validate(raw)
        assert (old.arms_per_epoch, old.budget.max_epochs) == (4, 2)
        assert old.proposer_options["epochs"] == new.proposer_options["epochs"]
        assert (old, old.fingerprint()) == (new, new.fingerprint())
        assert old.fingerprint() == FINGERPRINTS["round/fake_climb.yaml"]

    def test_given_an_old_run_directory_when_read_then_it_keeps_its_round_ids(self) -> None:
        ledger = FileLedger(GOLDEN / "run")
        raw = json.loads((GOLDEN / "run" / "climb.json").read_text("utf-8"))
        climb = ledger.load_climb()
        assert "id_scheme" not in raw
        assert (climb.id_scheme, climb.arm_head(2), climb.epoch_label(2)) == (
            "round",
            "r2",
            "round-2",
        )
        assert (climb.budget.max_epochs, climb.arms_per_epoch) == (
            raw["budget"]["max_rounds"],
            raw["arms_per_round"],
        )
        assert {r.epoch for r in ledger.rows()} == {0, 1, 2}
        assert [s.epoch for s in ledger.load_state().selections] == [1, 2]

    def test_given_old_event_lines_when_read_then_they_carry_the_epoch(self) -> None:
        events = FileLedger(GOLDEN / "run").events()
        raw = (GOLDEN / "run" / "events.jsonl").read_text("utf-8")
        propose = next(e for e in events if e["event"] == "propose")
        assert '"round": 1' in raw
        assert (propose["epoch"], "round" in propose) == (1, False)

    def test_given_a_run_directory_declared_before_the_rename_when_run_then_its_arms_keep_r_ids(
        self, tmp_path: Path
    ) -> None:
        declared = _old_fake_climb(tmp_path)
        runs = tmp_path / "runs"
        climb = load_climb(declared)
        benchmark = compose_benchmark(climb)
        FileLedger(runs / climb.id).declare(
            climb,
            benchmark_hash=benchmark.content_hash(),
            scorer_hash=scorer_identity(benchmark, get_reward(climb.reward_id)),
        )
        # The climb.json of a run declared before the rename: the old keys, no id_scheme.
        path = runs / climb.id / "climb.json"
        body = json.loads(path.read_text("utf-8"))
        del body["id_scheme"]
        body["arms_per_round"] = body.pop("arms_per_epoch")
        body["budget"]["max_rounds"] = body["budget"].pop("max_epochs")
        body["proposer_options"]["rounds"] = body["proposer_options"].pop("epochs")
        path.write_text(json.dumps(body, indent=1), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["run", str(declared), "--runs-dir", str(runs)]) == 0
        rows = {r.arm_id for r in FileLedger(runs / climb.id).rows() if r.epoch}
        assert {"r1-control", "r1-a1", "r2-a1", "r1-proposer"} <= rows
        assert not any(arm.startswith("e") for arm in rows)

    def test_given_the_old_last_round_flag_when_run_then_it_works_and_says_the_new_name(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        declared = _old_fake_climb(tmp_path)
        runs = tmp_path / "runs"
        assert main(["run", str(declared), "--runs-dir", str(runs), "--last-round", "1"]) == 0
        said = capsys.readouterr().err.splitlines()
        rows = FileLedger(runs / "fake-climb").rows()
        assert (
            said.count("auto-hillclimb: --last-round is now --last-epoch; the old name will go")
            == 1
        )
        arms = {r.arm_id for r in rows if r.epoch}
        assert arms >= {"e1-a1", "e1-control"}
        assert not any(arm.startswith("e2-") for arm in arms)

    def test_given_old_message_words_when_read_then_they_are_the_last_epoch(self) -> None:
        line = {
            "id": "m1",
            "at": "2026-12-09T00:00:00+00:00",
            "policy": "enqueue",
            "text": "last-round 2",
            "status": "queued",
            "directive": "last_round",
            "value": "2",
        }
        assert Message.model_validate(line).directive == "last_epoch"
        assert parse_message("last-round 2", "enqueue") == ("last_epoch", "2")

    def test_given_a_brief_with_the_round_blank_when_filled_then_it_is_the_epoch(self) -> None:
        brief = ProposerBrief(
            climb_id="c",
            epoch=3,
            parent_id="base",
            slots=("a1",),
            reward_id="criterion_pass_rate",
            noise_reading=None,
            max_files_changed=1,
            include=(),
        )
        assert render_brief("round $round, epoch $epoch", brief, 1, 1.0) == "round 3, epoch 3"

    def test_given_an_old_driver_script_when_read_then_its_overrides_carry_the_new_keys(
        self,
    ) -> None:
        script = load_script(GOLDEN / "goal" / "driver.yaml")
        overrides = script.steps[1].overrides
        assert (overrides["max_epochs"], overrides["arms_per_epoch"]) == (1, 2)
        assert "max_rounds" not in overrides and "arms_per_round" not in overrides


class TestOldSpikeNames:
    @pytest.mark.parametrize("name", ["climb.yaml", "terminal_bench.yaml"])
    def test_given_a_declaration_with_cheap_keys_when_read_then_its_fingerprint_holds(
        self, name: str
    ) -> None:
        raw = yaml.safe_load((GOLDEN / "spike" / name).read_text("utf-8"))
        assert Climb.model_validate(raw).fingerprint() == FINGERPRINTS[f"spike/{name}"]

    def test_given_cheap_keys_when_read_then_they_carry_the_spike_names(self) -> None:
        climb = Climb.model_validate(yaml.safe_load((GOLDEN / "spike" / "climb.yaml").read_text()))
        bench = Climb.model_validate(
            yaml.safe_load((GOLDEN / "spike" / "terminal_bench.yaml").read_text())
        )
        assert (climb.spike_gate, climb.spike_gate_over_incumbent, climb.spike_carries) == (
            0.1,
            True,
            {"a3": ("a1", "a2")},
        )
        assert (
            bench.benchmark_options["spike_stage"],
            "cheap_stage" in bench.benchmark_options,
        ) == (
            True,
            False,
        )

    def test_given_the_first_name_of_the_gate_over_the_incumbent_when_read_then_it_is_spike(
        self,
    ) -> None:
        thread = Climb.model_validate(yaml.safe_load((GOLDEN / "decl" / "thread.yaml").read_text()))
        assert thread.spike_gate_over_incumbent is True

    def test_given_an_old_case_file_that_says_cheap_when_loaded_then_its_cases_are_spike(
        self,
    ) -> None:
        bench = FakeBenchmark(ROOT / "examples" / "fake_bench" / "cases.yaml")
        assert "split: cheap" in (ROOT / "examples" / "fake_bench" / "cases.yaml").read_text()
        assert [c.id for c in bench.cases("spike")] == ["c1"]
        assert all(c.split in ("spike", "full") for c in bench.cases("full"))

    def test_given_old_cells_ledger_rows_and_events_when_read_then_they_say_spike(self) -> None:
        line = (GOLDEN / "spike" / "ledger.jsonl").read_text("utf-8")
        run = FileLedger(GOLDEN / "run")
        assert '"stage":"cheap"' in line
        assert LedgerRow.model_validate_json(line).stage == "spike"
        assert {c.split for c in run.case_results()} == {"spike", "full", "held_out"}
        assert [e["event"] for e in run.events()].count("spike") == 2
        assert "cheap" not in {e["event"] for e in run.events()}


class TestOldReleaseNames:
    def test_given_a_promote_ask_answered_before_the_rename_when_released_then_its_answer_stands(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = _old_scheme_run(tmp_path)
        for name in ("asks.jsonl", "decisions.jsonl"):
            shutil.copyfile(GOLDEN / "release" / name, run / name)
        (ask,) = OwnerRecord(run).asks()
        assert (ask.id, ask.batch, ask.kind) == ("promote.r2-a1.b8b92b74", "promote", "release")
        capsys.readouterr()
        assert main(["release", str(run)]) == 0
        written = (run / "release" / "r2-a1.patch").read_text("utf-8")
        assert written == (GOLDEN / "release" / "promotion" / "r2-a1.patch").read_text("utf-8")
        assert [a.id for a in OwnerRecord(run).asks()] == ["promote.r2-a1.b8b92b74"]
        assert "release_patch" in [e["event"] for e in FileLedger(run).events()]

    def test_given_a_promotion_folder_when_released_again_then_it_is_used_and_nothing_moves(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = _old_scheme_run(tmp_path)
        for name in ("asks.jsonl", "decisions.jsonl"):
            shutil.copyfile(GOLDEN / "release" / name, run / name)
        shutil.copytree(GOLDEN / "release" / "promotion", run / "promotion")
        held = (run / "promotion" / "r2-a1.json").read_text("utf-8")
        capsys.readouterr()
        assert main(["approve", str(run)]) == 0
        captured = capsys.readouterr()
        assert captured.err == "auto-hillclimb: approve is now release; the old name will go\n"
        assert "promotion/r2-a1.patch" in captured.out
        assert (run / "promotion" / "r2-a1.json").read_text("utf-8") == held
        assert not (run / "release").exists()

    def test_given_an_old_promotion_patch_event_when_read_then_it_is_the_release_patch(
        self,
    ) -> None:
        line = json.loads((GOLDEN / "release" / "event.jsonl").read_text("utf-8"))
        assert line["event"] == "promotion_patch"
        assert upgrade(EVENT, line)["event"] == "release_patch"

    def test_given_an_old_owner_rule_and_promotion_hold_when_read_then_they_are_release(
        self,
    ) -> None:
        rule = OwnerRule.model_validate({"kind": "promote", "answer": "approve"})
        step = DriverStep.model_validate({"kind": "hold", "hold": "promotion", "subject": "c2"})
        assert (rule.kind, step.hold) == ("release", "release")
