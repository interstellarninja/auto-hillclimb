# auto-hillclimb

An auto hill-climb loop for agent harnesses: declare a climb, score the
baseline twice, then rounds of propose, check, build, cheap stage, full stage, select and
record, under a hard spend cap, ending in exactly one terminal. The design of record is
`docs/architecture.html`.

## Layering rule

Imports point down only:

```
api  →  modes  →  engine · strategies · services · adapters  →  core
```

| Layer | May import |
|---|---|
| `core` | nothing internal |
| `engine` | `core` |
| `strategies` | `core` |
| `services` | `core` (and each other) |
| `adapters` | `core` and `adapters/common`; **an adapter never imports another adapter** |
| `modes` | `core`, `engine`, `strategies`, `services` |
| `api` | everything (the composition root) |

`tests/test_layering.py` enforces this with `ast`. Nothing below `modes` knows which mode is
running. `adapters/common` holds what more than one adapter needs and imports no adapter.

## How an adapter is found

The composition root (`api/compose.py`) names no adapter. A declaration's `target`,
`benchmark` and `proposer` are looked up by name in three entry-point groups:
`auto_hillclimb.targets`, `auto_hillclimb.benchmarks` and `auto_hillclimb.proposers`. Each
entry names a factory called with the climb and the meter (`TargetFactory`,
`BenchmarkFactory`, `ProposerFactory` in `core/ports.py`). This package registers its own
adapters that way in `pyproject.toml`; another distribution registers its own under the same
groups. A name nobody registered is refused with the registered names. After a change to the
entry points, `uv sync` installs them.

## Invariants (each held in code and by a test)

- The evaluation is frozen: the proposer's working copy holds only the surface; the engine
  computes every diff; benchmark and scorer hashes are re-verified before each stage. The
  scorer hash covers the benchmark's judge (model, prompt) and rubric text as well as the reward.
- Every attempt is one ledger row: a refused arm, a crash, a failed gate and a timeout too,
  and an arm the climb ended on before it was staged (`abandoned`).
- One choke point (`engine/runner.py`) reserves spend before a cell and settles after it at
  the cell's true cost. A cell over its ceiling is flagged; spend past the cap ends the climb
  as `stopped`.
- A baseline and a noise reading come before any arm is scored. The noise reading is read case
  by case (`core/aggregate.case_disagreement`: the mean per-case difference between the base
  and its repeat), never as the difference of their means. A winner must lead by more than
  the noise reading and by at least the declared minimum effect, and then beat the base on
  the held-out set when there is one; a round's selection the held-out set does not repeat
  ends the climb with no winner and says so.
- Exactly one terminal: `reported`, `stopped` or `failed`.

## How a run resumes

A run is a replay. The machine always walks from the start; a recorded cell is never run
again (`cases.jsonl`, keyed by arm, case, trial), a recorded proposal is never asked for again
(`state.json`), and an attempt's ledger row is written once. Nothing else is remembered, so an
interrupted climb and an uninterrupted one write the same ledger.

## Conventions

- Python >= 3.12, `from __future__ import annotations`, pydantic v2 models at every boundary
  (frozen where sensible), ports as `typing.Protocol`.
- Every package folder has a `CLAUDE.md`: Purpose, What lives here, Does not own, Allowed
  imports, Status.
- Comments only for a non-obvious invariant. No history in comments.
- Tests: one class per subject, methods named `test_given_<state>_when_<action>_then_<outcome>`,
  asserting full values.
- A file adapted from `deepgym` says so in one line. Nothing is imported from it.
- A model price is never guessed: `services/metering.py` cites the published page and date.
- Optional extras: `[anthropic]` is the LAB judge's client. The core package installs and
  tests without it; `uv run --extra anthropic ...` adds it for a live run.
- `run --max-cells N` pauses a climb, with no terminal, after N new cells; the next run
  resumes. The budget can cap the baseline and the rounds apart (`baseline_cap_usd`,
  `rounds_cap_usd`).
- A cheap declaration for a first look at a new target: `noise_reading: none` scores the base
  arm once (the noise is then not measured and no arm can be selected) and `control: false`
  runs a round with no unchanged control. Both are off by default.
- Repeats scored as reliability, declared: `aggregate: pass_hat_k` makes an arm's score pass^k (per case the lowest reward over its `trials`, then the mean over cases) for the noise reading, the gates and the lead; `group_key: <case metadata key>` groups cases (a rule, a skill) and makes an arm that falls below the base on any group ineligible. The report then adds a per-group table of pass^k and the single-run rate.
- A race in two stages, declared: `cheap_gate_over_base: true` sends an arm to the full
  stage only when its cheap-stage reward beats the base's on the same cases;
  `cheap_carries: {a3: [a1, a2]}` sends the named slots' arms on with a slot that passed (the
  parts of a combined arm); `comparison_slots: [a4]` names slots whose arms are run and
  reported and never selected. All three are off by default.
- `report --compare <run_dir> <run_dir>` prints runs side by side, one line per arm.
- `replay <run_dir> ...` recomputes recorded climbs' decisions (noise, each round's selection,
  the held-out check, the terminal) under the rule each was run with and under today's, at no
  spend. It exits 4 when the recorded rule does not reproduce a record. A change to selection
  or noise is proved by replaying saved ledgers before it is merged.
- A target may check an arm itself when it builds it. A failed check raises `ArmRefused`: the
  arm is recorded as refused and never run. What a passed check found is the row's `checks`.
- A crashed cell is charged what it is known to have used. A case that could not be staged
  costs nothing (the target was never called); a target that fails knowing its model calls
  raises `TargetError(..., usage=rows)`, an empty tuple when it made none. Only a timeout or a
  failure with unknown usage is charged its reservation (`cost_estimated`).
- A cell whose run ended and whose scoring did not (a judge with no verdict) is
  `inconclusive`: it has no reward and is left out of the score. An arm is crashed at a stage
  only when more than `max_inconclusive_share` of its cells there are inconclusive (default
  0.05); within it the ledger row's reason lists them.
- A climb about one mechanism can say how to see it come into play: `binds: {fact:
  budget_reached, min_share: 0.5}` ends the climb after the baseline, reported with no round
  run, unless the target reported that fact as true on at least that share of the base arm's
  cells. Arms that change a mechanism the base never reaches cannot differ.
- A case found defective leaves a frozen set by declaration, never by editing the set:
  `quarantine: {case_id: reason}` keeps it from being staged, scored or shown, and the climb
  is run on a new case set (`Climb.case_set_hash`, in the report). Added to a climb already
  running, it is a changed declaration and is refused.
- A climb may say how its reward is verified (`verifier`: `test`, `code_check`,
  `judge_calibrated_blind`, `judge_calibrated_unblind`, `judge_uncalibrated`). The keep rule
  then adds the class's margin to both the noise reading and the minimum effect a winner must
  clear (defaults 0, 0, 0.02, 0.05, 0.10; `verifier_margins` overrides them). Undeclared, no
  margin is added. `replay --verifier CLASS` reads an old climb as if it had declared one.
- Failure routing, declared: `failure_routing: {...}` routes each failed case before each
  proposer call to `harness` (an arm can fix it), `context`, `case_defect` or `train`
  (`core/routing.py`). Only `harness` cases reach the proposer's working copy; the others are
  queued in `queues/<route>.jsonl`, and a training candidate's cells are exported to
  `queues/train-rollouts.jsonl`. Deterministic signals come first; a classifier registered
  under `auto_hillclimb.failure_classifiers` is asked only about the cases they leave. The
  climb routes once more over every cell at its end. `route <run_dir>` shows how a recorded
  climb's failures route, with no inference. Every cell's answer is kept in `outputs/`.
- Carry-over, declared: `carry_over: {models: {label: {target_options, cell_estimate_usd}},
  split}`. Once a winner is kept (after the held-out check), base and winner are run again on
  each model (arms `base@label`, `<winner>@label`, stage `carry_over`), out of the same cap.
  Each model's verdict is `carries` when the lead there clears the home bar (noise reading
  and minimum effect, each raised by the verifier margin), else `model_specific`, or
  `not_measured`; it is in the state and the report. The cap running out ends the stage, not
  the climb. `run` prints the estimate first: 2 arms x cases x trials x cell estimate, per
  model (`core/carry.py`).
- Late outcomes: `outcome <run_dir> --arm --case --trial --reward --source [--at] [--note]`
  attaches what became of a recorded cell after the climb (`outcomes.jsonl`, with its source
  and time). It is refused on a climb with no terminal or a cell the climb never ran; the
  report shows it beside the original reward, and `cases.jsonl` is never rewritten.
- `import-traces <traces.jsonl> <out_dir>` turns a deployed agent's traces with outcomes
  into a frozen case set (`services/traces.py`): `cases.jsonl` and a manifest with its hash.
  A folder once written is not overwritten with different cases. No benchmark reads such a
  set yet.
- A target may check the built base arm once before any cell (`core/ports.Preflight`:
  `async def preflight(variant)`), for what would fail every cell: a setting its model
  refuses, a reader that is not installed. A `TargetError` there fails the climb at no spend.
- A target may report facts about a run (`RunOutcome.facts`): counts and yes-or-no readings
  taken from the run itself. The report prints them as columns, one line per run.
- A benchmark may stage a case in a container instead of a folder (`CaseInput.environment`):
  it starts the container in `stage`, runs the task's own tests in it in `score`, and removes
  it in `release`, which the runner calls for every staged case, after a crash, a timeout or
  a cancellation too. The target runs its agent inside. What both need of the Docker command
  line is in `adapters/common/docker.py`: every container is labelled, limited in memory and
  lifetime, and mounts no folder of this machine; no command is given a credential.
- A test that needs a Docker daemon is marked `docker` and skipped when there is none.
- The owner's part in a round: `run --review` pauses once a round's arms are built and before
  any is run; `run --refuse ARM=REASON` refuses an arm after reading its diff (kept in the
  state); `run --last-round N` ends the climb after round N. `judge_reasons: false` keeps the
  judge's reasons out of the proposer's working copy; `surface.reference` names files the
  proposer may read and not change; earlier arms' diffs are in its `attempts/`.

## Checks

```
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
```
