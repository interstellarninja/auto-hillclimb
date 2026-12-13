# Paths a climb takes

Every way a climb can go, named, with what it leaves in the run directory. A path is
descriptive: it is a family of runs through the [state machine](state-machine.md), read off
the ledger after the fact. Each path below was produced on the fake target from
`examples/fake_climb.yaml` with one change to the declaration or the command, unless it says
otherwise.

## Notation

| Mark | Party |
|---|---|
| `O` | the owner |
| `E` | the engine |
| `G` | the spend gate |
| `P` | the proposer |
| `T` | the target |
| `B` | the benchmark |
| `→` | control passes |
| `‖` | in parallel: `(T ‖ T)` |
| `…` | across epochs or runs |
| `(note)` | what that party did: `E(refuse)`, `G(no)` |

One full epoch is `E → P → E → (T ‖ T ‖ T) → B → E`: the engine asks the proposer, checks
and builds the arms, the target runs them in parallel, the benchmark scores, the engine
selects and records.

## The map

```mermaid
flowchart TD
    D["declare"] -->|refused| X1["nothing written"]
    D --> BL["baseline"]
    BL -->|"base not scored"| F1["failed"]
    BL -->|"mechanism unbound"| R0["reported, no epoch run"]
    BL --> RD["epochs"]
    RD -->|"cap reached"| S1["stopped"]
    RD -->|"max-cells or review"| PA["paused, resume later"]
    RD --> FI["finalise"]
    FI -->|"held-out does not confirm"| R1["reported, no winner"]
    FI -->|"no arm cleared the noise"| R2["reported, no winner"]
    FI -->|"winner confirmed"| CO{"carry_over declared?"}
    CO -->|"no"| R3["reported, winner"]
    CO -->|"yes"| CV["carry-over verdicts"] --> R3
```

## 1. A clean win

```
E → (T ‖ T) → B → E(noise) → P → E → (T ‖ T ‖ T) → B → E(select a1) … → E(finalise) → (T ‖ T) → B → E(confirm)
```

The base and its repeat are scored, an epoch's arm clears the bars, and the held-out set
confirms it.

| Record | Value |
|---|---|
| ledger | `base`, `base-repeat` (`baseline`, `scored`); per epoch `e<n>-proposer` (`proposed`), refused rows if any, `e<n>-control` and candidates (`full`, `scored`, the winner `selected: true`); `base` and the winner at `finalise` |
| events | `declare baseline noise` then per epoch `propose check build spike full select record`, then `finalise terminal` |
| terminal | `reported`, `winner_id` the confirmed winner, reason "a winner cleared the noise reading" |

## 2. No winner

Same records as a clean win, but no arm clears the bars in any epoch: no row has
`selected: true`, every selection's `winner_id` is null, and the incumbent stays `base`. At
finalise only the base is scored on the held-out set.

| terminal | `reported`, no winner, reason "no arm cleared the noise reading" |
|---|---|

With `noise_reading: none` the reason is "the noise reading was not measured, so no arm could
be selected", however large a lead.

## 3. The held-out set does not confirm

```
… → E(select a1) → E(finalise) → (T ‖ T) → B → E(unconfirmed)
```

An epoch kept a winner and the held-out set does not repeat it. The `finalise` rows are
there; the event `unconfirmed` names the arm.

| terminal | `reported`, no winner, reason "e2-a1 cleared the noise reading and did not beat the base on the held-out set (0.0000 against 0.0000), so it is not the winner" |
|---|---|

## 4. The cap is hit

```
… → E → G(no) → E(stop)
```

The gate refuses a reservation (or a cell costs more than reserved and passes the cap). Every
arm of the stage that was cut gets a `stopped` row with the same reason; arms built and never
run and arms proposed and never checked get `abandoned` rows.

| Record | Value |
|---|---|
| ledger | the stage's arms `stopped`, "the spend cap was reached during the full run" |
| events | the stage's event, then `terminal` |
| terminal | `stopped`, `winner_id` none; `leader_id` the incumbent (unconfirmed by any held-out set), or none |

A proposer call the cap cannot cover stops the climb the same way, before the proposer is
called. See [spend](spend.md).

## 5. A crash mid-epoch

Two kinds, with different records.

**A cell crashes** (the target or the benchmark raises). The cell is recorded `crashed` with
its error. When the stage ends, the arm's row is `crashed` with "crashed on c2#0, c2#1"; the
arm is not eligible, and the epoch goes on with the others. A cell that does not end in
`case_timeout_s` is `timeout` the same way. A crashed base fails the climb
(`BaselineFailed`, terminal `failed`).

**The process dies** (a kill, a power cut, `Ctrl-C`). No terminal is written. Cells that ended
are in `cases.jsonl`; a cell in flight is not, and its reservation is still open in
`reservations.jsonl`. The next run marks it `lost`, charges its reservation to the cap, and
resumes (path 6).

## 6. A resume

```
run 1: E → (T ‖ T) …  ✕          run 2: E(replay records) → … → terminal
```

The same `auto-hillclimb run` on the same declaration walks the machine from the start:
recorded cells are not run, a recorded proposal is not asked for again, rows are not written
twice, and the spend gate is rebuilt from the records. `--max-cells N` makes this a deliberate
path: each run starts at most N new cells and pauses (exit 0, no terminal); the events show
`declare baseline` once per run. See [resume](state-machine.md#resume).

## 7. A refused arm

```
P → E(refuse) → E(next arm)
```

The engine's check, the owner's refusal or the target's own check refuses an arm. It gets one
`refused` row at stage `check` with the rule's reason, is never built or charged, and the
epoch continues without it. If every arm is refused, the epoch runs nothing and the next epoch
starts from the same incumbent. Reasons in the fake climb: "outside the surface: scorer.py",
"no manifest", "symlink in the arm: prompt.txt". See
[refusal rules](action-space.md#refusal-rules).

## 8. An inconclusive cell

The target's run ended and scoring raised: a judge with no verdict, or a usage row the meter
has no price for. The cell is `inconclusive`: its measured cost is kept, it has no reward, and
it is left out of the score. Within `max_inconclusive_share` of an arm's cells at a stage
(default 0.05), the arm's row stays `scored` and its reason lists them ("inconclusive on 1 of
27 cells: c01#0"); above it, the arm is `crashed`. On the base this fails the climb. Shown in
`tests/engine/test_runner.py` and `tests/engine/test_machine.py`; the fake benchmark never
raises.

## 9. An unbound mechanism

```
E → (T ‖ T) → B → E(unbound)
```

The climb declares `binds: {fact, min_share}` and the base shows the fact as `true` on fewer
than `min_share` of its baseline cells. Arms that change a mechanism the base never reaches
cannot differ, so no epoch is run and nothing is spent past the baseline.

| Record | Value |
|---|---|
| ledger | `base`, `base-repeat` only |
| events | `declare baseline noise unbound terminal` |
| terminal | `reported`, no winner, reason "the mechanism does not bind: the base arm showed budget_reached on 0 of 12 cells, below the declared share 0.50; no epoch was run" |

## 10. A carry-over verdict

```
… → E(confirm w) → E(carry_over) → (T@m ‖ T@m) → B → E(carried)
```

A winner is confirmed and `carry_over` is declared. Base and winner run again on each declared
model as `base@<label>` and `<winner>@<label>` (stage `carry_over`), and each model gets a
verdict: `carries`, `model_specific` or `not_measured`. The cap running out ends the stage,
not the climb: the models not reached are `not_measured` and the terminal is still
`reported`.

| Record | Value |
|---|---|
| ledger | two `carry_over` rows per model |
| events | `carry_over`, `carried` with the overall verdict |
| state | `carry_over`: one `CarryResult` per model |

See [carry-over](../guides/carry-over.md).

## Smaller paths

| Path | How it shows | Terminal |
|---|---|---|
| declaration refused | `ClimbRefused` or `ClimbDrift` printed, exit 2; nothing written | none |
| baseline fails | the base not scored on every case: its row `crashed`, `timeout` or `stopped` | `failed`, `BaselineFailed` |
| the evaluation drifts | a hash differs at a stage | `failed`, `EvaluationDrift` |
| the proposer fails | `e<n>-proposer` row `crashed` with the error, charged its reservation; the epoch has no arms | goes on |
| paused for review | `run --review`: after `build`, before any arm runs; diffs under `arms/` | none; run again without `--review` to continue, with `--refuse ARM=REASON` to refuse an arm |
| epochs cut | `run --last-epoch N`: event `epochs_cut`; finalise follows epoch N | as the walk ends |
| ended after the baseline | `run --last-epoch 0` (or `tell "last-epoch 0"`) before epoch 1 has a proposal: event `epochs_cut`, no proposer call, no held-out cell | `reported`, no winner, reason "no epoch ran: the climb was ended after the baseline (last-epoch 0)" |
| spike run gates every arm | `gated` rows; no full run that epoch | goes on |
