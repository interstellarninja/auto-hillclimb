# The climb state machine

A climb is one walk through a fixed state machine, from `declare` to exactly one terminal.
The machine is code (`src/auto_hillclimb/engine/machine.py`); no declaration adds a state or
an edge, though a declaration can remove some (no cheap cases, no held-out set, no control).
Every exit from a gate is one ledger row, and a run is a replay: running the same declaration
again walks the machine from the start and finds finished work already on disk.

Terms used here are defined in the [vocabulary](vocabulary.md).

## The states

```mermaid
stateDiagram-v2
    state next_round <<choice>>
    [*] --> declare
    declare --> baseline
    baseline --> reported : the mechanism does not bind
    baseline --> next_round : noise read
    next_round --> propose : a round remains
    next_round --> finalise : no round remains
    propose --> check
    check --> build : an arm is accepted
    check --> next_round : no arm is accepted
    build --> cheap : the benchmark has cheap cases
    build --> full : no cheap cases
    build --> next_round : no arm was built
    cheap --> full : an arm passed
    cheap --> next_round : no arm passed
    full --> select
    select --> record
    record --> next_round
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
    running --> paused : max-cells reached or review requested
    paused --> running : run the same declaration again
    stopped --> [*]
    failed --> [*]
```

| State | What happens | Leaves for |
|---|---|---|
| `declare` | The declaration is validated; the target's surface must equal the declared one; unknown and quarantined case ids are checked; the held-out set is checked for leaks (`split_by`); the run directory is created, or the stored declaration is compared with this one | `baseline`; a refusal writes nothing and is not a terminal |
| `baseline` | The evaluation's hashes are verified. The base arm is built (twice with `noise_reading: repeat`), the target's `preflight` is called if it has one, and the base is scored on every full-stage case for every trial. The noise reading is computed | the first round; `reported` when `binds` is declared and the base does not show the fact; `failed` when the base is not scored on every case |
| `propose` | Failed cases are routed (when `failure_routing` is declared), a working copy is opened, the proposer is called once through the spend gate, and an arm is collected from each slot it touched | `check` |
| `check` | Each arm is checked by the engine ([action space](action-space.md)) and against the owner's refusals | `build` for accepted arms; refused arms are recorded |
| `build` | A control is added (unless `control: false`), each arm is built by the target. A target's own check can refuse an arm here (`ArmRefused`) | `cheap` or `full`; with `--review`, a pause before any arm runs |
| `cheap` | Each arm runs trial 0 of every cheap case. A candidate is gated by a failed hard gate, by `cheap_gate`, and by `cheap_gate_over_base`. Controls are never gated | `full` for the arms that passed and the arms `cheap_carries` sends on |
| `full` | The evaluation's hashes are verified again; each surviving arm runs every full-stage case for every trial. Cells already run at the cheap stage are reused | `select` |
| `select` | The topology's rule picks the round's winner or none ([selection](selection.md)) | `record` |
| `record` | One row per arm; the selection and the new incumbent are saved | the next round, or `finalise` |
| `finalise` | When the benchmark has held-out cases: the hashes are verified, the base and the incumbent are scored on the held-out set once, and the held-out rule confirms the winner or drops it. Failure routing runs once more over every cell | `carry_over` or `reported` |
| `carry_over` | Base and winner run again on each declared model ([carry-over](../guides/carry-over.md)) | `reported` (the cap running out ends the stage, not the climb) |

## The terminals

A climb has exactly one terminal (`Terminal`), written once to `state.json` and to
`events.jsonl`. A second one raises `TerminalAlreadyWritten`.

| Terminal | Reached by | `winner_id` · `leader_id` |
|---|---|---|
| `reported` | The walk finished: rounds ran out (or `--last-round` cut them), or the mechanism did not bind | the confirmed winner, or none · none |
| `stopped` | `BudgetExhausted`: the cap could not cover the next cell or proposer call, or a cell or proposer call cost enough to pass the cap | none · the incumbent at that moment, unconfirmed by any held-out set; none when it is still `base` |
| `failed` | Any other error the package raises on purpose (`AutoHillclimbError`): `BaselineFailed`, `EvaluationDrift`, a `SandboxError`, a `LedgerConflict` | none · the incumbent at that moment, as for `stopped` |

Only a `reported` climb names a winner. A run directory written before `leader_id` existed
holds a stopped or failed climb's incumbent in `winner_id`; replay's current rule reads it as
the leader.

The terminal's `reason` says which. With `reported` it is one of: "a winner cleared the
noise reading", "no arm cleared the noise reading", "the noise reading was not measured, so
no arm could be selected", the held-out rule's reason, or the unbound mechanism's reason.

Two outcomes are not terminals:

- **refused** — `ClimbRefused` or `ClimbDrift` at `declare` (an unknown adapter, a surface
  mismatch, a leak between splits, a declaration that differs from the recorded one). Nothing
  is written, or the existing run directory is left as it was. The CLI exits 2.
- **paused** — `ClimbPaused`: `run --max-cells N` started N new cells, or `run --review`
  stopped before a round's built arms ran. No terminal; the next run resumes. The CLI exits 0.

When the climb ends `stopped` or `failed`, every arm it built and never ran, and every arm a
proposer wrote that was never checked, gets one row with status `abandoned`.

## What is written at each transition

| Transition | `events.jsonl` | `state.json` | `ledger.jsonl` | other files |
|---|---|---|---|---|
| declare | `declare`, `quarantine` | created with the fingerprint; `groups` when `group_key` is set; `owner_refusals` when `--refuse` is given (event `owner_refusal`) | | `climb.json` |
| baseline | `baseline`, `noise`, `unbound` | `noise_floor` | `base`, `base-repeat` (stage `baseline`) | `arms/base*/`, `variants/base*/`, cells |
| a cell ends | `cell_over_ceiling` when it cost more than its ceiling | | | one line of `cases.jsonl`, `outputs/<arm>/<case>/<trial>.txt`, `work/<arm>/<case>/<trial>/` |
| propose | `propose`, `routed` | `proposals` gains one `ProposalRecord` | `r<n>-proposer` (status `proposed` or `crashed`) | `arms/r<n>-<slot>/`, `proposals/round-<n>/session.jsonl`, `queues/*.jsonl` |
| check | `check` | | one `refused` row per refused arm | |
| build | `build` | | `refused` (target check) or `crashed` rows | `arms/r<n>-control/`, `variants/<arm>/` |
| cheap | `cheap`, `cheap_carried` | | `gated`, `crashed` or `timeout` rows for arms that stop here | cells |
| full, select, record | `full`, `select`, `record` | `selections` gains the round's, `base_id` becomes the winner | one row per arm at stage `full`, `selected: true` on the winner | cells |
| finalise | `finalise`, `unconfirmed`, `routed` | `held_out` | `base` and the winner at stage `finalise` | cells, `queues/` |
| carry_over | `carry_over`, `carried` | `carry_over` | `base@<label>`, `<winner>@<label>` at stage `carry_over` | cells |
| terminal | `terminal` | `terminal` | `abandoned` rows on `stopped` and `failed` | |

The event names are a closed list: [vocabularies](../reference/vocabularies.md#events).

## Resume

A run is a replay. Three records make finished work free, and nothing else is remembered:

- **A recorded cell is never run again.** The runner reads `cases.jsonl` and skips every
  cell whose key `(arm, case, trial)` is there.
- **A recorded proposal is never asked for again.** `state.json` holds one
  `ProposalRecord` per round; on resume the engine reloads that round's arms from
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
