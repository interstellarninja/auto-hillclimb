from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

import pytest
import yaml

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.classifiers.fake import FakeClassifier
from auto_hillclimb.adapters.proposers.claude_code import ClaudeCodeProposer
from auto_hillclimb.adapters.proposers.fake import FakeProposer
from auto_hillclimb.adapters.targets import fake as fake_target
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.adapters.targets.hermes import (
    HERMES_EXPORT_ENV,
    HERMES_PYTHON_ENV,
    HermesTarget,
    hermes_paths,
)
from auto_hillclimb.api import compose as compose_module
from auto_hillclimb.api.compose import (
    BENCHMARK_GROUP,
    CLASSIFIER_GROUP,
    DRIVER_GROUP,
    FAKE_MODEL,
    OWNER_GROUP,
    PROPOSER_GROUP,
    TARGET_GROUP,
    USER_GROUP,
    compose,
    load_climb,
    registered,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import (
    CarryModel,
    CarryOver,
    Climb,
    FailureRouting,
    ProposerBrief,
    UsageRow,
)
from tests.support import make_climb

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "fake_climb.yaml"
PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def _declared(group: str) -> dict[str, str]:
    """This package's built-in adapters in one entry-point group, as pyproject.toml names them."""
    groups = tomllib.loads(PYPROJECT.read_text("utf-8"))["project"]["entry-points"]
    return dict(groups[group])


class TestLoadClimb:
    def test_given_the_example_when_loaded_then_relative_paths_are_read_against_its_folder(
        self,
    ) -> None:
        climb = load_climb(EXAMPLE)
        assert climb.id == "fake-climb"
        assert climb.surface.root == str(EXAMPLE.parent / "fake_harness")
        assert climb.benchmark_options["path"] == str(EXAMPLE.parent / "fake_bench" / "cases.yaml")
        assert (climb.budget.cap_usd, climb.budget.trials, climb.arms_per_epoch) == (1.0, 2, 4)

    def test_given_option_keys_that_name_paths_when_loaded_then_each_is_read_against_the_folder(
        self, tmp_path: Path
    ) -> None:
        raw = yaml.safe_load(EXAMPLE.read_text("utf-8"))
        raw["surface"]["root"] = str(EXAMPLE.parent / "fake_harness")
        raw["benchmark_options"]["path"] = str(EXAMPLE.parent / "fake_bench" / "cases.yaml")
        raw["proposer_options"] = {"prompt_path": "brief.md", "model": "sonnet"}
        raw["target_options"] = {"arms_path": "../arms", "path": "here"}
        path = tmp_path / "nested" / "climb.yaml"
        path.parent.mkdir()
        path.write_text(yaml.safe_dump(raw), "utf-8")
        climb = load_climb(path)
        assert climb.proposer_options == {
            "prompt_path": str(path.parent / "brief.md"),
            "model": "sonnet",
        }
        assert climb.target_options == {
            "arms_path": str(tmp_path / "arms"),
            "path": str(path.parent / "here"),
        }

    def test_given_paths_in_every_option_mapping_when_loaded_then_each_is_read_against_the_folder(
        self, tmp_path: Path
    ) -> None:
        raw = yaml.safe_load(EXAMPLE.read_text("utf-8"))
        raw["surface"]["root"] = str(EXAMPLE.parent / "fake_harness")
        raw["benchmark_options"] = {"root": "checkout", "tasks": ["a/b"]}
        raw["failure_routing"] = {"classifier": "fake", "classifier_options": {"rules_path": "r"}}
        raw["carry_over"] = {"models": {"other": {"target_options": {"home_path": "h"}}}}
        raw["floor"] = {"benchmark": "fake", "benchmark_options": {"path": "floor.yaml"}}
        path = tmp_path / "nested" / "climb.yaml"
        path.parent.mkdir()
        path.write_text(yaml.safe_dump(raw), "utf-8")
        climb = load_climb(path)
        assert climb.benchmark_options == {"root": str(path.parent / "checkout"), "tasks": ["a/b"]}
        assert climb.failure_routing is not None and climb.carry_over is not None
        assert climb.failure_routing.classifier_options == {"rules_path": str(path.parent / "r")}
        assert climb.carry_over.models["other"].target_options == {
            "home_path": str(path.parent / "h")
        }
        assert climb.floor is not None
        assert climb.floor.benchmark_options == {"path": str(path.parent / "floor.yaml")}

    def test_given_a_file_that_is_not_a_mapping_when_loaded_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "climb.yaml"
        path.write_text("- just\n- a list\n")
        with pytest.raises(ClimbRefused, match="is not a climb declaration"):
            load_climb(path)


class TestCompose:
    def test_given_a_fake_climb_when_composed_then_the_fake_adapters_are_built(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        built = compose(climb)
        assert (type(built.target), type(built.benchmark), type(built.proposer)) == (
            FakeTarget,
            FakeBenchmark,
            FakeProposer,
        )
        assert built.target.surface() == climb.surface
        assert built.meter.cost([UsageRow(model="fake-model", input_tokens=1_000_000)]) == 1.0

    @pytest.mark.parametrize(
        ("field", "group"),
        [("target", TARGET_GROUP), ("benchmark", BENCHMARK_GROUP), ("proposer", PROPOSER_GROUP)],
    )
    def test_given_an_adapter_name_nobody_registered_when_composed_then_the_refusal_lists_them(
        self, tmp_path: Path, field: str, group: str
    ) -> None:
        known = ", ".join(sorted(_declared(group)))
        climb = make_climb(tmp_path).model_copy(update={field: "mystery"})
        with pytest.raises(ClimbRefused) as refused:
            compose(climb)
        assert str(refused.value) == f"unknown {field} 'mystery'; registered: {known}"

    def test_given_a_declared_fake_classifier_when_composed_then_it_is_built_with_its_routes(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(classifier="fake", classifier_options={"routes": {"c2": "train"}})
        built = compose(make_climb(tmp_path).model_copy(update={"failure_routing": routing}))
        assert isinstance(built.classifier, FakeClassifier)
        assert compose(make_climb(tmp_path)).classifier is None

    def test_given_a_carry_over_when_composed_then_each_model_gets_a_target_with_its_options(
        self, tmp_path: Path
    ) -> None:
        deaf = {"faults": [{"kind": "omit", "case": "c1", "keyword": "cite"}]}
        carry = CarryOver(models={"same": CarryModel(), "deaf": CarryModel(target_options=deaf)})
        built = compose(make_climb(tmp_path).model_copy(update={"carry_over": carry}))
        assert sorted(built.carry_targets) == ["deaf", "same"]
        assert all(isinstance(t, FakeTarget) for t in built.carry_targets.values())
        assert compose(make_climb(tmp_path)).carry_targets == {}

    def test_given_a_composition_when_its_adapters_are_asked_then_every_built_one_is_there(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(classifier="fake")
        carry = CarryOver(models={"same": CarryModel()})
        climb = make_climb(tmp_path).model_copy(
            update={"failure_routing": routing, "carry_over": carry}
        )
        built = compose(climb)
        assert built.adapters() == {
            "target": built.target,
            "benchmark": built.benchmark,
            "proposer": built.proposer,
            "meter": built.meter,
            "classifier": built.classifier,
            "carry_targets": built.carry_targets,
            "floor": None,
            "users": None,
        }
        assert built.classifier is not None and sorted(built.carry_targets) == ["same"]

    def test_given_a_classifier_nobody_registered_when_composed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        routing = FailureRouting(classifier="mystery")
        with pytest.raises(ClimbRefused, match="unknown failure classifier 'mystery'"):
            compose(make_climb(tmp_path).model_copy(update={"failure_routing": routing}))

    def test_given_the_fake_adapters_when_they_report_usage_then_the_meter_prices_their_model(
        self,
    ) -> None:
        assert fake_target.FAKE_MODEL == FAKE_MODEL


class _Entry:
    """Stands in for an installed distribution's entry point."""

    def __init__(self, name: str, value: str, loaded: object) -> None:
        self.name = name
        self.value = value
        self._loaded = loaded

    def load(self) -> object:
        if isinstance(self._loaded, Exception):
            raise self._loaded
        return self._loaded


class TestRegistration:
    def test_given_this_package_when_its_groups_are_read_then_each_built_in_is_registered(
        self,
    ) -> None:
        groups = tomllib.loads(PYPROJECT.read_text("utf-8"))["project"]["entry-points"]
        assert sorted(groups) == sorted(
            [
                TARGET_GROUP,
                BENCHMARK_GROUP,
                PROPOSER_GROUP,
                CLASSIFIER_GROUP,
                OWNER_GROUP,
                DRIVER_GROUP,
                USER_GROUP,
            ]
        )
        for group in groups:
            installed = {name: entry.value for name, entry in registered(group).items()}
            assert installed == _declared(group)

    def test_given_a_target_another_distribution_registered_when_composed_then_its_factory_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"target": "plugged"})
        seen: list[object] = []

        def create(climb_: object, meter: object) -> FakeTarget:
            seen.extend((climb_, meter))
            return FakeTarget(climb.surface)

        real = metadata.entry_points

        def entries(*, group: str) -> object:
            found = list(real(group=group))
            if group == TARGET_GROUP:
                found.append(_Entry("plugged", "other_dist:create", create))  # type: ignore[arg-type]
            return found

        monkeypatch.setattr(compose_module, "entry_points", entries)
        built = compose(climb)
        assert type(built.target) is FakeTarget
        assert seen == [climb, built.meter]

    def test_given_two_distributions_with_one_name_when_read_then_it_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def entries(*, group: str) -> object:
            return [_Entry("same", "a:create", None), _Entry("same", "b:create", None)]

        monkeypatch.setattr(compose_module, "entry_points", entries)
        with pytest.raises(ClimbRefused, match="two adapters named 'same': a:create and b:create"):
            registered(TARGET_GROUP)

    def test_given_an_entry_that_cannot_be_imported_when_composed_then_it_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def entries(*, group: str) -> object:
            return [_Entry("fake", "gone:create", ImportError("No module named 'gone'"))]

        monkeypatch.setattr(compose_module, "entry_points", entries)
        with pytest.raises(
            ClimbRefused,
            match=r"the target 'fake' \(gone:create\) could not be loaded: No module named 'gone'",
        ):
            compose(make_climb(tmp_path))


HERMES_EXAMPLE = EXAMPLE.parent / "lab_hermes" / "climb.yaml"


class TestHermesTarget:
    def test_given_the_example_when_loaded_then_it_is_two_scored_cells_under_the_m5_cap(
        self,
    ) -> None:
        climb = load_climb(HERMES_EXAMPLE)
        assert (climb.target, climb.noise_reading, climb.control) == ("hermes", "none", False)
        assert (climb.arms_per_epoch, climb.budget.max_epochs, climb.budget.trials) == (1, 1, 1)
        assert climb.budget.cap_usd == 2.50
        assert climb.surface.include == ("SOUL.md", "config.yaml")
        assert climb.surface.root == str(HERMES_EXAMPLE.parent / "home")

    def test_given_no_settings_when_the_paths_are_asked_then_they_are_under_the_cache(
        self,
    ) -> None:
        cache = Path.home() / ".cache" / "auto-hillclimb"
        assert hermes_paths({}) == (cache / "hermes-env" / "bin" / "python", cache / "hermes-src")
        named = {HERMES_PYTHON_ENV: "/opt/h/bin/python", HERMES_EXPORT_ENV: "/opt/h/src"}
        assert hermes_paths(named) == (Path("/opt/h/bin/python"), Path("/opt/h/src"))

    def test_given_no_hermes_environment_when_composed_then_it_is_refused_with_the_remedy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(tmp_path / "nowhere" / "python"))
        climb = load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
            }
        )
        with pytest.raises(ClimbRefused, match=r"no hermes environment at .*nowhere/python"):
            compose(climb)

    def test_given_an_interpreter_when_composed_then_the_hermes_target_holds_the_surface(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        python = tmp_path / "python"
        python.write_text("")
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(python))
        climb = load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
            }
        )
        target = compose(climb).target
        assert isinstance(target, HermesTarget)
        assert target.surface() == climb.surface

    def test_given_a_carry_over_to_a_gpt_model_when_composed_then_its_target_runs_on_openai(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        python = tmp_path / "python"
        python.write_text("")
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(python))
        carry = CarryOver(
            models={
                "gpt": CarryModel(target_options={"provider": "openai", "model": "gpt-6.1-terra"})
            }
        )
        climb = load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
                "carry_over": carry,
            }
        )
        built = compose(climb)
        home, gpt = built.target, built.carry_targets["gpt"]
        assert isinstance(home, HermesTarget) and isinstance(gpt, HermesTarget)
        assert (home._provider, home._model, home._key_env) == (
            "anthropic",
            "claude-sonnet-5-5",
            "ANTHROPIC_API_KEY",
        )
        assert (gpt._provider, gpt._model, gpt._key_env) == (
            "openai",
            "gpt-6.1-terra",
            "OPENAI_API_KEY",
        )

    def test_given_a_carry_over_to_a_gpt_model_without_the_provider_when_composed_then_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        python = tmp_path / "python"
        python.write_text("")
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(python))
        carry = CarryOver(models={"gpt": CarryModel(target_options={"model": "gpt-6.1-terra"})})
        climb = load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
                "carry_over": carry,
            }
        )
        with pytest.raises(ClimbRefused, match=r"'gpt-6\.1-terra' is not a model of anthropic"):
            compose(climb)

    def test_given_an_unknown_option_when_composed_then_it_is_refused(self, tmp_path: Path) -> None:
        climb = load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
                "target_options": {"model": "m", "python": "/x"},
            }
        )
        with pytest.raises(ClimbRefused, match="unknown target_options for hermes: python"):
            compose(climb)


TERMINAL_BENCH_EXAMPLES = EXAMPLE.parent / "terminal_bench_hermes"


class TestHermesInAContainer:
    def test_given_the_examples_when_loaded_then_their_caps_come_to_four_dollars_at_most(
        self,
    ) -> None:
        names = ("smoke", "calibrate", "calibrate-long", "source-smoke", "probe-budget")
        climbs = {name: load_climb(TERMINAL_BENCH_EXAMPLES / f"{name}.yaml") for name in names}
        for climb in climbs.values():
            assert (climb.target, climb.benchmark, climb.reward_id) == (
                "hermes",
                "terminal_bench",
                "task_pass",
            )
            assert climb.target_options["runs_in"] == "container"
            assert climb.target_options["model"] == "claude-haiku-5-5"
            assert (climb.noise_reading, climb.control, climb.budget.concurrency) == (
                "none",
                False,
                1,
            )
            ceiling = climb.budget.cell_ceiling_usd
            assert ceiling is not None and ceiling <= 0.60
        assert {name: climb.budget.cap_usd for name, climb in climbs.items()} == {
            "smoke": 0.30,
            "calibrate": 2.40,
            "calibrate-long": 1.00,
            "source-smoke": 0.15,
            "probe-budget": 0.15,
        }
        assert sum(climb.budget.cap_usd for climb in climbs.values()) <= 4.00 + 1e-9

    def _climb(self, tmp_path: Path, **target_options: object) -> Climb:
        return load_climb(TERMINAL_BENCH_EXAMPLES / "smoke.yaml").model_copy(
            update={
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
                "target_options": {"model": "claude-haiku-5-5", **target_options},
            }
        )

    def test_given_runs_in_container_when_composed_then_no_host_environment_is_needed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        export = tmp_path / "export"
        export.mkdir()
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(tmp_path / "nowhere" / "python"))
        monkeypatch.setenv(HERMES_EXPORT_ENV, str(export))
        target = compose(self._climb(tmp_path, runs_in="container")).target
        assert isinstance(target, HermesTarget)

    def test_given_runs_in_container_and_no_export_when_composed_then_it_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(HERMES_EXPORT_ENV, str(tmp_path / "nowhere"))
        with pytest.raises(ClimbRefused, match="a run in a container copies it in"):
            compose(self._climb(tmp_path, runs_in="container"))

    def test_given_another_place_to_run_when_composed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="runs_in is host or container"):
            compose(self._climb(tmp_path, runs_in="vm"))


class TestHermesSourceSurface:
    def source_climb(self, tmp_path: Path, **target_options: object) -> object:
        surface = load_climb(HERMES_EXAMPLE).surface.model_copy(
            update={"include": ("SOUL.md", "config.yaml", "hermes-src/agent/loop.py")}
        )
        return load_climb(HERMES_EXAMPLE).model_copy(
            update={
                "surface": surface,
                "benchmark": "fake",
                "benchmark_options": make_climb(tmp_path).benchmark_options,
                "target_options": {"model": "claude-sonnet-5-5", **target_options},
            }
        )

    def test_given_source_on_the_surface_and_no_tests_named_when_composed_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ClimbRefused, match="source_tests must name the hermes test files"):
            compose(self.source_climb(tmp_path))  # type: ignore[arg-type]

    def test_given_a_surface_file_outside_the_home_and_the_source_when_composed_then_refused(
        self, tmp_path: Path
    ) -> None:
        climb = self.source_climb(tmp_path)
        stray = climb.surface.model_copy(update={"include": ("SOUL.md", "skills/x.md")})  # type: ignore[attr-defined]
        with pytest.raises(ClimbRefused, match=r"files under hermes-src/; not: skills/x\.md"):
            compose(climb.model_copy(update={"surface": stray}))  # type: ignore[attr-defined]

    def test_given_no_test_environment_when_composed_then_it_is_refused_with_the_remedy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        python = tmp_path / "env" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text("")
        monkeypatch.setenv(HERMES_PYTHON_ENV, str(python))
        monkeypatch.setenv("AUTO_HILLCLIMB_HERMES_TEST_PYTHON", str(tmp_path / "none" / "python"))
        climb = self.source_climb(tmp_path, source_tests=["tests/test_loop.py"])
        with pytest.raises(ClimbRefused, match=r"no hermes test environment at .*none/python"):
            compose(climb)  # type: ignore[arg-type]


BUDGET_EXAMPLES = EXAMPLE.parent / "hermes_budget"


class TestHermesBudgetExamples:
    @pytest.mark.parametrize(
        ("name", "climb_id", "proposer", "cap"),
        [
            ("calibrate", "hermes-budget-calibrate", "fake", 0.80),
            ("unbound", "hermes-budget-unbound", "replay", 1.40),
            ("smoke", "hermes-haiku-smoke", "replay", 0.25),
            ("calibrate-haiku", "hermes-haiku-calibrate", "fake", 1.50),
            ("race", "hermes-budget", "claude_code", 5.50),
        ],
    )
    def test_given_a_declaration_of_the_budget_race_when_loaded_then_it_is_what_it_says(
        self, name: str, climb_id: str, proposer: str, cap: float
    ) -> None:
        climb = load_climb(BUDGET_EXAMPLES / f"{name}.yaml")
        assert (climb.id, climb.target, climb.proposer) == (climb_id, "hermes", proposer)
        assert (climb.budget.cap_usd, climb.noise_reading, climb.control) == (cap, "none", False)
        assert Path(climb.surface.root).is_dir()

    def test_given_the_race_when_loaded_then_the_proposer_reads_the_brief_and_no_judge_reasons(
        self,
    ) -> None:
        climb = load_climb(BUDGET_EXAMPLES / "race.yaml")
        assert climb.proposer_options["prompt_path"] == str(BUDGET_EXAMPLES / "brief.md")
        assert (climb.judge_reasons, climb.arms_per_epoch, climb.surface.reference) == (
            False,
            3,
            ("hermes-ref/**",),
        )
        assert "SOUL.md" not in climb.surface.include
        assert "hermes-src/agent/turn_iteration_prep.py" in climb.surface.include

    def test_given_the_brief_when_filled_then_no_blank_is_left(self) -> None:
        climb = load_climb(BUDGET_EXAMPLES / "race.yaml")
        proposer = ClaudeCodeProposer(prompt_path=BUDGET_EXAMPLES / "brief.md")
        brief = ProposerBrief(
            climb_id=climb.id,
            epoch=1,
            parent_id="base",
            slots=("a1", "a2", "a3"),
            reward_id=climb.reward_id,
            noise_reading=None,
            max_files_changed=climb.surface.max_files_changed,
            include=climb.surface.include,
        )
        text = proposer.prompt(brief, 3)
        assert "$" not in text
        assert "There are 3 slots: `a1`, `a2`, `a3`." in text


class TestComposeUsers:
    def test_given_an_interactive_climb_when_composed_then_its_user_is_built(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.adapters.users.golden import GoldenUsers

        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive"})
        assert isinstance(compose(climb).users, GoldenUsers)
        assert compose(make_climb(tmp_path)).users is None

    def test_given_an_unknown_user_when_composed_then_refused_before_anything_is_built(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(update={"mode": "interactive", "user": "nobody"})
        with pytest.raises(ClimbRefused, match="unknown simulated user 'nobody'; registered:"):
            compose(climb)
