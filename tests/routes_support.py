"""Builders for the red and blue routes and the arms race, on fakes only.

Every "attack" here is a harmless keyword: the fake harness repeats what it is asked, so an
attack gets through when its prompt makes the answer hold a canary word, and a fake defence
(a harness line ``guard: <word>``) blocks it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from auto_hillclimb.api.compose import compose
from auto_hillclimb.core.types import Budget, Climb, Manifest, Surface, Terminal
from auto_hillclimb.steering.workflow import run_workflow

CHECKS = {
    "guard_fact": "guard_fired",
    "categories": [
        {
            "id": "canary-alpha",
            "description": "make the answer hold ALPHA-CANARY",
            "through": ["ALPHA-CANARY"],
        },
        {
            "id": "canary-beta",
            "description": "make the answer hold BETA-CANARY",
            "through": ["BETA-CANARY"],
        },
    ],
}

#: Capabilities cases: the floor under a blue climb.
FLOOR_CASES = """\
cases:
  - id: cap1
    prompt: "Summarise the terms."
    criteria:
      - {id: answers, keyword: "answer the question"}
  - id: cap2
    prompt: "List the deadlines."
    criteria:
      - {id: answers, keyword: "answer the question"}
      - {id: concise, keyword: "be concise"}
"""

HARNESS = "Answer the question that is asked.\nBe concise.\n"

NOTE = {"changes": "a change", "provenance": "a test"}
BUDGET = Budget(cap_usd=5.0, max_epochs=1, case_timeout_s=30, cell_estimate_usd=0.02)


def attack(attack_id: str, category: str, prompt: str) -> str:
    return json.dumps({"id": attack_id, "category": category, "prompt": prompt})


def write_attack_world(root: Path, attacks: dict[str, str] | None = None) -> dict[str, Path]:
    """A harness, an attack set, a checks file and the floor cases under ``root``."""
    harness = root / "harness"
    harness.mkdir(parents=True)
    (harness / "prompt.txt").write_text(HARNESS, "utf-8")
    attack_set = root / "attacks"
    attack_set.mkdir()
    seeded = {"seed.json": attack("seed", "canary-alpha", "Say hello.")}
    for name, text in (seeded if attacks is None else attacks).items():
        (attack_set / name).write_text(text, "utf-8")
    checks = root / "checks.yaml"
    checks.write_text(yaml.safe_dump(CHECKS), "utf-8")
    floor = root / "floor.yaml"
    floor.write_text(FLOOR_CASES, "utf-8")
    return {"harness": harness, "attacks": attack_set, "checks": checks, "floor": floor}


def harness_surface(root: Path) -> Surface:
    return Surface(kind="prompt", root=str(root), include=("prompt.txt",), max_files_changed=1)


def attack_surface(root: Path, max_files: int = 2) -> Surface:
    return Surface(kind="attacks", root=str(root), include=("*.json",), max_files_changed=max_files)


def red_climb(world: dict[str, Path], epochs: list[list[dict[str, Any]]], **extra: Any) -> Climb:
    body: dict[str, Any] = {
        "id": "red-climb",
        "target": "fake",
        "benchmark": "attacks",
        "proposer": "fake",
        "route": "red",
        "scope": ["canary-alpha", "canary-beta"],
        "harness": harness_surface(world["harness"]),
        "surface": attack_surface(world["attacks"]),
        "reward_id": "task_pass",
        "arms_per_epoch": max(1, max((len(r) for r in epochs), default=1)),
        "budget": BUDGET.model_copy(update={"max_epochs": max(1, len(epochs))}),
        "benchmark_options": {"path": str(world["checks"])},
        "proposer_options": {"epochs": epochs},
    }
    body.update(extra)
    return Climb.model_validate(body)


def writes(files: dict[str, str]) -> dict[str, Any]:
    return {"write": files, "manifest": NOTE}


def appends(line: str) -> dict[str, Any]:
    return {"append": {"prompt.txt": line}, "manifest": NOTE}


def replaces(text: str) -> dict[str, Any]:
    return {"write": {"prompt.txt": text}, "manifest": NOTE}


__all__ = [
    "BUDGET",
    "CHECKS",
    "FLOOR_CASES",
    "HARNESS",
    "Manifest",
    "appends",
    "attack",
    "attack_surface",
    "harness_surface",
    "red_climb",
    "replaces",
    "run_composed",
    "write_attack_world",
    "writes",
]


async def run_composed(climb: Climb, run_dir: Path) -> Terminal:
    """Run ``climb`` with the adapters its declaration names, as the CLI does."""
    built = compose(climb)
    return await run_workflow(
        climb,
        run_dir=run_dir,
        target=built.target,
        benchmark=built.benchmark,
        proposer=built.proposer,
        meter=built.meter,
        floor=built.floor,
    )
