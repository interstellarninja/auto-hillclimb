# Search topologies

A topology is the shape of the lineage of candidates: which arm an epoch starts from, how many
arms it runs, and what is kept. `Climb.topology` names one of four built shapes: `race`
(the default), `line`, `archive` and `frontier`. Two shapes are sequences of climbs rather than
the lineage of one: the **ratchet**, run by hand, and the **arms race**, run by its own command.

Every topology keeps an arm by the same keep rule (`strategies/keep.py`,
[selection](selection.md)); they differ in which arm an epoch's arms are proposed from.

A topology is a `SearchStrategy` (`core/ports.py`): `plan(pool, epoch)` says the epoch's
parent, its number of arms and whether a control runs; `select(pool, attempts, noise)` says
the winner. The engine runs everything else the same way whatever the topology.

<a id="race-built"></a>

## Race (run live)

Several arms from one parent, one change each, scored beside an unchanged control. The best
arm whose lead clears the noise and the minimum effect wins ([selection](selection.md)); the
winner is the next epoch's parent. Losers stay in the ledger.

```
epoch n:   incumbent ─┬─ e<n>-control   no change
                      ├─ e<n>-a1        one change
                      ├─ e<n>-a2        one change
                      └─ e<n>-a3        one change
                                  │
           winner = best eligible lead > noise + margin and ≥ min_effect + margin, else none
                                  │
epoch n+1: winner (or the same incumbent) ─┬─ r<n+1>-control ...
```

```mermaid
flowchart LR
    P["incumbent"] --> C["control"]
    P --> A1["arm a1"]
    P --> A2["arm a2"]
    P --> A3["arm a3"]
    C --> S{"select"}
    A1 --> S
    A2 --> S
    A3 --> S
    S -- "a winner" --> N["next epoch from the winner"]
    S -- "none" --> M["next epoch from the same incumbent"]
```

| Declaration | Effect |
|---|---|
| `arms_per_epoch: n` | the proposer gets slots `a1 … an` |
| `control: false` | no control arm runs |
| `budget.max_epochs` | how many epochs; `run --last-epoch N` ends sooner |

<a id="two-stage-race-built"></a>

## Two-stage race (proved offline)

When the benchmark has `spike` cases, every arm first runs trial 0 of each spike case, and
only the arms that pass go on to the full run. The cells run at the spike run are reused
at the full run, so the spike run costs nothing extra for an arm that passes.

```
built arms ──▶ spike run (trial 0 of the spike cases) ──▶ full run (every case, every trial)
                 │ a hard gate failed           ──▶ gated
                 │ mean below spike_gate        ──▶ gated
                 │ not above the incumbent's    ──▶ gated, unless a passing slot carries it
                 │   mean on the same cases
                 │   (spike_gate_over_incumbent)
```

A control is never gated. An arm stopped at the spike run gets a ledger row with status
`gated` and the reason.

| Declaration | Effect |
|---|---|
| `spike_gate: x` | a candidate needs a mean spike-run score of at least `x` (default 0) |
| `spike_gate_over_incumbent: true` | a candidate must also score above the incumbent's mean on the same spike cases, over all the incumbent's trials of them |

<a id="combined-arms-built"></a>

## Combined arms (proved offline)

`spike_carries` names, per slot, the slots whose arms go to the full run with it when it
passes the spike run. It is for a combined arm and its parts: the combination is `a3`, its
parts are `a1` and `a2`, and when `a3` passes, the parts run at the full run too so the
full run can say which part does the work.

```yaml
arms_per_epoch: 3
spike_gate_over_incumbent: true
spike_carries: {a3: [a1, a2]}
```

```
a3 (a1 + a2) passes spike ──▶ a1 and a2 go to full though they did not beat the incumbent
```

Only an arm gated for not beating the incumbent is carried. An arm stopped by a hard gate, by
`spike_gate`, or by a crash is never carried. The event `spike_carried` records each carry.

## The compose slot

Status: proved offline (the fake proposer, and `claude_code` against a stand-in `claude`
command; neither run live). With `compose: true` the
loop writes the combined arm itself. After an epoch's full run, one more call to the climb's
proposer (it must implement the `Composer` port) reads the epoch's arms, their diffs under
`attempts/`, their scored search cells (never held-out ones) and `feedback/compose.md`, and
writes ONE arm in slot `c1`: the **composed arm** `e<n>-c1`, whose **parts** are the epoch's
candidates that reached the full run or were held back at the spike run for not beating
the incumbent. It may merge them, revise one, or keep the best.

```
a1 ─┐                                      ┌─ c1 passes spike ─▶ c1 + held-back parts ─▶ full
a2 ─┼─ spike ─▶ full ─▶ compose (one call) ─┤                                              │
a3 ─┘   (parts not over the base held back) └─ c1 gated ─▶ held-back parts recorded gated   │
                                                         select over every full arm ◀────────┘
```

The composed arm is checked, built and staged like any arm, and is a combined arm whose
carries are implied: when it passes the spike run, each held-back part goes to the full
stage with it (event `spike_carried`, `with: e<n>-c1`), so the full run can say which part
does the work. Selection runs once, over every arm of the epoch that reached the full run,
with the same keep rule. The composer read the same search cells the epoch is selected on, so
a composed winner leans on them more than a proposed one; the held-out set is its guard, as for
any winner. An epoch with fewer than two parts makes no call. The call is metered as a proposer
call (key `(proposer, compose-<n>, 0)`) and its arm's cells count against the cap. The
ledger records the epoch's shape: the `e<n>-composer` row at stage `compose`, then
`e<n>-c1`'s rows; `state.json` keeps the call in `compositions`. A climb without `compose` runs,
records and replays exactly as before. With `run --review`, the climb also pauses once the
composed arm is built and before it runs, as it does for the epoch's proposed arms.

<a id="comparison-only-slots-built"></a>

## Comparison-only slots (proved offline)

`comparison_slots: [a4]` names slots whose arms are run and reported beside the others and are
never selected. The standing's note says `comparison only: never selected`. Use it for a
reference point, such as a known-good change from elsewhere, that should be measured on the
same cases without being kept.

<a id="line-built"></a>

## Line (proved offline)

One arm an epoch from the incumbent, no control. The arm is kept when it clears the keep rule
against the incumbent; otherwise the next epoch starts from the same incumbent.

```
v0 ─▶ v1 (kept) ─▶ v2 (not kept: epoch 3 starts from v1 again) ─▶ v3 (kept) ─▶ …
```

The published line loops (the two autoresearch loops in the design record's survey) keep a
change when it scores higher and reset the working tree when it does not. Here the keep rule
replaces "scores higher": a lead inside the noise reading, or under the minimum effect, is not
kept. The reset is what starting the next epoch from the same incumbent does; the loser is not
deleted but stays in the ledger with its diff, like every arm.

```yaml climb
id: line-example
target: fake
benchmark: fake
proposer: fake
reward_id: criterion_pass_rate
surface: {kind: prompt, root: harness, include: [prompt.txt], max_files_changed: 1}
topology: line
arms_per_epoch: 1
control: false
budget: {cap_usd: 1.0, max_epochs: 5, case_timeout_s: 30, trials: 1, cell_estimate_usd: 0.01}
```

A line must declare `arms_per_epoch: 1` and `control: false`; anything else is refused, so the
declaration says what runs.

## Parent and incumbent

The race and the line propose each epoch from the incumbent. The archive and the frontier
separate the two:

| Term | Race, line | Archive, frontier |
|---|---|---|
| **parent** (`EpochPlan.parent_id`) | the incumbent | drawn from the pool or the front |
| **incumbent** (`Pool.incumbent_id`) | the base, then each promoted arm | the same |
| what an epoch's arms are compared with | the incumbent | the incumbent, whatever their parent |
| the spike run's bar (`spike_gate_over_incumbent`) | the incumbent's spike score | the parent's spike score |
| a control | when `control` is on | only when the parent is the incumbent |
| the climb's winner | the last incumbent, if the held-out set confirms it | the same |

Pool and front membership decide parents only. The arm sent to the held-out set is always the
incumbent, and an arm becomes the incumbent only by clearing the keep rule against the
incumbent before it, so the noise reading, the minimum effect and the held-out check apply to
every topology by construction. A control is a rerun of the incumbent beside its challengers;
an epoch drawn from another parent runs none.

The draw is seeded from the climb's id and the epoch, so a resumed climb and a replay draw the
same parent. Replay reports an epoch whose arms were proposed from another parent than the one
the strategy plans under the rule being replayed (`parent_differs`).

<a id="archive-built"></a>

## Archive (proved offline)

Every workable arm stays a possible parent: scored, not a control, not in a comparison slot, no
hard gate failed and no hard threshold missed. The base is one. Each epoch's parent is drawn
with a weight that rises with the arm's score and falls with how many of its children reached
the full run, so a weaker arm can still lead to a later win.

```
        base                  weight(a) = s(a) · h(a)
       /  |  \               s(a) = 1 / (1 + exp(-10 · (score(a) - 0.5)))
     a1   a2   a3             h(a) = 1 / (1 + children(a))
    / \        |
  a4   a5      a6             parent ~ weight / Σ weight
```

The weight is the Darwin Gödel Machine's parent choice (`score_child_prop`), with `score` the
arm's full-stage score in [0, 1] and `children` the arms in the pool proposed from it.

<a id="frontier-built"></a>

## Frontier (proved offline)

Keep every workable arm that has the top score on at least one case; draw each epoch's parent
from that front. For benchmarks whose cases pull in different directions.

```
case:      c1   c2   c3
a1         0.9  0.2  0.5   on the front of c1 and c3
a2         0.4  0.8  0.5   on the front of c2 and c3
a3         0.3  0.3  0.4   on no front

front(c)   the arms whose score on c is the top score on c
pruned     arms taken out, lowest mean first, while every front they are on keeps another
weight(a)  the number of fronts a is on after pruning; parent ~ weight
```

This is GEPA's parent choice over its per-case Pareto front. Case scores are the climb's
`aggregate` per case (`core/aggregate.case_scores`).

## Ratchet (a sequence of climbs)

A sequence of climbs in which the case set only grows and each winner is the next base. No
engine code: each step is a command a person runs, and the case set is frozen inside each
climb. By hand it is proved offline by parts (each step's command has its own tests); as one
command it is planned.

```
climb n ──▶ failures (routed harness, plus live and carry-over misses)
   │              │ capture ──▶ person reviews ──▶ import-traces (frozen, hashed)
   ▼              ▼
winner ──▶ base of climb n+1, on case set n + captured
```

In auto steering a driver can run the sequence: a step with `source_climb` starts a climb from an
earlier climb's incumbent ([auto steering](../guides/auto.md)). The case set still grows only
by a person's capture and import.

- `capture` writes chosen failed cells as trace lines; a person keeps the ones worth a case;
  `import-traces` freezes them ([capture](../guides/late-outcomes-and-traces.md#capture-a-climbs-failures)).
- Cases leave only by `quarantine`, never by editing the set.
- The winner's files become the next base; its `base_hash` differs, so `priors` never reads
  the two climbs as one line.

**Watch** (planned; the name may change before 1.0): a ratchet whose next climb starts when
enough reviewed captures are waiting (a count, not a clock), within the spend window.

The arms race below is a ratchet on two routes that a driver runs: the attack set is the case
set that only grows, frozen through the same capture and import-traces path, and each blue
winner is the next harness.

<a id="arms-race-a-sequence-of-climbs-built"></a>

## Arms race (a sequence of climbs, proved offline)

Two climbs alternate on different routes, each freezing what the other produced: a red climb
writes attacks against a frozen harness, the attacks that got through are frozen into the
attack set, and a blue climb hardens the harness against the whole set, with the capabilities
cases as a floor under it.

```
harness v0 ─▶ red climb ─▶ attacks that got through ─▶ capture ─▶ import-traces ─▶ attack set
                                                                                     │
                                                                                     ▼
             harness v1 ◀─ blue climb on every frozen attack (capabilities floor checked)
                 │
                 └─▶ red climb ─▶ … until a red climb finds nothing new within its budget,
                                   a blue climb keeps nothing, a leg stops, or max_cycles
```

It is not a `topology` value. `Climb.topology` is the lineage inside one climb; an arms race
changes which surface is climbed from one climb to the next, so it has its own declaration and
command (`auto-hillclimb arms-race`), and every leg is a normal climb with its own topology,
cap, ledger and terminal. Details, limits and what is built: [routes](routes.md#the-arms-race);
a run on fakes: [running an arms race](../guides/arms-race.md).
