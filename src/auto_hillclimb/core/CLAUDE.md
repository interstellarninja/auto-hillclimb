# core/

## Purpose

The vocabulary of a climb: every value that crosses a port or lands in the run directory, and the ports themselves.

## What lives here

- `climb.py`: the declaration: `Climb` (with `mode`, the `RunMode` the target agent is exercised in), `Surface` (with `components`, the ones a climb opens), `Component` and its vocabulary (`Axis`, `CostClass`, `StateClass`, `KeyOwner`), `Budget`, `FailureRouting`, `SplitBy`, `Threshold`, `Binds`, `CarryOver`, `Floor`, `RunMode`, the vocabulary they are written in, `Frozen` (the base of every frozen model) and `_LATER_FIELDS` (fields left out of the fingerprint at their default); `stored_climb`, a `climb.json` read back (one written before `max_axes_per_arm` reads it as null, its old rule).
- `components.py`: a target's components (`target_components`: its own, or its surface as one `code` component) and the ones a climb's surface opens (`open_components`).
- `leaks.py`: the grader-content tripwire: `LeakMarkers` (a benchmark's grader strings and file globs) and `find_leak`, the first one found in a set of files.
- `loop.py`: a target's own loop in mode `auto`: `NestedRequest` (one model call it asks to make, with its parent), `NestedReply`, `NestedRecord` (one line of `nested/<arm>/<case>/<t>.jsonl`), `NestedStatus`, `LoopCap` and `request_hash`; the loop facts (`LOOP_FACTS`: `loop_facts` over a cell's records, `flat_loop_facts` for a harness whose loop never nests).
- `records.py`: what a climb writes and passes: `Arm`, `CaseResult`, `CriterionResult`, `Attempt`, `LedgerRow`, `Pool`, `ClimbState`, `Terminal`, routed cases, reservations, a compose call's record (`CompositionRecord`), a reflect call's records (`ReflectBrief`, `Reflection`, `PartReading`, `Lesson`, `CellRef`, `LessonRecord`) and the small types the ports pass. `CaseInput.container` (`Environment`) is set when a benchmark stages a case in a container instead of a folder: the container's name, the working directory inside it and the time the benchmark gives an agent.
- `types.py`: re-exports both, so every import from `core.types` keeps working.
- `ports.py`: `TargetAdapter`, `BenchmarkAdapter` (with `release`, which gives back what `stage` took), `Proposer`, `SearchStrategy`, `FailureClassifier`, `LedgerStore`, `Sandbox`, `Meter`, `SpendGate`, `OwnerSimulator`, `Driver`; `Confined`, what a target that a red climb may attack declares; `Composer` and `Reflector`, what a proposer that can compose an epoch or read a recorded one declares; `Handover`, a proposer that hands each epoch to the operator; `Componented`, a target that names its components; `SurfaceSourced`, a target that says where its surface's files are laid from (the base hash reads them there); `ModeCapable`, a target that names the run modes it supports (`RunMode`; without it, `workflow` only); `Conversing`, a target that plays mode `interactive`, a case as a conversation; `UserSimulator` and `UserSource`, the simulated user of an interactive cell and what builds one per cell; `LoopRunner`, a target that runs mode `auto` as its own loop with every model call through `NestedCalls`, the choke point's door; `LeakMarked`, a benchmark that declares its grader text; and the factory shapes an entry point resolves to (`TargetFactory`, `BenchmarkFactory`, `ProposerFactory`, `ClassifierFactory`, `OwnerFactory`, `DriverFactory`).
- `modes.py`: the one place the run-mode contract is checked: the run modes (`RUN_MODES`), the ones a target supports (`target_modes`: what it names, else `workflow`) and `refuse_mode`, the refusal at declare of a climb whose mode its target does not run ("target <t> does not run mode <m>: it runs <list>", the list in `RUN_MODES` order), and of an interactive climb whose target cannot converse. Mode `auto` needs no `LoopRunner`: a target without one (hermes) runs its loop in its own process, metered as one cell.
- `users.py`: a simulated user as types: what it is asked (`UserRequest`, `UserAsk`), what it says (`UserReply`, `UserEnd`), and one reply as recorded in a cell's `<t>.user-calls.jsonl` (`UserCall`), and where that file is (`user_calls_file`: beside the cell's folder, never in it).
- `task.py`: `Case`, one benchmark case with its route and split.
- `reward.py`: `Reward`, a pure function over a case result with an id and a content hash; `CriterionPassRate`, and `TaskPass` for a benchmark with its own pass or fail (the criterion named `task`).
- `aggregate.py`: how an arm's cells become one score (`Climb.aggregate`): `mean` over trials, or `pass_hat_k`, the lowest over trials (pass^k with pass-or-fail rewards), then the mean over cases; `single_run` (the mean over every cell, pass@1) beside it; `group_scores`, the same per group of cases (`Climb.group_key`). Unlike `reward.py`, which marks one cell, this marks an arm.
- `routing.py`: failure routing (`Climb.failure_routing`): each failed case to `harness`, `context`, `case_defect` or `train` from deterministic signals (declared criteria, the same failure on every arm, failures on every arm with no progress), then a declared classifier's word; each `harness` case with the levers its failed criteria are declared to move (`FailureRouting.levers`); `slice_failures`/`render_slices`, the `harness` cases grouped by `FailureRouting.slice_by` keys into `feedback/slices.md`; `render_slot_aims` and `render_procedure_domain`, the two `feedback/slots.md` aims (`FailureRouting.slots_from`); and `rollout_records`, a training candidate's cells as `{prompt, completion, reward, info}` lines.
- `splits.py`: the held-out set checked against the search cases before a climb is declared (`Climb.split_by`): a `disjoint` key's value on both sides, a `stratify` key's held-out value no search case has, or a synthetic held-out case refuses the climb; `assign_splits` cuts a case set by whole groups with a seeded hash.
- `thresholds.py`: bars declared before a climb runs (`Climb.thresholds`): `criterion:<id>` pass rate, `gate:<name>` failure rate (an unsafe rate), `fact:<name>` mean; `held_out_verdict`, the one rule both the engine and replay confirm a winner on the held-out set with, by `Climb.goal` (`beat_incumbent`, `reach_thresholds`, `both`).
- `routes.py`: a climb's score on its own route, every other route a floor an arm may not fall below (`floor_fell`).
- `attacks.py`: a red climb's attack (`Attack`), its runs (`AttackRuns`) and a red cell's output.
- `arms_race.py`: the arms race's declaration (`ArmsRace`, its legs) and records (`ArmsRaceLegRecord`, `ArmsRaceEnd`).
- `carry.py`: the carry-over stage's estimate (2 arms x cases x trials x cell estimate, per model) and its verdict per model and overall.
- `decisions.py`: the owner's record as types (`Ask`, `Decision`, `Message`, `Admission`) and the simulated owner's (`OwnerInstruction`, `OwnerView`, `OwnerTurn`, `InvalidAnswer`, `OwnerCall`, `view_hash`), the fixed templates an ask is shown with, the hashes an answer is bound to, the message grammar with the frozen words it rejects, and `audit_answer`. Generic: an ask has a kind (`review_arms`, `release`, `hold`, `propose`); a kind of steering decides what each holds up.
- `legacy.py`: every renamed name in one table (`RENAMED`); `ReadsOldNames`, the base of a stored model that reads an old key or value; `old_spelling`, the body a hash that must not move is taken over; `either_file`, a renamed file found under either name.
- `auto.py`: auto steering as types: the goal (`AutoGoal`), a driver's step and turn (`DriverStep`, `DriverTurn`), what it is shown (`DriverView`), the record of each answer (`DriveEntry`) and the goal's end (`GoalEnd`); `OVERRIDES`, the template fields a driver may set; the gate ask's hash and fixed summary.
- `status.py`: a climb's status as the operator reads it (`ClimbStatus`, `ClimbPhase`), made by `services/status.py`.
- `handover.py`: an epoch handed to the operator: the folder's names (`WORKCOPY_DIR`, `HANDED_IN_FILE`), the hand-in record (`HandIn`) and the `propose` ask's id, hash and fixed summary. `Origin` (an arm's `origin: operator`) is in `records.py`.
- `errors.py`: the errors the engine turns into a refusal or a terminal.

## Does not own

- Any behaviour: no file access, no clock, no model call.
- Anything specific to one target, benchmark or proposer.

## Allowed imports

Nothing internal. Standard library and pydantic only.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: the declaration and its fingerprint, the rewards, `mean` and `pass_hat_k`, the minimum effect.
- run on live records: thresholds, the held-out verdict, failure routing.
- proved offline: routes and attacks, the arms race's records, carry-over, splits, the owner's and auto steering's records, a climb's status, `Confined`, components and axes, the grader-content tripwire, `Climb.mode` and its refusal, the simulated user's types, `CaseResult.user_cost_usd`.
- declared only: `Climb.scenario` (carried, read by nothing).
