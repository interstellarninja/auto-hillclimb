"""The CI workflow runs exactly the checks AGENTS.md lists, in the same order."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


class TestChecksWorkflow:
    def test_given_the_ci_workflow_when_its_steps_are_read_then_they_are_the_agents_md_checks(
        self,
    ) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/checks.yml").read_text("utf-8"))
        steps = [s["run"] for s in workflow["jobs"]["checks"]["steps"] if "run" in s]
        agents = (ROOT / "AGENTS.md").read_text("utf-8")
        commands = re.search(r"^## Commands\n.*?^```bash\n(.*?)^```", agents, re.M | re.S)
        assert commands is not None
        assert steps == commands.group(1).splitlines()

    def test_given_the_ci_workflow_when_read_then_it_runs_python_3_12_on_linux_and_macos(
        self,
    ) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/checks.yml").read_text("utf-8"))
        job = workflow["jobs"]["checks"]
        assert (job["strategy"]["matrix"]["os"], job["env"]["UV_PYTHON"]) == (
            ["ubuntu-latest", "macos-latest"],
            "3.12",
        )

    def test_given_the_ci_workflow_when_read_then_every_action_is_pinned_to_an_exact_tag(
        self,
    ) -> None:
        workflow = yaml.safe_load((ROOT / ".github/workflows/checks.yml").read_text("utf-8"))
        uses = [s["uses"] for s in workflow["jobs"]["checks"]["steps"] if "uses" in s]
        assert [u for u in uses if not re.fullmatch(r"[\w.-]+/[\w.-]+@v\d+\.\d+\.\d+", u)] == []
