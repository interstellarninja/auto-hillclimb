"""What each bundled target declares its harness to be made of (`Componented`)."""

from __future__ import annotations

from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.adapters.targets.fake_graph import FakeGraphTarget
from auto_hillclimb.adapters.targets.hermes import surface as hermes
from auto_hillclimb.adapters.targets.openclaw import surface as openclaw
from auto_hillclimb.adapters.targets.pi import surface as pi
from auto_hillclimb.core.types import Component, Surface


def _table(components: tuple[Component, ...]) -> list[tuple[object, ...]]:
    return [
        (c.name, c.axis, c.include, c.arm_keys, c.cost_class, c.state_class) for c in components
    ]


class TestDeclaredComponents:
    def test_given_the_fake_target_when_read_then_its_text_is_one_instruction(self) -> None:
        surface = Surface(kind="prompt", root="h", include=("prompt.txt",))
        assert _table(FakeTarget(surface).components()) == [
            ("prompt", "instruction", ("prompt.txt",), (), "none", "none")
        ]

    def test_given_the_fake_graph_target_when_read_then_its_graph_is_control_that_adds_calls(
        self,
    ) -> None:
        surface = Surface(kind="graph", root="g", include=("graph.json",))
        assert _table(FakeGraphTarget(surface).components()) == [
            ("graph", "control", ("graph.json",), (), "adds_calls", "none")
        ]

    def test_given_hermes_when_read_then_config_yaml_is_split_into_config_and_tool_set(
        self,
    ) -> None:
        assert _table(hermes.COMPONENTS) == [
            ("soul", "instruction", ("SOUL.md",), (), "none", "none"),
            ("agent", "config", ("config.yaml",), ("agent",), "none", "none"),
            ("toolsets", "tool_set", ("config.yaml",), ("platform_toolsets.cli",), "none", "none"),
            ("skills", "skill", ("skills/**",), (), "none", "none"),
            ("memory", "memory_seed", ("memory/*.md",), (), "none", "per_cell"),
            ("tool_text", "tool_text", ("tool_text.yaml",), (), "none", "none"),
        ]
        assert hermes.COMPONENTS[1].keys == {
            "agent": "arm",
            "model.default": "declaration",
            "model.provider": "declaration",
            "auth": "pinned",
            "auxiliary": "pinned",
            "telemetry": "pinned",
            "updates": "pinned",
        }

    def test_given_pi_when_read_then_settings_json_is_split_into_tool_set_and_config(
        self,
    ) -> None:
        assert _table(pi.COMPONENTS) == [
            ("prompt", "instruction", ("APPEND_SYSTEM.md", "SYSTEM.md"), (), "none", "none"),
            ("tools", "tool_set", ("settings.json",), ("defaultTools",), "none", "none"),
            ("thinking", "config", ("settings.json",), ("defaultThinkingLevel",), "none", "none"),
            ("skills", "skill", ("skills/**",), (), "none", "none"),
            ("memory", "memory_seed", ("memory/*.md",), (), "none", "per_cell"),
        ]
        owners = pi.COMPONENTS[2].keys
        assert [k for k, v in owners.items() if v == "declaration"] == [
            "defaultProvider",
            "defaultModel",
        ]

    def test_given_openclaw_when_read_then_tools_md_is_instruction_and_the_json_is_split(
        self,
    ) -> None:
        assert _table(openclaw.COMPONENTS) == [
            ("agents", "instruction", ("AGENTS.md",), (), "none", "none"),
            ("soul", "instruction", ("SOUL.md",), (), "none", "none"),
            ("tool_notes", "instruction", ("TOOLS.md",), (), "none", "none"),
            ("tools", "tool_set", ("openclaw.json",), ("tools.allow",), "none", "none"),
            (
                "thinking",
                "config",
                ("openclaw.json",),
                ("agents.defaults.thinkingDefault",),
                "none",
                "none",
            ),
            ("skills", "skill", ("skills/**",), (), "none", "none"),
            ("memory", "memory_seed", ("memory/*.md",), (), "none", "per_cell"),
        ]
        assert openclaw.COMPONENTS[4].keys["tools.deny"] == "pinned"
