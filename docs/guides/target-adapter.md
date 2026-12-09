# Writing a target adapter

A target adapter puts your harness behind four methods: say what may change, build a variant
from an arm, run one case, clean up. This guide writes a complete one, runs a climb on it with
no network, and then packages it so `target: <name>` in a declaration finds it.

The port is `TargetAdapter` in `src/auto_hillclimb/core/ports.py`; every method and type is in
the [ports reference](../reference/ports.md). Terms are in the
[vocabulary](../concepts/vocabulary.md).

## The contract

| Method | Called | Must |
|---|---|---|
| `surface() -> Surface` | once, at declare | return exactly the climb's declared surface; a difference refuses the climb |
| `async build(base, arm, dest) -> Variant` | once per arm per run | copy the tree at `base` into `dest`, apply `arm.files` (a `content` of `None` deletes the file), and return a `Variant` whose `root` mirrors `surface.root`. Be repeatable: arms are rebuilt on every resume |
| `async run_case(variant, case, limits) -> RunOutcome` | once per cell | run the harness on `case.prompt` (and `case.context`, `case.files`, or inside `case.environment`), return the answer, usage and facts |
| `async close(variant)` | once per variant, at the end | release what `build` took; must not raise |
| `async preflight(variant)` (optional, `Preflight`) | once, on the built base, before any cell | raise `TargetError` for what would fail every cell; the climb then fails at no spend |

What `build` receives as `base`: the surface root for the base arm and controls' ancestors,
otherwise the **parent's variant root**. So a variant folder must hold the whole harness the
next arm is built on, not only the changed files.

What `run_case` must report, and what the engine does with it:

| `RunOutcome` field | Meaning |
|---|---|
| `output` | the answer the benchmark scores; also saved under `outputs/` |
| `artifacts` | paths of files the run produced |
| `usage` | one `UsageRow` per model call (model, role, tokens) |
| `cost_usd` | the run's cost when you know it; `None` makes the engine price `usage` from its price table, which knows only a few models |
| `trace_path` | a JSON-lines trace; the proposer gets it trimmed |
| `facts` | what you observed about the run, read from the run itself: counts, yes-or-no values. Shown as report columns; usable by `binds`, thresholds and fact-keyed levers |

How to fail:

| Raise | When | The cell is charged |
|---|---|---|
| `TargetError(msg, usage=())` | the run failed before any model call | nothing |
| `TargetError(msg, usage=rows)` | the run failed after some calls you know | those calls, priced |
| `TargetError(msg)` or any other exception | you cannot tell what was spent | its reservation |
| `ArmRefused(msg)` in `build` | your own check of the built arm failed | nothing; the arm is recorded `refused` |
| `TargetError` in `preflight` | every cell would fail | nothing; the climb fails before any cell |

The engine enforces `limits.timeout_s` by cancelling `run_case`; an adapter that starts a
process must kill it on cancellation. `limits.max_cost_usd` is the cell's ceiling: enforce it
if your harness can stop itself. `max_turns`, `max_consecutive_errors` and `max_total_errors`
come from the budget and are yours to enforce or ignore.

## A complete example

The harness here is one file, `persona.md`, used as a system prompt. The model call is a stub
so the example runs offline: replace `respond` with your harness's real call.

```python runnable
from __future__ import annotations

import shutil
from pathlib import Path

from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.types import (
    Arm,
    CaseInput,
    Limits,
    RunOutcome,
    Surface,
    UsageRow,
    Variant,
)

MODEL = "stub-model"
#: USD per million tokens, input and output. Report cost yourself for a model the loop's
#: price table does not list.
PRICE = (1.0, 5.0)


def respond(system: str, prompt: str) -> tuple[str, int, int]:
    """Stands in for one model call: the answer, input tokens, output tokens."""
    answer = f"{system.strip()}\n\nCase: {prompt}"
    return answer, len(system.split()) + len(prompt.split()), len(answer.split())


class PersonaTarget:
    """A harness whose surface is persona.md, its system prompt."""

    def __init__(self, surface: Surface, *, long_answer_words: int = 40) -> None:
        self._surface = surface
        self._long = long_answer_words

    def surface(self) -> Surface:
        return self._surface

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(base, dest)
        for change in arm.files:
            path = dest / change.path
            if change.content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(change.content, "utf-8")
        return Variant(arm_id=arm.id, root=str(dest))

    async def preflight(self, variant: Variant) -> None:
        if not (Path(variant.root) / "persona.md").read_text("utf-8").strip():
            raise TargetError("persona.md is empty: every cell would fail", usage=())

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        system = (Path(variant.root) / "persona.md").read_text("utf-8")
        answer, tokens_in, tokens_out = respond(system, case.prompt)
        words = len(answer.split())
        return RunOutcome(
            output=answer,
            usage=(UsageRow(model=MODEL, input_tokens=tokens_in, output_tokens=tokens_out),),
            cost_usd=(tokens_in * PRICE[0] + tokens_out * PRICE[1]) / 1_000_000,
            facts={"words": words, "long_answer": words > self._long},
        )

    async def close(self, variant: Variant) -> None:
        return None
```

## Run a climb on it

`run_workflow` (in `auto_hillclimb.modes.workflow`) runs a climb from Python with adapters
you construct yourself; the command line does the same after looking adapters up by name.
Here the benchmark is the fake one from `examples/fake_bench/` and the proposer is scripted.

```python runnable
import asyncio
import tempfile

import yaml

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.core.types import Climb, Manifest
from auto_hillclimb.modes.workflow import run_workflow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing

work = Path(tempfile.mkdtemp())
root = work / "harness"
root.mkdir()
(root / "persona.md").write_text("Answer the question that is asked.\n", "utf-8")

climb = Climb.model_validate(
    yaml.safe_load(f"""
id: persona-climb
target: persona
benchmark: fake
proposer: fake
reward_id: criterion_pass_rate
arms_per_round: 2
surface: {{kind: persona, root: "{root}", include: [persona.md]}}
budget: {{cap_usd: 1.0, max_rounds: 1, case_timeout_s: 10, trials: 2, cell_estimate_usd: 0.01}}
""")
)

why = Manifest(changes="Ask for citations", provenance="judge feedback: cites fails everywhere")
proposer = FakeProposer(
    [[ScriptedArm(append={"persona.md": "Always cite sources."}, manifest=why)]]
)
# The fake benchmark's judge reports tokens under "fake-model"; price it for this run.
meter = PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)})

terminal = asyncio.run(
    run_workflow(
        climb,
        run_dir=work / "runs" / climb.id,
        target=PersonaTarget(climb.surface),
        benchmark=FakeBenchmark(Path("examples/fake_bench/cases.yaml")),
        proposer=proposer,
        meter=meter,
    )
)
print(terminal)
assert terminal.kind == "reported" and terminal.winner_id == "r1-a1"
```

The report shows the facts as columns, one line per run:

```python runnable
from auto_hillclimb.services.report import report_run

text = report_run(work / "runs" / climb.id)
assert "long_answer" in text
print(text)
```

## Package it

A target lives in its own distribution and registers a factory under the
`auto_hillclimb.targets` entry-point group. The factory is called with the climb and the
meter; `climb.target_options` holds the declaration's options.

```toml
# pyproject.toml of your package
[project]
name = "auto-hillclimb-persona"
dependencies = ["auto-hillclimb"]

[project.entry-points."auto_hillclimb.targets"]
persona = "auto_hillclimb_persona:create"
```

```python
# auto_hillclimb_persona/__init__.py
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.core.ports import Meter, TargetAdapter
from auto_hillclimb.core.types import Climb


def create(climb: Climb, meter: Meter) -> TargetAdapter:
    """``target: persona`` with ``target_options: {long_answer_words: 40}``."""
    options = climb.target_options
    refuse_unknown(options, ("long_answer_words",), "target_options for persona")
    words = number_option(options.get("long_answer_words"), "long_answer_words")
    return PersonaTarget(climb.surface, long_answer_words=40 if words is None else int(words))
```

Install it beside `auto-hillclimb` (`uv pip install -e .`, or `uv sync` after changing entry
points) and `target: persona` resolves. A name nobody registered is refused with the list of
registered names; two distributions registering one name are refused too. See
[entry points](../reference/entry-points.md).

`refuse_unknown`, `number_option` and `resolve_path` (in `auto_hillclimb.adapters.common.options`)
turn a malformed option into a `ClimbRefused` before anything runs. In the declaration, an
option named `path` or ending in `_path` is resolved against the declaration's folder.

## Checklist

- [ ] `surface()` returns the declared surface unchanged.
- [ ] `build` is repeatable, deletes on `content: None`, and leaves a whole harness in `dest`.
- [ ] `run_case` reports `cost_usd`, or usage under a model the price table lists.
- [ ] Facts come from the run, never from the model's account of itself.
- [ ] A failure that knows its spend raises `TargetError(..., usage=rows)`.
- [ ] Anything started is stopped on cancellation; `close` never raises.
- [ ] The key is read from the environment and never written to the variant, a trace or the
      run directory. `adapters/common/trace.py` writes traces with credentials replaced.
- [ ] Untrusted runs are confined: see [running live safely](running-live.md).
