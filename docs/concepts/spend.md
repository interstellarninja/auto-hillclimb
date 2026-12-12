# Spend

One guard holds the cap. Before a cell, a proposer call or a classifier call starts, the guard
reserves what it is expected to cost; if the cap cannot cover that, the call is not started and
the climb ends `stopped`. After the call, the reservation is replaced by the true cost. Nothing in the
protocol can raise the cap.

Code: `services/budget.py` (`BudgetGuard`), the choke point `engine/runner.py` (`Runner`),
prices in `services/metering.py`. Terms are in the [vocabulary](vocabulary.md).

## Reserve, settle, release

```
reserve(key)  amount = rate(key)
              start only if  spent + reserved + amount ≤ cap_usd
                        and  the same holds inside the key's phase, if that phase has a cap
settle(r, x)  reserved −= r.amount;  spent += x;  x is remembered as a measured rate
release(r)    reserved −= r.amount;  nothing is spent (a call that never ran to an end)
```

Calls in flight hold their reservations, so cells started in parallel cannot overshoot the
cap together.

**The rate** is the guard's expectation of one call, from what it has measured so far:

```math
\text{rate}(\text{cell on case } c) =
\begin{cases}
\max(\text{measured costs of cells on } c) & \text{if any} \\
\max(\text{measured costs of any cell}) & \text{else, if any} \\
\text{the budget's cell estimate} & \text{else}
\end{cases}
```

```math
\text{rate}(\text{proposer call}) =
\begin{cases}
\max(\text{measured proposer calls}) & \text{if any} \\
\text{the budget's proposer estimate} & \text{else (default 0)}
\end{cases}
```

A failure classifier call is rated the same way on its own measurements, else
`classifier_estimate_usd` (default 0).

The dearest measured rate is used on purpose: the cap is safe against the expensive cases,
not the average ones.

**Phases.** Two parts of a climb can carry caps of their own, so one cannot spend the other's
share:

| Phase | Keys in it | Cap |
|---|---|---|
| `baseline` | cells of the arms `base` and `base-repeat` (their held-out cells at finalise too) | `budget.baseline_cap_usd` |
| `epochs` | every proposer and classifier call and every other arm's cells (controls, candidates, carry-over arms) | `budget.epochs_cap_usd` |

## What a cell is charged

The runner settles every cell at what it is known to have cost:

| How the cell ended | Agent cost charged | `cost_estimated` |
|---|---|---|
| scored | the target's `cost_usd`, or its usage priced by the meter | false |
| inconclusive (scoring raised) | the measured agent cost; no judge cost | false, unless the agent cost was unknown |
| staging failed (`stage` raised) | 0: the target was never called | false |
| the target raised `TargetError(usage=rows)` | the rows, priced (an empty tuple: 0) | false |
| the target raised anything else, or `TargetError` with no usage | the reservation | true |
| timed out (`case_timeout_s`) | the reservation | true |
| cancelled, or the process died | nothing recorded; the reservation is released; the cell runs again on resume | |

The judge's cost (`CaseScore.cost_usd`, or its usage priced) is added for a scored cell. A
target that knows what a failed run spent should raise `TargetError(..., usage=rows)` so the
ledger holds a true figure instead of an estimate.

## The simulated user's calls

In mode `interactive` each cell is a conversation with a simulated user
([run modes](steering.md#run-modes)). Its replies are part of the cell: the runner prices each
one (its usage rows, role `user`, or the cost it reports), adds it to the cell's
`user_cost_usd`, and settles the cell at the agent's, the judge's and the user's cost together
under the cell's one reservation. So the user's calls count against the cell ceiling and the cap
like the agent's. Each reply is written to the cell's `<t>.user-calls.jsonl` as it is given,
beside its working folder and out of the agent's reach; when a cell lost in flight runs again
on resume (its reservation already charged), it is given those replies in order and none is
asked for again. The golden user costs nothing.

## The cell ceiling

Each cell runs under a ceiling: `budget.cell_ceiling_usd`, or the amount reserved for it when
that is not declared. The target is told the whole ceiling (`Limits.max_cost_usd`); the
benchmark is told what is left after the agent's cost, and a judge must not pass it (a
criterion it cannot afford is `ungraded`). A cell that costs more than its ceiling is still
settled at its true cost; it is flagged `over_ceiling: true` and the event
`cell_over_ceiling` records the cost, the ceiling and the reservation.

## Nested calls in a cell

In mode `auto` a target that runs its own loop through the choke point (`LoopRunner`) makes
every model call of the cell through `engine/runner.CellCalls`, one model call at a time:

```
nested call:  start only if  cell spent + in flight + estimate <= cell ceiling
                       and   depth <= max_depth, children of its parent < max_fan_out,
                             calls made < max_steps
              settle:  what it reported, else its usage priced, else its estimate
cell:         agent cost = what the loop spent outside its calls + every nested call's cost
```

A call a cap would refuse is never started: it is recorded `refused` with the cap
(`stopped_by`), the target gets `LoopStopped`, and every later call of the run is refused
too. The target ends its run with what it has and the cell is scored on that, with every cent
it spent recorded in `nested/<arm>/<case>/<t>.jsonl`. So a loop cannot take a cell past its
ceiling, however deep or wide it recurses. A cell whose process died mid-loop is charged its
reservation on resume and run again; each nested call the earlier attempt settled is given
back from its record (`replayed`, matched on call id and request hash) and never made again.
It is counted in the rerun cell at its recorded cost, so the cell records what an
uninterrupted run would; at the gate that call is charged twice (once in the lost
reservation), which errs on the side of the cap.

## Passing the cap

A reservation can be smaller than the true cost. When settled spend passes the cap:

- after a stage's cells, every arm of the stage is recorded `stopped` and the climb ends
  `stopped`;
- after a proposer call, the climb ends `stopped` before its arms are checked.

So the cap can be passed by at most what was in flight when it was passed. Declaring
`cell_ceiling_usd` and an adapter that enforces it bounds that.

## The proposer call

The proposer is reserved and settled like a cell, under the key `(proposer, round-<n>, 0)` (the stored key kept its old spelling, so a resume still matches `reservations.jsonl`).
The reservation is passed to it as the brief's `max_cost_usd` (none when the reservation is
0). A proposer that raises is charged its reservation; its row is `crashed`, and the epoch has
no arms.

A compose call (`compose: true`) is a proposer call too: key `(proposer, compose-<n>, 0)`,
rated and charged as the proposer call is, recorded in `state.json` (`compositions`) and
counted again on resume. The composed arm's cells, and its carried parts' full-stage cells,
are cells like any other. When a compose call or those cells pass the cap, the epoch's arms
already scored on the full run are recorded `stopped`.

A reflect call (`reflect: true`) is a proposer call too: key `(proposer, reflect-<n>, 0)`,
rated on the measured proposer calls, its reservation passed as `max_cost_usd`. One that
raises, or whose usage cannot be priced, is charged its reservation and reads nothing. Its
cost is in its `lessons.jsonl` line, counted again on resume; one that takes the spend past
the cap ends the climb `stopped`.

## The classifier call

A failure classifier is asked through the same gate, under the key
`(classifier, <stage>-<epoch>:<case>, 0)`. It returns a route, or a `Classification` with the
call's usage or cost; a route alone is charged nothing. A classifier that raises, or whose
usage names a model with no price, is charged its reservation. Each call is a record in
`state.json` (`classifications`); a call that takes the spend past the cap ends the climb
`stopped`.

## The driver call

An auto steering driver is asked through the same kind of gate, built for its goal: the cap is
what the goal's `cap_usd` leaves after the declared caps of the climbs it started, and the
key is `(driver, step-<n>, 0)`, rated at `driver_estimate_usd` until one is measured. A driver
call the gate cannot cover is not made, and the goal ends `budget`. A driver that raises, or
whose usage names a model with no price, is charged its reservation. Each call's cost is in
`drive.jsonl`; the goal's own `reservations.jsonl` journals it, and a call lost in flight is
charged on resume ([auto steering](steering.md#driver-spend)).

## The simulated owner's calls

A simulated owner that calls a model (its `estimate_usd` is not None) is asked through the
climb's own gate, rebuilt from the run directory before each turn: the key is
`(owner, turn-<n>, 0)`, rated at the owner's `estimate_usd` until one is measured, in the
`epochs` phase. Its start turn is not metered and must make no call. A turn the gate cannot
cover is not made, and the owner stops with the climb where it is. An owner that raises, or
whose usage names a model with no price, is charged its reservation. Each turn is a line of
`owner-calls.jsonl` with the view's hash and its cost, journalled in `reservations.jsonl`; a
resumed climb shown the same view is given the recorded turn and makes no call, and a turn
lost in flight is charged on resume. An owner that calls no model (`scripted`) is never
reserved or recorded.

## The cap across resumes

The guard lives in one process. When a climb resumes, the guard is rebuilt from the records:
every cell in `cases.jsonl`, every proposal and every classifier call in `state.json` is counted
again with its cost,
and each becomes a measured rate. So one cap holds for the whole climb, however many runs it
takes. A call that was in flight when a process died has no record of its own, so the runner
keeps a journal (`reservations.jsonl`): an entry opens before a call may spend and closes once
its cost is recorded. On resume every entry still open is marked `lost` and charged what was
reserved for it, on that resume and every later one; the cell runs again. A run directory
written before the journal existed has none, and nothing is charged for it.

## Prices

A target or judge that reports tokens and no cost is priced by `PriceTableMeter`: a table of
published prices per model, each row citing the page and the date it was read
(`services/metering.py`). The table holds Anthropic's Claude models and OpenAI's GPT models;
a model priced by the length of its prompt (Claude Haiku 5.5 over 100,000 tokens, the GPT
flagship models over 272,000) is priced call by call, a prompt counting fresh input, cache reads
and cache writes. OpenAI counts reasoning tokens as output tokens, and so does the table. A
model with no price is an error, never a guess: the cell becomes
`inconclusive` and is charged its reservation; a failed run whose usage names such a model is
`crashed` and charged its reservation, with the model named in its error. A target on a model
the table does not price should report `cost_usd` itself. The hermes, pi and openclaw targets
check their declared model (and each carry-over model) against the table when they are built,
so a climb on an unpriced model is refused before it starts.

## Estimates printed before a run

- `run` prints the carry-over plan when `carry_over` is declared:
  `2 arms × cases × trials × cell estimate` per model.
- `bench score lab` prints the judging estimate and makes no call when it is over its cap.
