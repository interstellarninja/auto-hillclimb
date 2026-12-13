# The climb state machine

A climb is one walk through a fixed state machine, from `declare` to exactly one terminal.
The machine is code (`src/auto_hillclimb/engine/machine.py`); no declaration adds a state or
an edge, though a declaration can remove some (no spike cases, no held-out set, no control).
Every exit from a gate is one ledger row, and a run is a replay: running the same declaration
again walks the machine from the start and finds finished work already on disk.

Terms used here are defined in the [vocabulary](vocabulary.md).

## The states

```mermaid
stateDiagram-v2
    state next_epoch <<choice>>
    [*] --> declare
    declare --> baseline
    baseline --> reported : the mechanism does not bind
    baseline --> next_epoch : noise read
    next_epoch --> propose : an epoch remains
    next_epoch --> finalise : no epoch remains
    propose --> check
    check --> build : an arm is accepted
    check --> next_epoch : no arm is accepted
    build --> spike : the benchmark has spike cases
    build --> full : no spike cases
    build --> next_epoch : no arm was built
    spike --> full : an arm passed
    spike --> next_epoch : no arm passed
    full --> select
    full --> compose : compose is declared
    compose --> select
    select --> record
    record --> next_epoch
    record --> reflect : reflect is declared
    reflect --> next_epoch
    finalise --> carry_over : a winner is kept and carry_over is declared
    finalise --> reported : otherwise
    carry_over --> reported
    reported --> [*]
```

Every state can also leave for `stopped`, `failed` or a pause:

```mermaid
stateDiagram-v2
    state "any state after declare" as running
    [*] --> running
    running --> stopped : the cap cannot cover the next call
    running --> failed : the evaluation drifted or the base was not scored
    running --> paused : max-cells reached, review requested, or the steering's pause hook
    paused --> running : run the same declaration again
    stopped --> [*]
    failed --> [*]
```

| State | What happens | Leaves for |
|---|---|---|
| `declare` | The declaration is validated; the target's surface must equal the declared one; unknown and quarantined case ids are checked; the held-out set is checked for leaks (`split_by`); the run directory is created, or the stored declaration is compared with this one | `baseline`; a refusal writes nothing and is not a terminal |
| `baseline` | The evaluation's hashes are verified. The base arm is built (twice with `noise_reading: repeat`), the target's `preflight` is called if it has one, and the base is scored on every full-stage case for every trial. The noise reading is computed | the first epoch; `reported` when `binds` is declared and the base does not show the fact; `failed` when the base is not scored on every case |
| `propose` | Failed cases are routed (when `failure_routing` is declared), a working copy is opened, the proposer is called once through the spend gate, and an arm is collected from each slot it touched | `check` |
| `check` | Each arm is checked by the engine ([action space](action-space.md)) and against the owner's refusals | `build` for accepted arms; refused arms are recorded |
| `build` | A control is added (unless `control: false`), each arm is built by the target. A target's own check can refuse an arm here (`ArmRefused`) | `spike` or `full`; with `--review`, a pause before any arm runs |
| `spike` | Each arm runs trial 0 of every spike case. A candidate is gated by a failed hard gate, by `spike_gate`, and by `spike_gate_over_incumbent`. Controls are never gated | `full` for the arms that passed and the arms `spike_carries` sends on |
| `full` | The evaluation's hashes are verified again; each surviving arm runs every full-stage case for every trial. Cells already run at the spike run are reused | `select` |
| `compose` | Only with `compose: true` and at least two parts: one compose call writes one arm `e<n>-c1`, which is checked, built, run on the spike run (carrying its held-back parts when it passes) and on the full run ([compose slot](topologies.md#the-compose-slot)) | `select`; the parts it does not carry are recorded `gated` |
| `select` | The topology's rule picks the epoch's winner or none ([selection](selection.md)) | `record` |
| `record` | One row per arm; the selection and the new incumbent are saved. **Promote** is this step's part: when the epoch has a winner, it becomes the incumbent, the next harness (`v1`, `v2`, …), and a `promote` event says so | `reflect` when declared, else the next epoch, or `finalise` |
| `reflect` | Only with `reflect: true` and at least one candidate scored on the full run ([reflect](#reflect)) | the next epoch, or `finalise` |
| `finalise` | **Confirm**: when the benchmark has held-out cases: the hashes are verified, the base and the incumbent are scored on the held-out set once, and the held-out rule confirms the winner or drops it. Failure routing runs once more over every cell | `carry_over` or `reported` |
| `carry_over` | Base and winner run again on each declared model ([carry-over](../guides/carry-over.md)) | `reported` (the cap running out ends the stage, not the climb) |

## The terminals

A climb has exactly one terminal (`Terminal`), written once to `state.json` and to
`events.jsonl`. A second one raises `TerminalAlreadyWritten`.

| Terminal | Reached by | `winner_id` · `leader_id` |
|---|---|---|
| `reported` | The walk finished: epochs ran out (or `--last-epoch` cut them), or the mechanism did not bind | the confirmed winner, or none · none |
| `stopped` | `BudgetExhausted`: the cap could not cover the next cell or proposer call, or a cell or proposer call cost enough to pass the cap | none · the incumbent at that moment, unconfirmed by any held-out set; none when it is still `base` |
| `failed` | Any other error the package raises on purpose (`AutoHillclimbError`): `BaselineFailed`, `EvaluationDrift`, a `SandboxError`, a `LedgerConflict` | none · the incumbent at that moment, as for `stopped` |

Only a `reported` climb names a winner. A run directory written before `leader_id` existed
holds a stopped or failed climb's incumbent in `winner_id`; replay's current rule reads it as
the leader.

The terminal's `reason` says which. With `reported` it is one of: "a winner cleared the
noise reading" (confirmed on the held-out set), "a winner cleared the noise reading;
unconfirmed: no held-out cases" (the climb scored no held-out case, so nothing confirmed it
and `release` refuses it), "no arm cleared the noise reading", "the noise reading was not measured, so
no arm could be selected", the held-out rule's reason, the unbound mechanism's reason, or "no
epoch ran: the climb was ended after the baseline (last-epoch 0)" (the owner ended it before
epoch 1: no proposer call was made and the held-out set was not scored, since no arm existed
for it to confirm).

Two outcomes are not terminals:

- **refused** — `ClimbRefused` or `ClimbDrift` at `declare` (an unknown adapter, a surface
  mismatch, a leak between splits, a declaration that differs from the recorded one). Nothing
  is written, or the existing run directory is left as it was. The CLI exits 2.
- **paused** — `ClimbPaused`: `run --max-cells N` started N new cells, or `run --review`
  stopped before an epoch's built arms ran, or the steering's pause hook said to wait before a cell
  or proposer call started (interactive steering: an epoch's review, an interrupt, an epoch
  boundary; [steering](steering.md#interactive)). Calls in flight finish first. No terminal; the
  next run resumes. The CLI exits 0.

When the climb ends `stopped` or `failed`, every arm it built and never ran, and every arm a
proposer wrote that was never checked, gets one row with status `abandoned`.

## What is written at each transition

| Transition | `events.jsonl` | `state.json` | `ledger.jsonl` | other files |
|---|---|---|---|---|
| declare | `declare`, `quarantine` | created with the fingerprint; `groups` when `group_key` is set; `owner_refusals` when `--refuse` is given (event `owner_refusal`) | | `climb.json` |
| baseline | `baseline`, `noise`, `unbound` | `noise_reading` | `base`, `base-repeat` (stage `baseline`) | `arms/base*/`, `variants/base*/`, cells |
| a cell ends | `cell_over_ceiling` when it cost more than its ceiling | | | one line of `cases.jsonl`, `outputs/<arm>/<case>/<trial>.txt`, `work/<arm>/<case>/<trial>/` |
| propose | `propose`, `routed` | `proposals` gains one `ProposalRecord` | `e<n>-proposer` (status `proposed` or `crashed`) | `arms/e<n>-<slot>/`, `proposals/epoch-<n>/session.jsonl`, `queues/*.jsonl` |
| check | `check` | | one `refused` row per refused arm | |
| build | `build` | | `refused` (target check) or `crashed` rows | `arms/e<n>-control/`, `variants/<arm>/` |
| spike | `spike`, `spike_carried` | | `gated`, `crashed` or `timeout` rows for arms that stop here | cells |
| full, select, record | `full`, `select`, `record`, `promote` (a winner) | `selections` gains the epoch's, `incumbent_id` becomes the winner | one row per arm at stage `full`, `selected: true` on the winner | cells |
| compose | `compose`, `spike`, `spike_carried`, `full` | `compositions` gains one `CompositionRecord` | `e<n>-composer` (kind `proposer`, stage `compose`); `e<n>-c1`'s rows | `arms/e<n>-c1/` |
| reflect | `reflect` | | `e<n>-reflector` (kind `proposer`, stage `reflect`, status `proposed` or `crashed`) | one line of `lessons.jsonl` |
| finalise | `finalise`, `unconfirmed`, `routed` | `held_out` | `base` and the winner at stage `finalise` | cells, `queues/` |
| carry_over | `carry_over`, `carried` | `carry_over` | `base@<label>`, `<winner>@<label>` at stage `carry_over` | cells |
| terminal | `terminal` | `terminal` | `abandoned` rows on `stopped` and `failed` | |

The event names are a closed list: [vocabularies](../reference/vocabularies.md#events).

## Resume

A run is a replay. Three records make finished work free, and nothing else is remembered:

- **A recorded cell is never run again.** The runner reads `cases.jsonl` and skips every
  cell whose key `(arm, case, trial)` is there.
- **A recorded proposal is never asked for again.** `state.json` holds one
  `ProposalRecord` per epoch; on resume the engine reloads that epoch's arms from
  `arms/<id>/arm.json` instead of calling the proposer.
- **An attempt's ledger row is written once.** `ledger.jsonl` refuses a second row with the
  same key (arm id, and whether it is the finalise row); a second row with a different status
  raises `LedgerConflict`.

So an interrupted climb and an uninterrupted one write the same ledger. On resume:

- The declaration must be the recorded one. The YAML is reloaded and compared field by field
  with `climb.json`; a difference is `ClimbDrift`, and `climb.json` itself edited after the
  start is caught by its fingerprint in `state.json`.
- The base must be the recorded one: its surface files are hashed again and compared with
  `base_hash`; a difference is `ClimbDrift` ([frozen evaluation](frozen-evaluation.md#the-base-is-frozen)).
- The spend gate is rebuilt from the records: every cell's cost and every proposal's cost is
  counted again (`BudgetGuard.restore`), so the cap holds across processes
  ([spend](spend.md)).
- Arms are built again (variants are not trusted across processes); the target's `build`
  must be repeatable.
- A cell that was in flight when the process died has no line in `cases.jsonl` and runs
  again. Its reservation is still open in `reservations.jsonl`: it is marked `lost` and
  charged to the cap ([spend](spend.md#the-cap-across-resumes)).
- A line of an append-only file cut off by a kill (no trailing newline) is not a record: it
  is ignored on read and replaced by the next append.
- A climb with a terminal returns that terminal and runs nothing.
- An epoch with a record in `compositions` is never composed again; its arm is reloaded from
  `arms/e<n>-c1/arm.json`.
- An epoch with a line in `lessons.jsonl` is never reflected again; a reflect call in flight
  when the process died has no line, is marked `lost`, and is made again.

## Reflect

With `reflect: true` (proved offline, with the fake proposer and with `claude_code` against a
stand-in `claude` command; neither run live), a recorded
epoch gets one more call to the climb's proposer, which must also implement the `Reflector`
port. Its working copy has no slots: the ledger, the search cells (never held-out ones), the
epoch's arms' diffs under `attempts/`, and `feedback/epoch.md`, each arm with its full-stage
score and its change. It returns a **part reading** per arm (`helped`, `hurt`,
`no_observed_effect`, `confounded`) and at most one **lesson**: a cue, the lesson, the cells
it rests on and a confidence. The call reserves and settles through the runner like a proposer
call (`reflect_key`), so it counts against the cap and a call that passes it stops the climb.

The engine checks the answer before it is written: readings of arms outside the epoch are
dropped, and the lesson is refused unless its arm is one of the epoch's and every cell it
cites is a recorded search cell. A refused lesson is kept in `lessons.jsonl` with its reason
and never shown. Selection never reads `lessons.jsonl`. A later climb with `priors: true`
sees a lesson only when its arm was kept and the held-out set confirmed the climb's winner
through it (the winner, or a kept arm it was built on); a climb without a held-out set shows
none.

```
record ─▶ reflect ─▶ lessons.jsonl (append-only) ─▶ priors.md of a later climb, gated:
          one call      readings + 0..1 lesson          not refused · arm kept · held-out confirmed
```
