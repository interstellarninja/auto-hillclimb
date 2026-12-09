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
| `rounds` | every proposer and classifier call and every other arm's cells (controls, candidates, carry-over arms) | `budget.rounds_cap_usd` |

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

## The cell ceiling

Each cell runs under a ceiling: `budget.cell_ceiling_usd`, or the amount reserved for it when
that is not declared. The target is told the whole ceiling (`Limits.max_cost_usd`); the
benchmark is told what is left after the agent's cost, and a judge must not pass it (a
criterion it cannot afford is `ungraded`). A cell that costs more than its ceiling is still
settled at its true cost; it is flagged `over_ceiling: true` and the event
`cell_over_ceiling` records the cost, the ceiling and the reservation.

## Passing the cap

A reservation can be smaller than the true cost. When settled spend passes the cap:

- after a stage's cells, every arm of the stage is recorded `stopped` and the climb ends
  `stopped`;
- after a proposer call, the climb ends `stopped` before its arms are checked.

So the cap can be passed by at most what was in flight when it was passed. Declaring
`cell_ceiling_usd` and an adapter that enforces it bounds that.

## The proposer call

The proposer is reserved and settled like a cell, under the key `(proposer, round-<n>, 0)`.
The reservation is passed to it as the brief's `max_cost_usd` (none when the reservation is
0). A proposer that raises is charged its reservation; its row is `crashed`, and the round has
no arms.

## The classifier call

A failure classifier is asked through the same gate, under the key
`(classifier, <stage>-<round>:<case>, 0)`. It returns a route, or a `Classification` with the
call's usage or cost; a route alone is charged nothing. A classifier that raises, or whose
usage names a model with no price, is charged its reservation. Each call is a record in
`state.json` (`classifications`); a call that takes the spend past the cap ends the climb
`stopped`.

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
(`services/metering.py`). A model with no price is an error, never a guess: the cell becomes
`inconclusive` and is charged its reservation; a failed run whose usage names such a model is
`crashed` and charged its reservation, with the model named in its error. A target on a model
the table does not price should report `cost_usd` itself.

## Estimates printed before a run

- `run` prints the carry-over plan when `carry_over` is declared:
  `2 arms × cases × trials × cell estimate` per model.
- `bench score lab` prints the judging estimate and makes no call when it is over its cap.
