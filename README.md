# auto-hillclimb

An auto hill-climb loop for agent harnesses.

An agent harness is everything around a model that makes it an agent: its instructions, its
tool descriptions, its loop settings. Improving one is usually done by hand: change something,
run a benchmark, look at the number. `auto-hillclimb` makes that a declared, recorded,
resumable run with a hard spend cap. It does not claim to make a harness better. It makes the
attempt honest: every arm is recorded, the evaluation cannot be edited by the thing being
evaluated, and nothing is called a win unless it clears the noise.

This is a first build: a thin slice, end to end on live inference, on two different harnesses
(the hermes agent and a private reference harness) and one benchmark task. What it found is in
[`docs/notes/first-build-findings.md`](docs/notes/first-build-findings.md). Since then the
hermes adapter can race changes to hermes's own source, gated by hermes's own tests; what the
first calibration for such a race found is in
[`docs/notes/hermes-iteration-budget-calibration.md`](docs/notes/hermes-iteration-budget-calibration.md).
The design of record is [`docs/architecture.html`](docs/architecture.html).

## The loop

```
declare ─▶ baseline ─▶ ┌─ propose ─▶ check ─▶ build ─▶ cheap ─▶ full ─▶ select ─▶ record ─┐
           (twice: the │                                                                  │
           noise       └───────────────── next round, while rounds remain ◀───────────────┘
           reading)                                              │
                                              finalise (held-out set, once) ─▶ one terminal
```

- **declare**: one YAML file names the target, the surface a proposer may change, the
  benchmark, the reward and the budget. It is hashed; a later edit is refused.
- **baseline**: the unchanged harness is scored twice. How far the two runs disagree case by case
  (the mean per-case difference; with pass-or-fail cases, the share of cases that flipped) is
  the noise reading.
- **propose**: a proposer gets a temporary copy of the surface, the ledger, the judge's
  feedback and trimmed traces. It never sees the benchmark or the scorer.
- **check**: the engine, not the proposer, computes each arm's diff. An arm that leaves the
  surface, holds a symlink, changes too many files or has no manifest is refused.
- **build, cheap, full**: each arm is built and scored, with an unchanged control beside it.
- **select**: an arm wins only if it leads the base by more than the noise reading and by at
  least a declared minimum effect, and then beats the base on the held-out set when the climb
  has one.
- **record**: every attempt is one ledger row: refused, crashed, gated, timed out and
  abandoned ones too.
- **terminal**: exactly one of `reported`, `stopped` (the cap) or `failed`.

A run is a replay. Running the same command again resumes it; a recorded cell is never run
twice.

## Install

```
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy src tests && uv run pytest
```

Python 3.12 or later. The core package needs only `pydantic` and `pyyaml`, and its tests need
no network, no key and no target harness.

## The fake example

```
uv run auto-hillclimb run examples/fake_climb.yaml
uv run auto-hillclimb report runs/fake-climb
```

A fake target, a fake benchmark and a scripted proposer: a whole climb with no network and no
spend. Interrupt it and run it again to see it resume.

## Declaring a climb

```yaml
id: my-climb
target: hermes                  # fake | hermes | any registered target
benchmark: lab                  # fake | lab
proposer: claude_code           # fake | claude_code
reward_id: criterion_pass_rate
arms_per_round: 2
min_effect: 0.02                # the smallest lead that can win, whatever the noise says
surface:
  kind: hermes_home
  root: home                    # relative to this file
  include: [SOUL.md, config.yaml]
  max_files_changed: 1
budget:
  cap_usd: 6.00                 # the hard cap for the whole climb
  max_rounds: 1
  case_timeout_s: 1500
  cell_estimate_usd: 1.00       # what one cell is assumed to cost before any is measured
  cell_ceiling_usd: 1.00        # the most one cell (agent plus judge) may cost
  proposer_estimate_usd: 0.50
target_options: {model: claude-sonnet-5-5}
benchmark_options: {tag: v1.4.0, tasks: [banking-finance/<task>]}
```

Two options make a cheap first look at a new target: `noise_reading: none` scores the base arm
once (the noise is then not measured, and no arm can be selected) and `control: false` runs a
round with no unchanged control. A real declaration is `examples/lab_hermes/climb.yaml`.

```
uv run --extra anthropic auto-hillclimb run <climb.yaml> --max-cells 1   # pause after one cell
uv run auto-hillclimb report runs/<id>                                   # the scoreboard
uv run auto-hillclimb report --compare runs/<id> runs/<other>            # runs side by side
```

## Target adapters

A target adapter declares a surface, builds a variant from an arm, runs one case and cleans
up. An arm can change only what is on the surface. Two come with this repository:

- **`hermes`**, the reference adapter: the hermes agent (`NousResearch/hermes-agent`, MIT).
- **`fake`**, for tests and the example above: its harness is a text file, and what the file
  says decides the score.

| | `hermes` |
|---|---|
| Surface | `SOUL.md` (the persona, the head of the system prompt) and `config.yaml` (the toolset list, `agent.max_turns`, `agent.reasoning_effort`) |
| Not on the surface | hermes's stock system text, every tool's name, description and argument shape, the loop; the rest of `config.yaml` is pinned and a variant that changes it is refused |
| How a case runs | one child process in a throwaway home, in-process agent (no gateway), confined by the macOS sandbox |
| Deliverable | the agent writes markdown; the adapter renders `.docx` after the run |
| Cost | tokens from the home's `state.db`, priced by this project's meter |

Hermes is installed into its own environment from an export of a checkout, never globally;
`src/auto_hillclimb/adapters/targets/hermes/CLAUDE.md` has the commands, and
`examples/lab_hermes/probe_fake_key.py` checks, with a key that cannot work, that a run
registers nothing on the machine and leaves nothing behind.

### Plugging in another target

The loop names no adapter in its own code. `target: <name>` in a declaration is looked up in
the `auto_hillclimb.targets` entry-point group, and `fake` and `hermes` are registered there
by this package's own `pyproject.toml`. A target for another harness lives in its own package
and registers itself the same way:

```toml
# pyproject.toml of your package
[project]
name = "auto-hillclimb-myharness"
dependencies = ["auto-hillclimb"]

[project.entry-points."auto_hillclimb.targets"]
myharness = "auto_hillclimb_myharness:create"
```

```python
# auto_hillclimb_myharness/__init__.py
from auto_hillclimb.core.ports import Meter, TargetAdapter
from auto_hillclimb.core.types import Climb


def create(climb: Climb, meter: Meter) -> TargetAdapter:
    """Called by the composition root; `climb.target_options` holds the declaration's options."""
    return MyHarnessTarget(climb.surface, meter, model=str(climb.target_options["model"]))
```

Install it beside `auto-hillclimb` and `target: myharness` resolves; a name nobody registered
is refused with the list of registered names. `auto_hillclimb.adapters.common` holds what a
target is likely to need (a markdown-to-`.docx` renderer, a trace writer that replaces
credentials, option readers). Benchmarks and proposers plug in the same way, through
`auto_hillclimb.benchmarks` and `auto_hillclimb.proposers`.

## The LAB benchmark adapter

LAB (`harveyai/harvey-labs`, MIT) is a set of professional document tasks, each with source
documents and a rubric of pass-or-fail criteria. The adapter fetches only the tasks asked
for, at a pinned tag, outside this repository:

```
uv run auto-hillclimb bench fetch lab --tag v1.4.0 --tasks banking-finance/<task>
export ANTHROPIC_API_KEY=...
uv run --extra anthropic auto-hillclimb bench score lab --task banking-finance/<task> \
    --run-dir <a folder holding output/>
```

A case is the task's documents and an empty `output/`. The agent must write the deliverable
file the task names; a judge model then marks it one criterion at a time. `bench score`
prints an estimate first and makes no call when the estimate is over its cap. Figures from
this adapter are not comparable with published LAB figures: one judge instead of an averaged
pair, a different `.docx` reader, and no reader for `.xlsx`, `.pptx` or `.pdf` deliverables.

## The Terminal-Bench 2 benchmark adapter

Terminal-Bench 2 (`harbor-framework/terminal-bench-2`, Apache-2.0) is a set of multi-step
terminal tasks, each with a Dockerfile, an instruction and its own tests. There is no judge:
the task's tests write a reward of 1 or 0, and the reward `task_pass` is that verdict.

```
uv run auto-hillclimb bench fetch terminal-bench
uv run auto-hillclimb bench check terminal-bench --tasks sqlite-db-truncate
```

A case is a container: the adapter builds the task's image from its own Dockerfile for this
machine's architecture, starts it with the task's processor and memory limits, and hands the
target the container (`CaseInput.environment`). The target runs its agent inside; the adapter
then runs the task's tests there the way the benchmark's own runner does, reads the reward,
and removes the container. `bench check` proves a task's scorer with no agent and no model
call: the task's own solution must be marked a pass and an untouched container a fail.

Everything the adapter starts carries the label `auto-hillclimb=1`, has a memory limit and a
lifetime, and mounts no folder of this machine. The hermes target runs inside these
containers with `target_options.runs_in: container`; `examples/terminal_bench_hermes/` holds
the declarations that were run (a smoke, two calibrations, a probe under an iteration budget
and a source-arm smoke), the hermes target's notes say how its Linux runtime is built, and
`docs/notes/terminal-bench-calibration.md` says what the first calibration found. Figures
from this adapter are not comparable with published Terminal-Bench figures: the images are
rebuilt here, not the ones the authors published (those are for amd64 only), and only a
declared subset of tasks is run.

## The spend cap

One guard holds the cap. Before a cell or a proposer call starts it reserves what the call is
expected to cost, at the dearest rate measured so far; if the cap cannot cover it, the call is
not started and the climb ends `stopped`. After the call it settles at the true cost. The
baseline and the rounds can carry caps of their own. A model price is never guessed: the
price table cites the published page and the date it was read.

The key for the agent and the judge is read from the environment and is never written to the
run directory, a trace or the ledger. The proposer runs on Claude Code's own login and never
holds that key.

## Layout

```
src/auto_hillclimb/
  core/        types and ports
  engine/      the state machine, the arm check, the evaluation choke point
  strategies/  the race
  services/    budget, metering, ledger, sandbox, report
  adapters/    targets (fake, hermes), benchmarks (fake, lab, terminal_bench), proposers (fake,
               claude_code, replay),
               common (what more than one adapter needs)
  modes/       workflow
  api/         the command line and the composition root
```

Imports point down only, an adapter never imports another adapter, and the composition root
names none of them; a test enforces all three.
The rule and the invariants are in `CLAUDE.md`; each folder has its own notes.

## What this does not do yet

- **Interactive and auto modes.** Only workflow mode exists: no person in the loop, and
  nothing is promoted. A climb reports; a person decides.
- **Other topologies.** Only the race. No line, archive, frontier or arms race.
- **Red and blue routes.** Only the capabilities route is run. No attack cases, no defences.
- **A container sandbox for every benchmark.** On Terminal-Bench the hermes agent runs
  inside each task's container. On LAB the hermes child runs on this machine, confined by a
  macOS sandbox profile; that is not a container, and on another operating system that child
  is not confined at all.
- **Other adapters.** One real target here, two real benchmarks, one real proposer.
- **Promotion.** There is no `promote`: a winning arm is named in the report and nothing
  else happens.
- **A result.** The live runs used one task and one trial. That is a reading of the
  machinery, not evidence that any arm is better.
