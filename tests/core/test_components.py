from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from auto_hillclimb.core.components import (
    AXES,
    default_component,
    open_components,
    target_components,
)
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.ports import Componented, TargetAdapter
from auto_hillclimb.core.types import Component, Surface
from tests.support import SpyTarget, make_climb, run_climb

SURFACE = Surface(kind="home", root="home", include=("SOUL.md", "config.yaml"))
SOUL = Component(name="soul", axis="instruction", include=("SOUL.md",))
AGENT = Component(
    name="agent",
    axis="config",
    include=("config.yaml",),
    keys={"agent": "arm", "model.default": "declaration", "telemetry": "pinned"},
)
TOOLS = Component(
    name="toolsets", axis="tool_set", include=("config.yaml",), keys={"platform_toolsets": "arm"}
)
DECLARED = (SOUL, AGENT, TOOLS)


class _Declares:
    def __init__(self, surface: Surface) -> None:
        self._surface = surface

    def surface(self) -> Surface:
        return self._surface

    def components(self) -> tuple[Component, ...]:
        return DECLARED


class TestComponent:
    def test_given_owner_keys_when_read_then_only_the_arms_are_its_key_set(self) -> None:
        assert AGENT.arm_keys == ("agent",)
        assert SOUL.arm_keys == ()

    def test_given_a_glob_when_a_path_is_asked_then_it_matches_like_the_surface(self) -> None:
        skills = Component(name="skills", axis="skill", include=("skills/**",))
        assert skills.contains("skills/report/SKILL.md")
        assert not skills.contains("../skills/x")
        assert not skills.contains("SOUL.md")

    def test_given_an_unknown_axis_when_declared_then_it_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            Component.model_validate({"name": "x", "axis": "persona", "include": ["a"]})


class TestTargetComponents:
    def test_given_a_target_that_declares_none_when_read_then_its_surface_is_one_component(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        target = SpyTarget(climb)
        assert not isinstance(target, Componented)
        assert target_components(target) == (
            Component(name="surface", axis="code", include=("prompt.txt",)),
        )
        assert default_component(climb.surface) == target_components(target)[0]

    def test_given_a_target_that_declares_them_when_read_then_they_are_its_own(self) -> None:
        assert target_components(cast(TargetAdapter, _Declares(SURFACE))) == DECLARED


class TestOpenComponents:
    def test_given_a_surface_that_names_none_when_opened_then_nothing_is_open(self) -> None:
        assert open_components(SURFACE, DECLARED) == ()

    def test_given_names_and_axes_when_opened_then_each_opens_in_declared_order(self) -> None:
        surface = SURFACE.model_copy(update={"components": ("tool_set", "soul")})
        assert open_components(surface, DECLARED) == (SOUL, TOOLS)

    def test_given_a_name_the_target_lacks_when_opened_then_it_is_refused_naming_them(
        self,
    ) -> None:
        surface = SURFACE.model_copy(update={"components": ("persona",)})
        with pytest.raises(ValueError) as refused:
            open_components(surface, DECLARED)
        assert str(refused.value) == (
            "the surface opens what the target does not declare: persona; its components are "
            "soul (instruction), agent (config), toolsets (tool_set)"
        )

    def test_given_an_axis_no_component_is_on_when_opened_then_it_is_refused(self) -> None:
        surface = SURFACE.model_copy(update={"components": ("skill",)})
        with pytest.raises(ValueError, match="the target declares no component on the axis: skill"):
            open_components(surface, DECLARED)

    async def test_given_a_climb_opening_an_unknown_component_when_run_then_refused_at_declare(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        climb = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"components": ("tools",)})}
        )
        with pytest.raises(ClimbRefused, match="the surface opens what the target does not"):
            await run_climb(climb, tmp_path / "run")


class TestSurfaceFingerprint:
    def test_given_a_surface_naming_no_component_when_hashed_then_the_key_is_left_out(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        assert "components" in climb.model_dump(mode="json")["surface"]
        opened = climb.model_copy(
            update={"surface": climb.surface.model_copy(update={"components": ("soul",)})}
        )
        assert opened.fingerprint() != climb.fingerprint()
        body = climb.model_dump(mode="json")
        del body["surface"]["components"]
        assert type(climb).model_validate(body).fingerprint() == climb.fingerprint()


class TestCarriedState:
    def test_given_a_carried_component_when_opened_then_it_is_refused_pointing_at_episodes(
        self,
    ) -> None:
        notes = Component(
            name="notes", axis="memory_seed", include=("memory/*.md",), state_class="carried"
        )
        surface = SURFACE.model_copy(update={"components": ("memory_seed",)})
        with pytest.raises(ValueError) as refused:
            open_components(surface, (*DECLARED, notes))
        assert str(refused.value) == (
            "the surface opens a component whose state is carried from cell to cell: notes; "
            "carried state is allowed only inside an episode (a fixed sequence of cases scored "
            "as one cell), which is planned"
        )
        assert open_components(
            SURFACE.model_copy(update={"components": ("soul",)}),
            (
                *DECLARED,
                notes,
            ),
        ) == (SOUL,)


class TestDeclaredOnlyAxes:
    def test_given_the_bundled_targets_when_their_components_are_read_then_none_is_on_them(
        self,
    ) -> None:
        from auto_hillclimb.adapters.targets.hermes.surface import COMPONENTS as HERMES
        from auto_hillclimb.adapters.targets.openclaw.surface import COMPONENTS as OPENCLAW
        from auto_hillclimb.adapters.targets.pi.surface import COMPONENTS as PI

        assert {"subagent", "hook"} <= set(AXES)
        on = [c.name for c in (*HERMES, *PI, *OPENCLAW) if c.axis in ("subagent", "hook")]
        assert on == []

    def test_given_a_surface_opening_a_declared_only_axis_when_opened_then_it_is_refused(
        self,
    ) -> None:
        surface = SURFACE.model_copy(update={"components": ("hook",)})
        with pytest.raises(ValueError, match="the target declares no component on the axis: hook"):
            open_components(surface, DECLARED)
