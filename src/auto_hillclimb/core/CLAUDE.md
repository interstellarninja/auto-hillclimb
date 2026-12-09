# core/

## Purpose

The vocabulary of a climb: every value that crosses a port or lands in the run directory, and the ports themselves.

## What lives here

- `types.py`: `Climb`, `Surface`, `Budget`, `Arm`, `CaseResult`, `CriterionResult`, `Attempt`, `LedgerRow`, `Pool`, `ClimbState`, `Terminal` and the small types the ports pass. `CaseInput.environment` (`Environment`) is set when a benchmark stages a case in a container instead of a folder: the container's name, the working directory inside it and the time the benchmark gives an agent.
- `ports.py`: `TargetAdapter`, `BenchmarkAdapter` (with `release`, which gives back what `stage` took), `Proposer`, `SearchStrategy`, `FailureClassifier`, `LedgerStore`, `Sandbox`, `Meter`, `SpendGate`; and the factory shapes an entry point resolves to (`TargetFactory`, `BenchmarkFactory`, `ProposerFactory`).
- `task.py`: `Case`, one benchmark case with its route and split.
- `reward.py`: `Reward`, a pure function over a case result with an id and a content hash; `CriterionPassRate`, and `TaskPass` for a benchmark with its own pass or fail (the criterion named `task`).
- `aggregate.py`: how an arm's cells become one score (`Climb.aggregate`): `mean` over trials, or `pass_hat_k`, the lowest over trials (pass^k with pass-or-fail rewards), then the mean over cases; `single_run` (the mean over every cell, pass@1) beside it; `group_scores`, the same per group of cases (`Climb.group_key`). Unlike `reward.py`, which marks one cell, this marks an arm.
- `routing.py`: failure routing (`Climb.failure_routing`): each failed case to `harness`, `context`, `case_defect` or `train` from deterministic signals (declared criteria, the same failure on every arm, failures on every arm with no progress), then a declared classifier's word; each `harness` case with the levers its failed criteria are declared to move (`FailureRouting.levers`); `slice_failures`/`render_slices`, the `harness` cases grouped by `FailureRouting.slice_by` keys into `feedback/slices.md`; and `rollout_records`, a training candidate's cells as `{prompt, completion, reward, info}` lines.
- `splits.py`: the held-out set checked against the search cases before a climb is declared (`Climb.split_by`): a `disjoint` key's value on both sides, a `stratify` key's held-out value no search case has, or a synthetic held-out case refuses the climb; `assign_splits` cuts a case set by whole groups with a seeded hash.
- `thresholds.py`: bars declared before a climb runs (`Climb.thresholds`): `criterion:<id>` pass rate, `gate:<name>` failure rate (an unsafe rate), `fact:<name>` mean; `held_out_verdict`, the one rule both the engine and replay confirm a winner on the held-out set with, by `Climb.goal` (`beat_base`, `reach_thresholds`, `both`).
- `carry.py`: the carry-over stage's estimate (2 arms x cases x trials x cell estimate, per model) and its verdict per model and overall.
- `errors.py`: the errors the engine turns into a refusal or a terminal.

## Does not own

- Any behaviour: no file access, no clock, no model call.
- Anything specific to one target, benchmark or proposer.

## Allowed imports

Nothing internal. Standard library and pydantic only.

## Status

M1: built. `Climb.scenario` is carried and not yet read. Routes other than `capabilities` are typed and untested.
