# Ports and protocols

The engine speaks only these protocols (`src/auto_hillclimb/core/ports.py`); adapters and
services implement them. Each is a `typing.Protocol`, so an implementation needs the methods,
not a base class. Types are in `core/types.py` unless named otherwise; the
[run directory reference](run-directory.md) lists their fields.

```
           api (composition root: finds adapters by name)
            │
          modes (workflow)
            │
  engine ── strategies ── services          adapters
    │           │            │                 │
    └───────────┴────── core: types + ports ◀──┘
```

## Implemented by adapters

### TargetAdapter

One harness being improved. Guide: [writing a target adapter](../guides/target-adapter.md).

| Method | Contract |
|---|---|
| `surface() -> Surface` | the surface it exposes; must equal the declared one |
| `async build(base: Path, arm: Arm, dest: Path) -> Variant` | make `arm` runnable in `dest`: the tree at `base` (its parent's variant root, or the surface root for the base) with `arm.files` applied. `ArmRefused` refuses the arm; any other error records it `crashed` at `build` |
| `async run_case(variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome` | run one case. The engine enforces `limits.timeout_s` by cancelling. Raise `TargetError(..., usage=rows)` to say what a failed run spent |
| `async close(variant: Variant) -> None` | release what `build` took; called for every variant at the end |

### Preflight

Optional, checked with `isinstance` (`runtime_checkable`).

| Method | Contract |
|---|---|
| `async preflight(variant: Variant) -> None` | check the built base once, before any cell, for what would fail every cell. `TargetError` fails the climb at no spend |

### BenchmarkAdapter

One task set and its scorer. Guide: [writing a benchmark adapter](../guides/benchmark-adapter.md).

| Method | Contract |
|---|---|
| `cases(split: Split) -> Sequence[Case]` | `full` includes the `cheap` cases; `held_out` is disjoint from both |
| `stage(case: Case, workdir: Path) -> CaseInput` | lay a case out; may block (called off the event loop) |
| `async score(case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore` | mark one run; `limits.max_cost_usd` is what is left for judging. Raising makes the cell `inconclusive` |
| `release(staged: CaseInput) -> None` | give back what `stage` took; called once for every staged case, whatever happened; must not raise |
| `content_hash() -> str` | the identity of the task set |
| `scorer_hash() -> str` | the identity of how a run is marked |

### Proposer

Guide: [writing or swapping a proposer](../guides/proposer.md).

| Method | Contract |
|---|---|
| `async propose(workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult` | edit up to `n` slots under `workcopy/arms` and write each one's manifest. Raising gives the round no arms |

### FailureClassifier

| Method | Contract |
|---|---|
| `async classify(case_id: str, cells: Sequence[CaseResult]) -> FailureRoute, Classification or None` | asked only about failed cases the deterministic signals leave open, with every scored cell of the case; `None` is no opinion. A classifier that calls a model returns a `Classification` (`route`, `usage`, `cost_usd`) so its cost is charged to the cap |

### Factories

What an entry point names ([entry points](entry-points.md)). Each is called once by the
composition root with the climb and the meter.

| Type | Signature |
|---|---|
| `TargetFactory` | `(Climb, Meter) -> TargetAdapter` |
| `BenchmarkFactory` | `(Climb, Meter) -> BenchmarkAdapter` |
| `ProposerFactory` | `(Climb, Meter) -> Proposer` |
| `ClassifierFactory` | `(Climb, Meter) -> FailureClassifier` |

The target factory is called once more per carry-over model, with that model's options merged
into `climb.target_options`.

## Implemented by the loop

These are ports so the engine can be tested with stand-ins. The loop's own implementation is
named; replacing one is not a supported extension point before 1.0.

| Port | Implementation | Methods |
|---|---|---|
| `SearchStrategy` | `strategies/race.RaceStrategy` | `plan(pool, round) -> RoundPlan`; `select(pool, attempts, noise_floor) -> Selection` |
| `LedgerStore` | `services/ledger.FileLedger` | `declare`, `load_state`, `save_state`, `case_results`, `append_case`, `rows`, `record`, `event`, `save_arm`, `load_arm`, `save_session`, `save_output`, `load_output`, `queue`, `export_rollouts`, `variant_dir`, `cell_dir`, `finish` |
| `Sandbox` | `services/sandbox.DirSandbox` | `open(base, surface, slots, rows, results, attempts, notes) -> Workcopy`; `collect(workcopy, parent, ids) -> Sequence[Arm]`; `close(workcopy)` |
| `Meter` | `services/metering.PriceTableMeter` | `cost(rows: Sequence[UsageRow]) -> float` |
| `SpendGate` | `services/budget.BudgetGuard` | `cap_usd`, `spent_usd`, `reserve(key) -> Reservation or None`, `settle(reservation, actual_usd)`, `release(reservation)` |

## Running a climb from Python

```python
from auto_hillclimb.modes.workflow import run_workflow

terminal = await run_workflow(
    climb,  # a Climb
    run_dir=path,  # the run directory
    target=target,  # a TargetAdapter
    benchmark=benchmark,  # a BenchmarkAdapter
    proposer=proposer,  # a Proposer
    meter=meter,  # a Meter
    max_new_cells=None,  # --max-cells
    review=False,  # --review
    owner_refusals=None,  # --refuse, as {arm_id: reason}
    last_round=None,  # --last-round
    classifier=None,  # a FailureClassifier
    carry_targets=None,  # {label: TargetAdapter}
)
```

It returns the `Terminal`, or raises `ClimbPaused` (a pause, not an error), `ClimbRefused` or
`ClimbDrift` (nothing run). `api/compose.compose(climb)` builds the adapters a declaration
names, through the entry points, as `run` does. Guides with runnable examples:
[target adapter](../guides/target-adapter.md#run-a-climb-on-it),
[benchmark adapter](../guides/benchmark-adapter.md), [proposer](../guides/proposer.md).

## Errors

`core/errors.py`. Every error the package raises on purpose derives from
`AutoHillclimbError`, except `ClimbPaused`.

| Error | Raised when | Effect |
|---|---|---|
| `ClimbRefused` | the declaration cannot be run as written | nothing recorded; CLI exit 2 |
| `ClimbDrift` | the declaration differs from the recorded one | nothing run; CLI exit 2 |
| `EvaluationDrift` | the benchmark or scorer hash changed | terminal `failed` |
| `BaselineFailed` | the base was not scored on every case, or its build or preflight failed | terminal `failed` |
| `BudgetExhausted` | the cap cannot cover the next call, or was passed | terminal `stopped` |
| `LedgerConflict` | a second, different row for an attempt; an outcome refused | terminal `failed`; CLI exit 2 for `outcome` |
| `TerminalAlreadyWritten` | a second terminal | raised |
| `TargetError` | a target could not build or run; `usage` says what a failed run spent | the cell `crashed` (or the build) |
| `ArmRefused` | a target's own check of a built arm failed (a `TargetError`) | the arm `refused` |
| `ProposerError` | a proposer could not run or returned nothing usable | the proposer row `crashed`; no arms |
| `SandboxError` | the working copy could not be built or read | terminal `failed` |
| `BenchmarkError` | a benchmark could not fetch, read or stage its tasks | the cell `crashed` when staging; else as raised |
| `ClimbPaused` | `--max-cells` reached or `--review` | no terminal; resume by running again |
