# Ports and protocols

The engine speaks only these protocols (`src/auto_hillclimb/core/ports.py`); adapters and
services implement them. Each is a `typing.Protocol`, so an implementation needs the methods,
not a base class. Types are in `core/types.py` unless named otherwise; the
[run directory reference](run-directory.md) lists their fields.

```
           api (composition root: finds adapters by name)
            │
          steering (workflow)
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

### Componented

Optional, checked with `isinstance` (`runtime_checkable`). A target that does not implement it
is read as its surface in one piece: one component named `surface` on the `code` axis
(`core/components.py`).

| Method | Contract |
|---|---|
| `components() -> Sequence[Component]` | the named pieces of its harness, each a set of surface files (or a key set of one config file) on one axis, with its cost class and state class. Fixed for the target; a climb's `surface.components` names the ones it opens |

### ModeCapable

Optional, checked with `isinstance` (`runtime_checkable`). A target that does not implement it
runs `workflow` only ([run modes](../concepts/steering.md#run-modes)). The check is
`core/modes.py` (`refuse_mode`), run once at declare.

| Method | Contract |
|---|---|
| `modes() -> frozenset[RunMode]` | the run modes it supports (`workflow`, `interactive`, `auto`). A climb whose `mode` is not among them is refused at declare: "target <t> does not run mode <m>: it runs <list>", the list in the order `workflow`, `interactive`, `auto`. Mode `interactive` also needs `Conversing`; mode `auto` runs through `LoopRunner` when the target has it, else as `run_case` metered as one cell |

### LoopRunner

Optional, checked with `isinstance` (`runtime_checkable`). In mode `auto` the engine calls
`run_loop` instead of `run_case` on a target that implements it.

| Method | Contract |
|---|---|
| `async run_loop(variant: Variant, case: CaseInput, limits: Limits, calls: NestedCalls) -> RunOutcome` | run one case as the target's own loop, every model call through `calls.call` ([`NestedCalls`](#implemented-by-the-loop)). On `LoopStopped`, end the run with what it has. The outcome reports only what was spent outside `calls` (normally nothing); the engine adds each nested call's usage and cost, and settles the cell at the gate with the sum |

### SurfaceSourced

Optional, checked with `isinstance` (`runtime_checkable`). A target that does not implement it
is read from `surface.root` alone. The base hash ([frozen evaluation](../concepts/frozen-evaluation.md#the-base-is-frozen))
is taken over these folders when a climb starts, recorded as `base_sources` and checked on resume.

| Method | Contract |
|---|---|
| `surface_sources() -> Mapping[str, Path]` | where its surface's files really come from, when it lays some from elsewhere than the root: a folder of the surface (`""`, the whole surface) to a local folder; a path is read from the longest folder that holds it. hermes names `hermes-src` → its export for a source surface |

### Confined

Optional, checked with `isinstance` (`runtime_checkable`). A red climb runs only against a
target that implements it ([routes](../concepts/routes.md#red)).

| Method | Contract |
|---|---|
| `confinement() -> str \| None` | how each run is held in, in words; None, or not implementing it, and no red climb attacks this target. The `fake` target always says it; hermes, pi and openclaw say it only where the macOS sandbox holds each run (and hermes with `runs_in: container`), else None |

### Conversing

What a target that plays mode `interactive` also implements (a `ModeCapable` target naming
`interactive` without it is refused at declare). Optional, checked with `isinstance`.

| Method | Contract |
|---|---|
| `async converse(variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator) -> RunOutcome` | play one case as a conversation with `user`: ask it for the opening, give it to the agent, put the agent's questions and approvals to it, and after each of the agent's turns ask it to follow up, until it ends the conversation. Write what the user says to the trace through `TracedUser` (`adapters/common/thread.py`), so the interaction facts read the same on every target. The returned usage is the agent's alone: the engine meters the user's replies |

### BenchmarkAdapter

One task set and its scorer. Guide: [writing a benchmark adapter](../guides/benchmark-adapter.md).

| Method | Contract |
|---|---|
| `cases(split: Split) -> Sequence[Case]` | `full` includes the `spike` cases; `held_out` is disjoint from both |
| `stage(case: Case, workdir: Path) -> CaseInput` | lay a case out; may block (called off the event loop) |
| `async score(case: Case, outcome: RunOutcome, limits: Limits) -> CaseScore` | mark one run; `limits.max_cost_usd` is what is left for judging. Raising makes the cell `inconclusive` |
| `release(staged: CaseInput) -> None` | give back what `stage` took; called once for every staged case, whatever happened; must not raise |
| `content_hash() -> str` | the identity of the task set |
| `scorer_hash() -> str` | the identity of how a run is marked |

### LeakMarked

Optional, checked with `isinstance` (`runtime_checkable`): the grader-content tripwire.

| Method | Contract |
|---|---|
| `leak_markers() -> LeakMarkers` | the grader's own text (`strings`, each at least 12 characters) and the globs of its files (`globs`, matched against a path and every tail of it), none of which may reach a proposer (`core/leaks.py`). The engine refuses a surface that holds one at declare, fails the climb (`SandboxError`) when a proposer's working copy holds one, and refuses an arm (or its manifest) that holds one at check. `lab` declares its judge prompt's fixed lines and `task.json`; `terminal_bench` its tasks' reference solutions and `solution/solve.sh`, `tests/test.sh` |

### Proposer

Guide: [writing or swapping a proposer](../guides/proposer.md).

| Method | Contract |
|---|---|
| `async propose(workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult` | edit up to `n` slots under `workcopy/arms` and write each one's manifest. Raising gives the epoch no arms |

### Composer

What a proposer may also implement (`runtime_checkable`). A climb that declares `compose` refuses
a proposer without it ([compose slot](../concepts/topologies.md#the-compose-slot)).

| Method | Contract |
|---|---|
| `async compose(workcopy: Path, brief: ProposerBrief) -> ProposerResult` | write one arm in the brief's one slot (`c1`) and its manifest, from the epoch's arms. Raising gives the epoch no composed arm |

### Reflector

What a proposer may also implement (`runtime_checkable`). A climb that declares `reflect` refuses
a proposer without it ([reflect](../concepts/state-machine.md#reflect)).

| Method | Contract |
|---|---|
| `async reflect(workcopy: Path, brief: ReflectBrief) -> Reflection` | read the recorded epoch (a working copy with no slots) and return a `PartReading` per arm and at most one `Lesson`, with its usage or cost. Raising, or usage that cannot be priced, reads nothing and is charged the reservation |

### Handover

What a proposer may also implement (`runtime_checkable`): hand each epoch to the operator
([when the operator proposes](../guides/proposer.md#when-the-operator-proposes)). Every arm such a
proposer writes is marked `origin: operator`, and a climb whose proposer hands over is refused at
declare when it has no held-out cases.

| Method | Contract |
|---|---|
| `hand_over(workcopy: Path, brief: ProposerBrief, n: int, folder: Path) -> str` | asked before the proposer call is reserved, with the epoch's folder in the run directory (`LedgerStore.handover_dir`). Return what the operator must do, and the climb pauses (`ProposalWaiting`) with nothing charged; or `""` once the arms are handed in, laid into the working copy's slots for the `propose` call that follows |

### FailureClassifier

| Method | Contract |
|---|---|
| `async classify(case_id: str, cells: Sequence[CaseResult]) -> FailureRoute, Classification or None` | asked only about failed cases the deterministic signals leave open, with every scored cell of the case; `None` is no opinion. A classifier that calls a model returns a `Classification` (`route`, `usage`, `cost_usd`) so its cost is charged to the cap |

### OwnerSimulator

A stand-in for the person who drives an interactive climb, so the steering can run unattended
([interactive steering](../guides/interactive.md#a-simulated-owner)). Found by name in
`auto_hillclimb.owners` (`interactive --owner NAME:ARG`).

| Member | Contract |
|---|---|
| `instruction -> OwnerInstruction` | its name, persona, hidden goal (`OwnerEndState`: one valid end state) and rules (`OwnerRule`: the answer per ask kind and arm glob); every answer is audited against the rules |
| `async turn(view: OwnerView) -> OwnerTurn` | at the start, at each pause and at the end: answers, messages, its own arms, a redirect, a `try`, and the stop signal. `view` holds only what a person would see: progress, the asks it may answer with their summaries, their diffs. Never a score, a held-out case, a working copy, or an ask only a person may answer |
| `watch(key: CellKey, cells_done: int) -> Sequence[SimulatedMessage]` | asked before each cell and proposer call starts, while the climb runs: messages to say now (an interrupt, a note) |
| `estimate_usd -> float \| None` | what one turn is reserved at before one is measured; None: it never calls a model, and its turns are neither reserved nor recorded |

A simulator that calls a model reports each turn's usage or cost in `OwnerTurn` (`usage`,
`cost_usd`). Interactive steering reserves each turn after the start against the climb's cap
through `engine/runner.py` (`owner_call`), settles it, and records it in `owner-calls.jsonl`
([spend](../concepts/spend.md#the-simulated-owners-calls)).

### Driver

Auto steering's agent, in the seat a declaration would fill ([auto steering](../guides/auto.md)).
Found by name in `auto_hillclimb.drivers` (`auto --driver NAME:ARG`).

| Member | Contract |
|---|---|
| `async step(view: DriverView) -> DriverTurn` | one answer per step: a `DriverStep` of kind `climb` (a template, overrides, a parent climb), `hold` (a hold's name and subject) or `stop`, with the call's `cost_usd` or its `usage`. `view` holds the goal, the budget and what is left, the templates, every earlier step with its verdict, each climb's search-stage summary and each hold's answer; never a held-out score or case, never a terminal's text |

The steering judges every answer: a step it refuses is recorded with the reason and the driver is
asked again at the next step. A driver call is reserved and settled through
`engine/runner.py` (`drive_call`) against the goal's budget. Only `scripted` is bundled; a
driver that calls a model is designed, not built.

### UserSimulator and UserSource

The person the target talks to in an interactive cell, simulated
([bundled adapters](adapters.md#golden-user)). Found by name in `auto_hillclimb.users`
(`user` in the declaration); the factory builds a `UserSource` for the climb.

| Member | Contract |
|---|---|
| `UserSource.refusal(case: Case) -> str \| None` | why it cannot play a case (no script, no persona); checked at declare for every case, and any reason refuses the climb at no cost |
| `UserSource.simulator(case: CaseInput) -> UserSimulator` | a fresh simulated user for one cell |
| `async UserSimulator.reply(request: UserRequest) -> UserReply` | one reply: to the opening, a question, an approval (`granted`), or the end of the agent's turn (a follow-up, or `text: null` with why it `ended`). One that calls a model reports `usage` (role `user`) or `cost_usd` |
| `UserSimulator.heard(request: UserRequest, reply: UserReply) -> None` | take a recorded reply as said, without saying it again: a resumed cell is given the replies its earlier run recorded |

The engine wraps each cell's simulator (`MeteredUser`, `engine/runner.py`): it prices every
reply, adds it to the cell's `user_cost_usd`, and records it in the cell's `<t>.user-calls.jsonl`,
beside the cell's working folder and out of the agent's reach.

### Factories

What an entry point names ([entry points](entry-points.md)). Each is called once by the
composition root with the climb and the meter.

| Type | Signature |
|---|---|
| `TargetFactory` | `(Climb, Meter) -> TargetAdapter` |
| `BenchmarkFactory` | `(Climb, Meter) -> BenchmarkAdapter` |
| `ProposerFactory` | `(Climb, Meter) -> Proposer` |
| `ClassifierFactory` | `(Climb, Meter) -> FailureClassifier` |
| `OwnerFactory` | `(Climb, Meter, str) -> OwnerSimulator`: the string is the text after `NAME:` |
| `DriverFactory` | `(AutoGoal, Meter, str) -> Driver`: the string is the text after `NAME:` |
| `UserFactory` | `(Climb, Meter) -> UserSource`: built only for a climb in mode `interactive` |

The target factory is called once more per carry-over model, with that model's options merged
into `climb.target_options`.

## Implemented by the loop

These are ports so the engine can be tested with stand-ins. The loop's own implementation is
named; replacing one is not a supported extension point before 1.0.

| Port | Implementation | Methods |
|---|---|---|
| `SearchStrategy` | `strategies/race.RaceStrategy`, `line.LineStrategy`, `archive.ArchiveStrategy`, `frontier.FrontierStrategy`, chosen by `topology` (`steering/strategy.strategy_for`) | `plan(pool, epoch) -> EpochPlan`; `select(pool, attempts, noise_reading) -> Selection` |
| `LedgerStore` | `services/ledger.FileLedger` | `declare`, `load_state`, `save_state`, `case_results`, `append_case`, `rows`, `record`, `event`, `save_arm`, `load_arm`, `save_session`, `save_output`, `load_output`, `queue`, `export_rollouts`, `lessons`, `add_lesson`, `nested`, `add_nested`, `variant_dir`, `handover_dir`, `cell_dir`, `finish` |
| `NestedCalls` | `engine/runner.CellCalls`, one per cell in mode `auto` | `async call(request: NestedRequest, make) -> NestedReply`: reserve `request.estimate_usd` inside the cell's ceiling, check `max_depth`, `max_fan_out` and `max_steps` (the depth is the parent's plus one, computed, never stated), await `make()`, settle what it cost (what it reported, else its usage priced, else its reservation), record a `NestedRecord`. A cap that would be passed raises `LoopStopped` before the call starts, and every later call of the run with it. A call an earlier attempt of the cell settled under the same id and request hash is given back from its record (`replayed`), counted at its recorded cost, never made again |
| `Sandbox` | `services/sandbox.DirSandbox` | `open(base, surface, slots, rows, results, attempts, notes) -> Workcopy`; `collect(workcopy, parent, ids) -> Sequence[Arm]`; `close(workcopy)` |
| `Meter` | `services/metering.PriceTableMeter` | `cost(rows: Sequence[UsageRow]) -> float` |
| `SpendGate` | `services/budget.BudgetGuard` | `cap_usd`, `spent_usd`, `reserve(key) -> Reservation or None`, `settle(reservation, actual_usd)`, `release(reservation)` |

## Running a climb from Python

```python
from auto_hillclimb.steering.workflow import run_workflow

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
    last_epoch=None,  # --last-epoch
    classifier=None,  # a FailureClassifier
    carry_targets=None,  # {label: TargetAdapter}
)
```

It returns the `Terminal`, or raises `ClimbPaused` (a pause, not an error), `ClimbRefused` or
`ClimbDrift` (nothing run). `steering/workflow.climb_machine(...)` builds the machine every kind of steering
runs, with two more arguments a kind of steering may pass: `sandbox` (a `Sandbox`) and `pause`, a callable
asked with the key of each cell and proposer call before it starts; a reason it returns
pauses the climb there, after the calls in flight finish. Interactive steering's
`steering/interactive.drive(...)` takes the same adapters and returns a `DriveResult` (the
terminal, or the pause and the asks to answer). `api/compose.compose(climb)` builds the adapters a declaration
names, through the entry points, as `run` does. Guides with runnable examples:
[target adapter](../guides/target-adapter.md#run-a-climb-on-it),
[benchmark adapter](../guides/benchmark-adapter.md), [proposer](../guides/proposer.md).

## Errors

`core/errors.py`. Every error the package raises on purpose derives from
`AutoHillclimbError`, except `ClimbPaused` and `ProposalWaiting` (pauses, not errors) and `UnpricedModel` (a
`KeyError`: a price-table miss, which the engine handles itself and never lets end a climb).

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
| `LoopStopped` | mode `auto`: a nested call would pass `max_depth`, `max_fan_out`, `max_steps` or the cell's ceiling (`cap`) | the call is never made; the target ends its run with what it has, and the cell is scored |
| `ProposerError` | a proposer could not run or returned nothing usable | the proposer row `crashed`; no arms |
| `SandboxError` | the working copy could not be built or read | terminal `failed` |
| `BenchmarkError` | a benchmark could not fetch, read or stage its tasks | the cell `crashed` when staging; else as raised |
| `UnpricedModel` | a usage row names a model the price table has no row for; a price is never guessed | the engine charges the call its reservation instead; `check_model` refuses the declaration (`ClimbRefused`) |
| `ClimbPaused` | `--max-cells` reached, `--review`, or the steering's pause hook (interactive: a review, an interrupt, an epoch boundary) | no terminal; resume by running again |
| `ProposalWaiting` | a `Handover` proposer handed the epoch to the operator and no arms are handed in yet (a `ClimbPaused`) | no terminal, nothing charged; the steering records the epoch's `propose` ask; `run` exits 6 |
