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
| `async run_case(variant, case, limits) -> RunOutcome` | once per cell | run the harness on `case.prompt` (and `case.context`, `case.files`, or inside `case.container`), return the answer, usage and facts |
| `async close(variant)` | once per variant, at the end | release what `build` took; must not raise |
| `async preflight(variant)` (optional, `Preflight`) | once, on the built base, before any cell | raise `TargetError` for what would fail every cell; the climb then fails at no spend |
| `surface_sources()` (optional, `SurfaceSourced`) | once, when the climb starts, and on every resume | name where the surface's files really come from when some are laid from elsewhere than the root (a folder of the surface to a local folder); the base hash reads them there. Without it, the root alone |
| `components()` (optional, `Componented`) | once, at declare | name the pieces of the harness, each on one axis ([declaring components](#declaring-components)); without it the surface is one component on the `code` axis |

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
| `facts` | what you observed about the run, read from the run itself: counts, yes-or-no values. Shown as report columns; usable by `binds`, thresholds and fact-keyed levers. The stock facts (`STOCK_FACTS` in `adapters/common/trace.py`) are read from a trace the same way for every target; a target's own facts never take one of their names (`with_own_facts` refuses it) |

How to fail:

| Raise | When | The cell is charged |
|---|---|---|
| `TargetError(msg, usage=())` | the run failed before any model call | nothing |
| `TargetError(msg, usage=rows)` | the run failed after some calls you know | those calls, priced |
| `TargetError(msg)` or any other exception | you cannot tell what was spent | its reservation |
| `ArmRefused(msg)` in `build` | your own check of the built arm failed | nothing; the arm is recorded `refused` |
| `TargetError` in `preflight` | every cell would fail | nothing; the climb fails before any cell |

A process target follows one rule, `failed_usage` in `adapters/common/usage.py`: refused
before its child started, `usage=()`; failed after it started, the calls it was seen to make
(`usage=rows`), or with none seen, `None` and the reservation. A failed run is never charged
as free. Its trace's `outcome` record uses the same names on every target: token totals as
`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, and `usage_rows`
`per_call` or `per_run`.

The engine enforces `limits.timeout_s` by cancelling `run_case`; an adapter that starts a
process must kill it on cancellation. `limits.max_cost_usd` is the cell's ceiling: enforce it
if your harness can stop itself. `max_turns`, `max_consecutive_errors` and `max_total_errors`
come from the budget and are yours to enforce or ignore.

## A complete example

The harness here is one file, `persona.md`, used as a system prompt. The model call is a stub
so the example runs offline: replace `respond` with your harness's real call.

```python runnable
from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.common.variant import apply_arm, refuse_unless_base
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
#: The longest persona.md this harness takes; the target's own check of a built variant.
MAX_PERSONA_WORDS = 200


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
        # Copy the parent's tree to dest and lay the arm's files over it.
        apply_arm(base, arm, dest)
        # The target's own check: an arm that fails it is ArmRefused; a base that fails it
        # stays a TargetError, and the climb cannot start.
        refuse_unless_base(arm, lambda: self._check(dest))
        return Variant(arm_id=arm.id, root=str(dest))

    def _check(self, root: Path) -> None:
        words = len((root / "persona.md").read_text("utf-8").split())
        if words > MAX_PERSONA_WORDS:
            raise TargetError(f"persona.md has {words} words, over {MAX_PERSONA_WORDS}")

    async def preflight(self, variant: Variant) -> None:
        if not (Path(variant.root) / "persona.md").read_text("utf-8").strip():
            raise TargetError("persona.md is empty: every cell would fail", usage=())

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        if case.container is not None:
            # This harness runs on this machine only: refused before any call, charged nothing.
            raise TargetError("persona runs on this machine only, not in a container", usage=())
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

`run_workflow` (in `auto_hillclimb.steering.workflow`) runs a climb from Python with adapters
you construct yourself; the command line does the same after looking adapters up by name.
Here the benchmark is the fake one from `examples/fake_bench/` and the proposer is scripted.

```python runnable
import asyncio
import tempfile

import yaml

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.core.types import Climb, Manifest
from auto_hillclimb.steering.workflow import run_workflow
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
arms_per_epoch: 2
surface: {{kind: persona, root: "{root}", include: [persona.md]}}
budget: {{cap_usd: 1.0, max_epochs: 1, case_timeout_s: 10, trials: 2, cell_estimate_usd: 0.01}}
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
assert terminal.kind == "reported" and terminal.winner_id == "e1-a1"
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
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["auto-hillclimb"]

[project.entry-points."auto_hillclimb.targets"]
persona = "auto_hillclimb_persona:create"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

```python
# auto_hillclimb_persona/__init__.py: PersonaTarget, respond and MODEL from above, then
from auto_hillclimb.adapters.common.options import number_option, refuse_unknown
from auto_hillclimb.core.ports import Meter, TargetAdapter
from auto_hillclimb.core.types import Climb


def create(climb: Climb, meter: Meter) -> TargetAdapter:
    """``target: persona`` with ``target_options: {long_answer_words: 40}``."""
    options = climb.target_options
    refuse_unknown(options, ("long_answer_words",), "target_options", "persona")
    words = number_option(options.get("long_answer_words"), "long_answer_words")
    return PersonaTarget(climb.surface, long_answer_words=40 if words is None else int(words))
```

Install it into the auto-hillclimb environment, from your auto-hillclimb clone:
`uv pip install -e ../my-adapter` (the folder holding the adapter's `pyproject.toml`).
auto-hillclimb is installed from a clone, not from a package index, so the adapter's dependency
on `auto-hillclimb` resolves only because that environment already holds it. A plain `uv sync` in the clone removes packages that are not
in its lock, the adapter among them: use `uv sync --inexact`, or install the adapter again after
syncing. `uv sync` alone is enough only for entry points declared in this repository's own
`pyproject.toml`. Then `target: persona` resolves. A name nobody registered is refused with the list of
registered names; two distributions registering one name are refused too. See
[entry points](../reference/entry-points.md).

`refuse_unknown`, `number_option` and `resolve_path` (in `auto_hillclimb.adapters.common.options`)
turn a malformed option into a `ClimbRefused` before anything runs. `refuse_unknown` words a
key the adapter does not read the same on every adapter: `unknown target_options for persona:
<keys>`. In the declaration, an
option named `path` or `root`, or ending in `_path`, is resolved against the declaration's
folder.

## The shape a process target takes

A target whose harness is a program (hermes, pi, openclaw) runs one case as one child process
in a throwaway root. Three harnesses written separately, and a fourth, private one, ended up
with the same phases, so they are written once: subclass `ProcessTarget`
(`auto_hillclimb.adapters.common.process_target`) and supply five hooks, under the same names
in every target.

```
surface  ->  build  ->  launch  ->  read  ->  conclude  ->  cleanup
allow-list  copy+apply  key, root,   store +   two usage    root gone,
pinned      +refuse     guard, child stream    sources,     stale roots
settings    (_load)     (_lay_out,   (trace)   errors,      swept
                        _argv,                 facts
                        _child_env)            (_conclude)
```

| Phase | What every process target does (shared) | Hook |
|---|---|---|
| surface | an allow-list of files and a pinned config; a variant that says more is refused. Keys of the harness's config that name the model or provider are the declaration's, not the home's (below) | `_load(root)` reads the variant into the harness's home object (`surface.py`) |
| build | `apply_arm`, then `refuse_unless_base` on `_load` and, for an arm, `_refuse_owned_change`: `ArmRefused` for an arm, `TargetError` for the base | `_after_apply`, `_handle`, `_refuse_owned_change` (optional) |
| launch | the chosen provider's key (`provider`, `KEY_ENVS` in `adapters/common/providers.py`) read with `require_key` and handed to the child's environment only, and no other provider's; a root outside the run directory (`throwaway_root`); the guard scripts; the `run` trace record; one child with an environment built from nothing, confined on macOS (`confine`, `program_roots`), killed at `deadlines()`, watched against the cost ceiling (`over_ceiling`), all in `ProcessTarget._launch` | `_lay_out`, `_argv`, `_child_env` |
| read | the harness's own store of what it spent, read before the root goes; its output read line by line into trace records | the target's `usage.py` |
| conclude | usage from two sources that must agree, priced by this project's meter; the error ladder (`exit_error`: the guard, the deadline, a stop), then what the harness reported; `collect` (render, scrub, list); the stock facts and the target's own; the `outcome` record | `_conclude` |
| cleanup | the root removed and the child's whole session killed whatever happened; a run that never ended leaves a `cancelled` outcome; `close` sweeps the roots a killed process left | none |

What each bundled process target supplies:

| | hermes | pi | openclaw |
|---|---|---|---|
| surface (`surface.py`) | `SOUL.md`, `config.yaml`, `tool_text.yaml`, files under `hermes-src/` | `APPEND_SYSTEM.md`, `SYSTEM.md`, `settings.json` | `AGENTS.md`, `SOUL.md`, `TOOLS.md`, `openclaw.json` |
| build extras | the export's source and reference files; a source arm's clone, checked by hermes's own tests | none | none |
| `_lay_out` | `home/.hermes/`, `task.txt` | `home/.pi/agent/`, `sessions/` | `state/`, `task.txt`; the instruction files go into the case folder and are taken out after |
| `_argv` | `driver.py` under hermes's interpreter, with a run budget | `pi --mode json` with every extension, skill and context file off | `openclaw agent exec --isolated --json`, with a run budget |
| `_child_env` | `HERMES_HOME`; the clone first on `PYTHONPATH` | `PI_CODING_AGENT_DIR`, offline | the state folder; no respawn, no update check |
| watch | the cost ceiling over `state.db` | the cost ceiling over the stream; `max_turns` | the cost ceiling over the transcript |
| usage, two sources (`usage.py`) | `state.db` and the driver's report (and its per-call rows) | the session file and the stream | the transcript and the envelope |
| a failed run is charged | the calls seen (`state.db`, the report or the calls), else the reservation | the calls seen (session or stream), else the reservation | the calls seen (transcript or envelope), else the reservation |
| trace | the driver's records (and `ask`, `plan` from `clarify`, `todo`) | the stream's events | the transcript's messages, and the envelope |
| own facts | the iteration budget | `assistant_turns`, `tool_calls`, `turn_limit_reached`, `stop_reason` | `assistant_turns`, `tool_calls`, `tool_failures` |
| elsewhere | `runs_in: container`: the same turn inside a benchmark's container | refuses a container case | refuses a container case |

**The declaration owns the model.** `target_options.model` and `provider` choose what the
agent runs on, on every target, so one variant tree runs on the home model and on each
carry-over model alike. A harness that also names them in its own config (hermes's
`config.yaml` `model` section, pi's `settings.json` `defaultProvider` and `defaultModel`)
lists those keys as owned (`OWNED_KEYS` in its `surface.py`): `_lay_out` writes the declared
values there (and lays the file unchanged when the home already says them), and
`_refuse_owned_change` refuses an arm that changes one, with `refuse_owned_change`
(`adapters/common/variant.py`): `config.yaml: an arm may not change model.default: the model is
the declaration's (target_options.model)`. openclaw takes both on its command line and owns
no key.

A new process target copies this layout: `adapter.py` (the subclass), `factory.py` (options to
target, with `text_option`, `sandbox_option` and `tool_path`), `surface.py`, `usage.py`, and
an example `probe_fake_key.py` that calls `run_probe` (`adapters/common/probe.py`) before any
real call.

## Declaring components

A target that names the pieces of its harness implements `components()` (`Componented`): one
`Component` per piece, each with a name, an axis, the globs of its files, and optionally its
cost class, state class and owner keys. A climb's surface then opens some of them
(`surface.components`), by name or by axis, and the arm check reads every change as a change
to one of them ([components and axes](../concepts/action-space.md#components-and-axes)).

```python
from auto_hillclimb.core.types import Component

PERSONA = Component(name="persona", axis="instruction", include=("persona.md",))
SETTINGS = Component(
    name="settings",
    axis="config",
    include=("settings.json",),
    keys={"max_turns": "arm", "model": "declaration", "telemetry": "pinned"},
)
```

- A file that holds two axes (a config file with both settings and a tool list) is split by
  key: each component lists the keys an arm may change in it (owner `arm`), and the keys of
  one file never belong to two components. A changed key no opened component owns is refused.
- Keys owned by `declaration` or `pinned` are recorded for the reader; the target's own check
  at build still refuses a change to them.
- Without `components()` the surface is one component named `surface` on the `code` axis, so
  a target written before components keeps working and a climb on it names none.

## Prove it with the contract

`tests/contracts/target.py` holds what every target must do, as tests. Subclass
`TargetContract` and hand it a `TargetKit`; every bundled target's test file does. For the
persona target above, installed as `auto_hillclimb_persona`:

```python
# test_persona_contract.py, next to your adapter
from pathlib import Path

import pytest

from auto_hillclimb.core.types import Arm, CaseInput, FileChange, Surface
from auto_hillclimb_persona import MAX_PERSONA_WORDS, PersonaTarget
from tests.contracts.target import TargetContract, TargetKit

TOO_LONG = "word " * (MAX_PERSONA_WORDS + 1)


class TestPersonaTargetContract(TargetContract):
    @pytest.fixture
    def kit(self, tmp_path: Path) -> TargetKit:
        root = tmp_path / "harness"
        root.mkdir()
        (root / "persona.md").write_text("Answer the question that is asked.\n")
        surface = Surface(kind="persona", root=str(root), include=("persona.md",))
        return TargetKit(
            make=lambda: PersonaTarget(surface),
            surface=surface,
            base=root,
            dest=tmp_path / "run" / "variants" / "e1-a1",
            # An arm the target accepts, with at least one file written.
            legal=Arm(
                id="e1-a1",
                kind="candidate",
                fingerprint="f",
                files=(FileChange(path="persona.md", content="Cite sources.\n"),),
            ),
            # An arm the target's own check refuses at build (None: no such check).
            illegal=Arm(
                id="e1-a2",
                kind="candidate",
                fingerprint="g",
                files=(FileChange(path="persona.md", content=TOO_LONG),),
            ),
            # Makes the base fail that check, so the climb cannot start (None: cannot tell).
            over_broad=lambda: (root / "persona.md").write_text(TOO_LONG),
            # Words of the error that refuses a case staged in a container (None: runs it).
            host_only="this machine only",
            # A case to run for that test. CaseInput needs case_id, prompt and workdir.
            case=lambda: CaseInput(case_id="c1", prompt="What is due?", workdir=str(tmp_path)),
        )
```

The suites live in this repository's `tests/` folder, not in the installed package. Run them
from the root of your auto-hillclimb clone, with the clone on the import path and the clone's
pytest settings (`-c pyproject.toml`: the contract's tests are `async`):

```bash
PYTHONPATH=. uv run pytest -c pyproject.toml ../my-adapter/test_persona_contract.py
```

The generic tests run on every target: every surface file of the base belongs to a
component (two components share a file only by disjoint keys), each component opens by name
and by axis, the surface is the declared one, an arm's files are
laid over the base, a build is repeatable, an arm the target's own check refuses is
`ArmRefused` (with `illegal`), a base that says too much fails the climb (with
`over_broad`), `close` never raises, and a host-only target refuses a container case at no
cost (with `host_only`). A process target subclasses `ProcessTargetContract` and also hands over a `ProcessWorld`
(`tests/adapters/standin.py`): a stand-in for its harness that plays the modes `ok`, `leak`,
`hang`, `crash`, `failed`, `costly`, `launchd`, `escape`, `plain_docx` and `mismatch`. It
then inherits the process tests: the key never in a trace or a file, the deadline and a
cancel kill the whole tree, the cost ceiling stops the run, a crash and the guard fail the
cell, the sandbox refuses reads and writes outside, a temp folder in the run directory is
refused, stale roots are swept, and `.docx` deliverables are rendered.

## Checklist

- [ ] `surface()` returns the declared surface unchanged.
- [ ] `components()`, when given, covers every surface file and names each axis truthfully.
- [ ] `build` is repeatable, deletes on `content: None`, and leaves a whole harness in `dest`.
- [ ] `run_case` reports `cost_usd`, or usage under a model the price table lists.
- [ ] Facts come from the run, never from the model's account of itself.
- [ ] A failure that knows its spend raises `TargetError(..., usage=rows)`.
- [ ] Anything started is stopped on cancellation; `close` never raises.
- [ ] The key is read from the environment and never written to the variant, a trace or the
      run directory. `adapters/common/trace.py` writes traces with credentials replaced.
- [ ] Untrusted runs are confined: see [running live safely](running-live.md).
- [ ] A subclass of `TargetContract` passes.
