"""The ``provider`` option the hermes, pi and openclaw targets share: its values, its key, and
the check of the model against it. No program, no network, no key that works."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from auto_hillclimb.adapters.common.providers import (
    DEFAULT_PROVIDER,
    KEY_ENVS,
    PROVIDERS,
    check_model,
    provider_option,
)
from auto_hillclimb.adapters.targets.hermes import factory as hermes_factory
from auto_hillclimb.adapters.targets.openclaw import factory as openclaw_factory
from auto_hillclimb.adapters.targets.pi import factory as pi_factory
from auto_hillclimb.core.errors import ClimbRefused, UnpricedModel
from auto_hillclimb.core.ports import TargetAdapter
from auto_hillclimb.core.types import Arm, Climb, Limits, UsageRow
from auto_hillclimb.services.metering import PriceTableMeter
from tests.adapters.standin import GPT_MODEL, KEY, MODEL, OPENAI_KEY
from tests.adapters.test_hermes_target import World as HermesWorld
from tests.adapters.test_openclaw_target import World as OpenclawWorld
from tests.adapters.test_pi_target import World as PiWorld

#: Each target: its surface files, and the factory.
TARGETS: dict[str, tuple[list[str], Callable[[Climb, Any], TargetAdapter]]] = {
    "hermes": (["SOUL.md", "config.yaml"], hermes_factory.create),
    "pi": (["APPEND_SYSTEM.md", "settings.json"], pi_factory.create),
    "openclaw": (["AGENTS.md", "openclaw.json"], openclaw_factory.create),
}


def climb(target: str, **options: object) -> Climb:
    return Climb.model_validate(
        {
            "id": "c",
            "target": target,
            "benchmark": "fake",
            "proposer": "fake",
            "reward_id": "criterion_pass_rate",
            "arms_per_epoch": 1,
            "surface": {"kind": "home", "root": "home", "include": TARGETS[target][0]},
            "budget": {
                "cap_usd": 1.0,
                "max_epochs": 1,
                "case_timeout_s": 60,
                "trials": 1,
                "cell_estimate_usd": 0.1,
            },
            "target_options": options,
        }
    )


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where each target looks for its program, with empty stand-ins there."""
    for name in ("python", "node", "openclaw.mjs", "pi-node"):
        (tmp_path / name).write_text("", "utf-8")
    cli = tmp_path / "pi-src" / "packages" / "coding-agent" / "src" / "cli.ts"
    cli.parent.mkdir(parents=True)
    cli.write_text("", "utf-8")
    monkeypatch.setenv(hermes_factory.HERMES_PYTHON_ENV, str(tmp_path / "python"))
    monkeypatch.setenv(hermes_factory.HERMES_EXPORT_ENV, str(tmp_path / "absent"))
    monkeypatch.setenv(pi_factory.PI_NODE_ENV, str(tmp_path / "pi-node"))
    monkeypatch.setenv(pi_factory.PI_EXPORT_ENV, str(tmp_path / "pi-src"))
    monkeypatch.setenv(openclaw_factory.OPENCLAW_NODE_ENV, str(tmp_path / "node"))
    monkeypatch.setenv(openclaw_factory.OPENCLAW_ENTRY_ENV, str(tmp_path / "openclaw.mjs"))
    return tmp_path


def create(target: str, **options: object) -> Any:
    return TARGETS[target][1](climb(target, **options), PriceTableMeter())


class TestProviders:
    def test_given_the_allow_list_when_read_then_it_is_three_providers_each_with_its_key(
        self,
    ) -> None:
        assert PROVIDERS == ("anthropic", "openai", "localai")
        assert DEFAULT_PROVIDER == "anthropic"
        assert dict(KEY_ENVS) == {
            "anthropic": "ANTHROPIC_API_KEY",
            "openai": "OPENAI_API_KEY",
            "localai": "LOCALAI_API_KEY",
        }

    def test_given_localai_when_a_hosted_target_reads_it_then_it_is_refused(self) -> None:
        with pytest.raises(ClimbRefused, match=r"provider is anthropic or openai"):
            provider_option({"provider": "localai"})
        assert provider_option({"provider": "localai"}, allowed=PROVIDERS) == "localai"

    def test_given_a_localai_model_when_checked_then_any_id_is_free_in_the_engines_meter(
        self,
    ) -> None:
        meter = PriceTableMeter()
        row = UsageRow(model="my-gguf-q4", input_tokens=10, output_tokens=5)
        with pytest.raises(UnpricedModel):
            meter.cost([row])
        check_model("localai", "my-gguf-q4", meter)
        assert meter.cost([row]) == 0.0
        # exact ids only: a hosted model is still priced, and a hosted id stays refused
        assert meter.cost([UsageRow(model="gpt-5.4-mini", input_tokens=1_000_000)]) > 0
        with pytest.raises(ClimbRefused):
            check_model("openai", "my-gguf-q4", meter)

    def test_given_a_local_owner_when_a_hosted_judge_uses_the_same_id_then_it_is_billed(
        self,
    ) -> None:
        meter = PriceTableMeter()
        model = "gpt-5.4-mini"
        judge = UsageRow(model=model, role="judge", input_tokens=1_000_000)
        assert meter.cost([judge]) == 0.75
        check_model("localai", model, meter, section="owner.yaml", role="owner")
        assert meter.cost([UsageRow(model=model, role="owner", input_tokens=1_000_000)]) == 0.0
        assert meter.cost([judge]) == 0.75

    def test_given_a_localai_model_when_its_name_is_part_of_a_hosted_id_then_that_is_priced(
        self,
    ) -> None:
        meter = PriceTableMeter()
        check_model("localai", "mini", meter)
        assert meter.cost([UsageRow(model="gpt-5.4-mini", input_tokens=1_000_000)]) > 0

    def test_given_options_when_the_provider_is_read_then_absent_is_anthropic(self) -> None:
        assert provider_option({}) == "anthropic"
        assert provider_option({"provider": "openai"}) == "openai"
        for value in ("azure", "OpenAI", 3, None):
            with pytest.raises(
                ClimbRefused, match=r"target_options\.provider is anthropic or openai"
            ):
                provider_option({"provider": value})

    def test_given_a_model_of_the_other_provider_when_checked_then_it_is_refused(self) -> None:
        check_model("anthropic", MODEL)
        check_model("openai", GPT_MODEL)
        with pytest.raises(ClimbRefused, match=r"'gpt-6\.1-terra' is not a model of anthropic"):
            check_model("anthropic", GPT_MODEL)
        with pytest.raises(ClimbRefused, match=r"'claude-sonnet-5-5' is not a model of openai"):
            check_model("openai", MODEL)

    def test_given_a_meter_when_a_model_it_cannot_price_is_checked_then_it_is_refused(
        self,
    ) -> None:
        check_model("openai", GPT_MODEL, PriceTableMeter())
        with pytest.raises(ClimbRefused, match=r"'gpt-9' has no price in the meter's table"):
            check_model("openai", "gpt-9", PriceTableMeter())


@pytest.mark.parametrize("target", sorted(TARGETS))
class TestFactories:
    def test_given_no_provider_when_created_then_the_target_runs_on_anthropic_as_before(
        self, installed: Path, target: str
    ) -> None:
        made = create(target, model=MODEL)
        assert (made._provider, made._key_env) == ("anthropic", "ANTHROPIC_API_KEY")

    def test_given_the_openai_provider_when_created_then_the_key_is_openais(
        self, installed: Path, target: str
    ) -> None:
        made = create(target, model=GPT_MODEL, provider="openai")
        assert (made._provider, made._key_env, made._model) == (
            "openai",
            "OPENAI_API_KEY",
            GPT_MODEL,
        )

    @pytest.mark.parametrize(
        ("options", "reason"),
        [
            ({"model": GPT_MODEL}, "'gpt-6.1-terra' is not a model of anthropic"),
            (
                {"model": MODEL, "provider": "openai"},
                "'claude-sonnet-5-5' is not a model of openai",
            ),
            ({"model": GPT_MODEL, "provider": "azure"}, "provider is anthropic or openai"),
            ({"model": "claude-opus-9"}, "'claude-opus-9' has no price in the meter's table"),
            ({"model": "gpt-5", "provider": "openai"}, "'gpt-5' has no price in the meter's table"),
        ],
    )
    def test_given_a_provider_and_model_that_do_not_match_when_created_then_it_is_refused(
        self, installed: Path, target: str, options: dict[str, object], reason: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=reason):
            create(target, **options)


#: What the carry-over stage does with a carry target: it builds the home's own tree (the base
#: surface, and the winner as built at home) with no further changes, then runs it.
CARRY_BASE = Arm(id="base@gpt", parent_id="base", kind="base", fingerprint="f")
CARRY_WINNER = Arm(id="e1-a1@gpt", parent_id="e1-a1", kind="candidate", fingerprint="f")


class TestCarryOverBuild:
    async def test_given_an_openclaw_home_when_carried_to_a_gpt_model_then_it_runs_on_openai(
        self, tmp_path: Path
    ) -> None:
        world = OpenclawWorld(tmp_path)
        target = world.target(
            "ok", model=GPT_MODEL, provider="openai", environ={"OPENAI_API_KEY": OPENAI_KEY}
        )
        variant = await target.build(world.base, CARRY_BASE, world.variant_dir)
        await target.run_case(variant, world.case(), Limits(timeout_s=60.0))
        assert world.seen()["args"]["--model"] == f"openai/{GPT_MODEL}"

    @pytest.mark.parametrize("model", [GPT_MODEL, "claude-haiku-5-5"])
    @pytest.mark.parametrize("target", ["hermes", "pi"])
    async def test_given_a_home_on_one_model_when_carried_to_another_then_it_builds_and_runs_on_it(
        self, tmp_path: Path, target: str, model: str
    ) -> None:
        world = (HermesWorld if target == "hermes" else PiWorld)(tmp_path)
        provider = "openai" if model.startswith("gpt-") else "anthropic"
        environ = (
            {"OPENAI_API_KEY": OPENAI_KEY} if provider == "openai" else {"ANTHROPIC_API_KEY": KEY}
        )
        made = world.target("ok", model=model, provider=provider, environ=environ)
        variant = await made.build(world.base, CARRY_BASE, world.variant_dir)
        winner = await made.build(world.variant_dir, CARRY_WINNER, tmp_path / "winner")
        assert winner.handle == variant.handle
        await made.run_case(variant, world.case(), Limits(timeout_s=60.0))
        if target == "hermes":
            assert yaml.safe_load(world.seen()["config"])["model"] == {
                "default": model,
                "provider": provider,
            }
        else:
            settings = json.loads(world.seen()["settings"])
            assert (settings["defaultProvider"], settings["defaultModel"]) == (provider, model)
        assert world.trace()[0]["model"] == model
