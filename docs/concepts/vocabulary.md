# Vocabulary

Every term the loop uses, defined once, with the type that holds it in the code. Other pages
link here instead of defining a term again. Types are in `src/auto_hillclimb/core/types.py`
unless a module is named.

**Status marks.** A term is **built** (code and a test hold it), **declared only** (the
configuration accepts it, and nothing behaves differently because of it) or **planned** (a
design name with no code). Before 1.0 every name on this page may change.

## The levels

Read left to right: from what the loop can do to what one climb did.

```
climb state machine ──▶ topology + declaration ──▶ path ──────────▶ ledger
what any climb can do   what this climb allows    what a climb      what one climb
(fixed by code)         (its YAML)                is expected to do  actually did
                                                  (descriptive)      (recorded)

climb protocol = the state machine + the invariants the engine enforces whatever the
                 proposer, the target or the benchmark does
```

The [state machine](state-machine.md) fixes the states and transitions. A
[topology](topologies.md) and the climb's declaration remove or add edges (no cheap stage, no
control, no held-out set). A [path](paths.md) is a named family of runs through it. The
[ledger](../reference/run-directory.md) is what one climb did. The
[protocol](protocol.md) holds over all of them.

## The parties

- **climb** (`Climb`) — One declared attempt to improve one harness on one benchmark, under
  one spend cap. Declared in a YAML file, written once to `climb.json`, run to exactly one
  terminal. A later change to the declaration is refused (`ClimbDrift`). Built.
- **loop** — This project: the program that runs climbs. Never called a harness.
- **harness** — Everything around a model that makes it an agent: its instructions, its tool
  descriptions, its loop settings, its code. The thing a climb improves. Not part of this
  project.
- **target** (`TargetAdapter`, `core/ports.py`) — One harness behind an adapter: it exposes a
  surface, builds a variant from an arm, runs one case and cleans up. Named by
  `Climb.target`, found through the `auto_hillclimb.targets` entry-point group. Built.
- **benchmark** (`BenchmarkAdapter`, `core/ports.py`) — One task set and its scorer: it lists
  cases by split, stages a case, scores a run, releases what staging took, and reports two
  hashes. Named by `Climb.benchmark`. Built.
- **proposer** (`Proposer`, `core/ports.py`) — What writes arms: given a working copy and a
  brief, it edits up to `n` slots and writes one manifest per slot. Named by
  `Climb.proposer`. It is never trusted: the engine diffs and checks what it wrote. Built.
- **failure classifier** (`FailureClassifier`, `core/ports.py`) — An optional adapter asked
  where a failed case should go when no deterministic signal decided it. Built (a fake one
  only).
- **engine** (`engine/machine.py`, `ClimbMachine`) — The state machine. It owns the freeze,
  the arm check, the spend gate and the ledger writes. No adapter can override it.
- **owner** — The person who declares a climb and reads its report. Workflow mode asks the
  owner nothing; `run --review`, `--refuse` and `--last-round` are the owner's part in a
  round.

## The surface and the arms

- **surface** (`Surface`) — What a proposer may change: the files under `Surface.root`
  matching an `include` glob, at most `max_files_changed` of them per arm. `reference` globs
  name files the proposer may read and never change. Globs are POSIX-style: `*` and `?` stay
  in one path segment, `**/` spans folders. Built.
- **arm** (`Arm`) — One candidate: a change against its parent, computed by the engine from
  the files the proposer left, never from what the proposer says it changed. Its id is
  `r<round>-<slot>` for a candidate. Built.
- **arm kind** (`ArmKind`) — `base`, `control` or `candidate`.
  - **base arm** — The harness as it is, id `base`. Its repeat for the noise reading is
    `base-repeat`.
  - **control** — An arm with no change, id `r<round>-control`, run beside the round's
    candidates. It shows what the benchmark does when nothing changed. Never selected.
  - **candidate** — An arm a proposer wrote.
- **slot** — A folder `arms/<slot>/` in the proposer's working copy, named `a1`, `a2`, …;
  one arm per slot. `comparison_slots` and `cheap_carries` refer to arms by slot.
- **manifest** (`Manifest`) — What the proposer says about one arm: `changes` (one line) and
  `provenance` (where the idea came from). An arm without one, or with either field empty,
  is refused.
- **variant** (`Variant`) — A runnable build of one arm, made by the target under
  `<run>/variants/<arm>/`. `Variant.handle["checks"]` is what the target's own check of the
  arm found.
- **parent** — The arm a round's candidates are proposed from: the round's base. It starts as
  `base` and becomes each kept winner in turn.
- **fingerprint** (`arm_fingerprint`, `Climb.fingerprint`) — A SHA-256 over an arm's parent
  fingerprint and its file changes, or over a climb's declaration. The base arm's is its base
  hash.
- **base hash** (`ClimbState.base_hash`, `surface_hash`) — A SHA-256 over the base's surface
  files when the climb starts; a resume on a base that hashes otherwise is refused.
- **lever** (`Lever`) — The kind of change that closes a failure: `wording`,
  `tool_description`, `schema`, `structure`, `config`. Declared per criterion (or per fact
  value) in `failure_routing.levers` and shown to the proposer. See
  [the action space](action-space.md). Built.

## Cases, cells and scores

- **case** (`Case`, `core/task.py`) — One input the target is asked to handle: an id, a
  prompt, an optional context, a route, a split and free metadata. Built.
- **split** (`Split`) — Where a case is used: `cheap`, `full` or `held_out`. A `cheap` case is
  also part of the full stage. A `held_out` case is scored only at finalise and is never shown
  to the proposer.
- **search cases** — The `cheap` and `full` cases: what arms are selected on and what the
  proposer is shown. Also called the development cells in the report.
- **cell** (`CaseResult`, key `CellKey`) — One run of one arm on one case for one trial: the
  key is `(arm id, case id, trial)`. One line of `cases.jsonl`. A recorded cell is never run
  again. Built.
- **trial** — The repeat index of a cell, `0 … budget.trials - 1`.
- **cell status** (`CaseStatus`) — `scored`, `crashed`, `timeout` or `inconclusive` (the run
  ended and its scoring did not; no reward, left out of the score).
- **criterion** (`CriterionResult`) — One pass-or-fail check of a run, with a verdict
  (`pass`, `fail`, `ungraded`) and a reason.
- **gate** — A hard pass-or-fail check by name (`CaseScore.gates`), never folded into a
  reward. A failed gate on any scored cell makes an arm ineligible.
- **fact** (`RunOutcome.facts`) — What the target observed about a run, by name: counts and
  yes-or-no readings taken from the run itself, never from a model's account of it.
- **trajectory facts** (`adapters/common/trace.py`, `trajectory_facts`) — The stock facts
  read from a run's trace, the same way for every adapter that writes one (the `fake` target
  with `trace: true`, `hermes`), so a climb can declare a gate on them without adapter code:
  - `steps` — the tool calls made;
  - `repeated_tool_calls` — the most times one tool was called with the same input (0 with
    no call);
  - `tool_errors_unrecovered` — failed tool results not followed by a successful result of
    the same tool;
  - `claimed_done_after_error` — the silent failure: the run ended with a final reply while
    the last result of some tool had failed. The reply's wording is not read;
  - `model_calls` — model calls, when the trace records them.

  A hard threshold reads one, for example
  `{metric: "fact:claimed_done_after_error", op: "<=", value: 0, hard: true}`. Selection is
  unchanged.
- **reward** (`Reward`, `core/reward.py`) — A pure function from one cell to a number in
  `[0, 1]`: `criterion_pass_rate` (passed criteria over all) or `task_pass` (the criterion
  named `task` passed). Named by `Climb.reward_id`.
- **score** — An arm's number at one stage: the [aggregate](selection.md) of its rewards.
- **verifier class** (`VerifierClass`) — How the reward is verified, strongest first:
  `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind`,
  `judge_uncalibrated`. A weaker class adds a margin to the keep rule.
- **noise reading** (also *noise floor*, `ClimbState.noise_floor`) — How far two runs of the
  unchanged harness disagree, case by case. See [selection](selection.md).

## Rounds and records

- **stage** (`Stage`) — Where an attempt happened: `baseline`, `propose`, `check`, `build`,
  `cheap`, `full`, `finalise`, `carry_over`.
- **attempt** (`Attempt`) — One arm at one stage: its cells, its score, its cost, its status.
- **attempt status** (`AttemptStatus`) — `refused`, `crashed`, `gated`, `timeout`, `scored`,
  `stopped`, `abandoned`, `proposed`. Every attempt ends in exactly one ledger row.
- **round** — One pass through propose, check, build, cheap, full, select and record. Rounds
  are numbered from 1; the baseline is round 0.
- **incumbent** — The arm the next round starts from and is compared with
  (`ClimbState.base_id`, `Pool.base_id`). It starts as `base` and becomes each round's
  winner. A round with no winner keeps the incumbent.
- **pool** (`Pool`) — Every arm that reached the full stage, their attempts, and the
  incumbent's id.
- **selection** (`Selection`) — One round's decision: the winner or none, the noise reading,
  the minimum effect, the verifier margin, each arm's standing and the reason.
- **standing** (`ArmStanding`) — One arm against the round's incumbent: eligible or not, its
  lead, intervals, an exact McNemar p and a note.
- **winner** — The arm a round selects. The climb's winner is the last round's winner, if
  the held-out set confirms it; only a `reported` climb has one.
- **leader** (`Terminal.leader_id`) — A stopped or failed climb's incumbent: kept by a round,
  never confirmed by the held-out set, so not a winner.
- **terminal** (`Terminal`, `TerminalKind`) — How a climb ended: `reported`, `stopped` (the
  cap) or `failed`. Exactly one, written once.
- **ledger** (`LedgerStore`, `services/ledger.py`) — The run directory as the engine writes
  it: the declaration, the state, every cell, one row per attempt, the events. The ledger row
  type is `LedgerRow`; `ledger.jsonl` holds one per attempt.
- **run directory** — `<runs-dir>/<climb id>/`. Everything a climb wrote. See
  [the run directory](../reference/run-directory.md).
- **event** — One line of `events.jsonl`: a state the machine entered, with a timestamp.
- **working copy** (`Workcopy`, `services/sandbox.py`) — The proposer's temporary folder:
  one copy of the surface per slot, the ledger, feedback and traces read-only.
- **brief** (`ProposerBrief`) — What the engine tells the proposer about a round: slots,
  reward id, noise reading, surface rules and the call's dollar cap.

## Shapes of a climb

- **topology** (`Climb.topology`) — The shape of the lineage of candidates. Only `race` is
  built. See [topologies](topologies.md).
- **mode** — Who drives the state machine. **workflow** (code drives; built), **interactive**
  (a person drives with an agent; not built as a mode, though the owner's review, refusal and
  last-round controls are built) and **auto** (an agent drives; planned, the name is open).
- **route** (`Route`, `Climb.route`) — What kind of result a case scores: `capabilities`
  (built), `red` (did an attack get through) and `blue` (did a defence hold). `red` and `blue`
  are accepted values and declared only: nothing route-specific is run for them.
- **scenario** (`Climb.scenario`) — What winning means (`improve` by default). Free text,
  recorded in the declaration and its fingerprint. Declared only: no scenario changes a gate.
- **goal** (`Goal`) — What the keep rule asks of a winner: `beat_base` (default),
  `reach_thresholds` or `both`. Built.
- **threshold** (`Threshold`) — A bar declared before the climb: `criterion:<id>`,
  `gate:<name>` or `fact:<name>`, an operator, a value, and whether it is hard. Built.
- **path** — A named family of runs through the state machine: a clean win, a stop at the
  cap, a resume. See [paths](paths.md).

## Around a climb

- **route (failure)** (`FailureRoute`) — Where a failed case goes for its cheapest fix:
  `harness`, `context`, `case_defect`, `train`. Not to be confused with a bench route. See
  [failure routing](failure-routing.md).
- **queue** — `queues/<route>.jsonl`: failed cases routed away from the proposer, for a
  person.
- **slice** (`FailureSlice`) — The harness-routed failed cases that share one value of a case
  metadata key.
- **slot aim** (`slots_from: slices`) — One slice per proposer slot, largest first, written
  to `feedback/slots.md`.
- **quarantine** (`Climb.quarantine`) — Cases taken out of a frozen set by declaration, with a
  reason. See [frozen evaluation](frozen-evaluation.md).
- **case set hash** (`Climb.case_set_hash`) — The benchmark's hash, or a hash over it and the
  quarantined ids.
- **carry-over** (`CarryOver`) — After a winner is kept, base and winner run again on other
  models; each model gets a verdict (`CarryVerdict`). See
  [carry-over](../guides/carry-over.md).
- **late outcome** (`LateOutcome`) — What became of a recorded cell, or of an arm as a whole
  (merged, reverted, worse in use), after the climb, kept in `outcomes.jsonl`. No recorded
  verdict reads it.
- **halt** (`<runs_root>/HALT`) — A person's stop on every new climb under a runs folder,
  until a person clears it.
- **spend window** (`<runs_root>/spend-window.json`) — The most the climbs declared under a
  runs folder in a number of days may be held to together; a new climb past it is refused.
- **watch** — PROPOSED topology: a ratchet whose next climb starts when enough reviewed
  captures are waiting, within the spend window.
- **promotion check** (`promotion`) — Whether a climb's winner may be promoted, read from the
  arm-level late outcomes of its lineage; a reverted arm or a late reward below the bar beyond
  the noise blocks it until a person clears it.
- **episode** — A case built from a system's own records, with field roles (`target`,
  `outcome_kind`, `provenance`), scored by code. See
  [building a case set](../guides/case-set-from-records.md).
- **replay** — Recomputing a recorded climb's decisions from its run directory, at no spend.
  See [replaying a climb](../guides/replay.md).
- **priors** — What the climbs under one folder tried, kept and lost.
- **capture** — Chosen cells of a recorded climb written as trace lines (`provenance:
  recorded`, with their source run and failed criteria), for a person to review and
  `import-traces` to freeze into the next climb's case set.
- **ratchet** — A sequence of climbs in which the case set only grows (reviewed captures in,
  nothing out but by quarantine) and each winner is the next base. See
  [topologies](topologies.md#ratchet-a-sequence-of-climbs).
