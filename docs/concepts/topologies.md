# Search topologies

A topology is the shape of the lineage of candidates: which arm a round starts from, how many
arms it runs, and what is kept. Only the **race** is built; the **ratchet** is a documented
sequence of races. `Climb.topology` accepts `race`
and nothing else; the other shapes below are design names, marked **planned**, with no code.

A topology is a `SearchStrategy` (`core/ports.py`): `plan(pool, round)` says the round's
parent, its number of arms and whether a control runs; `select(pool, attempts, noise)` says
the winner. The engine runs everything else the same way whatever the topology.

## Race (built)

Several arms from one parent, one change each, scored beside an unchanged control. The best
arm whose lead clears the noise and the minimum effect wins ([selection](selection.md)); the
winner is the next round's parent. Losers stay in the ledger.

```
round n:   incumbent ─┬─ r<n>-control   no change
                      ├─ r<n>-a1        one change
                      ├─ r<n>-a2        one change
                      └─ r<n>-a3        one change
                                  │
           winner = best eligible lead > noise + margin and ≥ min_effect + margin, else none
                                  │
round n+1: winner (or the same incumbent) ─┬─ r<n+1>-control ...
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
    S -- "a winner" --> N["next round from the winner"]
    S -- "none" --> M["next round from the same incumbent"]
```

| Declaration | Effect |
|---|---|
| `arms_per_round: n` | the proposer gets slots `a1 … an` |
| `control: false` | no control arm runs |
| `budget.max_rounds` | how many rounds; `run --last-round N` ends sooner |

## Two-stage race (built)

When the benchmark has `cheap` cases, every arm first runs trial 0 of each cheap case, and
only the arms that pass go on to the full stage. The cells run at the cheap stage are reused
at the full stage, so the cheap stage costs nothing extra for an arm that passes.

```
built arms ──▶ cheap stage (trial 0 of the cheap cases) ──▶ full stage (every case, every trial)
                 │ a hard gate failed           ──▶ gated
                 │ mean below cheap_gate        ──▶ gated
                 │ not above the incumbent's    ──▶ gated, unless a passing slot carries it
                 │   mean on the same cases
                 │   (cheap_gate_over_base)
```

A control is never gated. An arm stopped at the cheap stage gets a ledger row with status
`gated` and the reason.

| Declaration | Effect |
|---|---|
| `cheap_gate: x` | a candidate needs a mean cheap-stage score of at least `x` (default 0) |
| `cheap_gate_over_base: true` | a candidate must also score above the incumbent's mean on the same cheap cases, over all the incumbent's trials of them |

## Combined arms (built)

`cheap_carries` names, per slot, the slots whose arms go to the full stage with it when it
passes the cheap stage. It is for a combined arm and its parts: the combination is `a3`, its
parts are `a1` and `a2`, and when `a3` passes, the parts run at the full stage too so the
full stage can say which part does the work.

```yaml
arms_per_round: 3
cheap_gate_over_base: true
cheap_carries: {a3: [a1, a2]}
```

```
a3 (a1 + a2) passes cheap ──▶ a1 and a2 go to full though they did not beat the incumbent
```

Only an arm gated for not beating the incumbent is carried. An arm stopped by a hard gate, by
`cheap_gate`, or by a crash is never carried. The event `cheap_carried` records each carry.

## Comparison-only slots (built)

`comparison_slots: [a4]` names slots whose arms are run and reported beside the others and are
never selected. The standing's note says `comparison only: never selected`. Use it for a
reference point, such as a known-good change from elsewhere, that should be measured on the
same cases without being kept.

## Line (planned)

Keep the change when it scores higher, otherwise reset; one arm a round, no pool.

```
v0 ─▶ v1 (kept) ─▶ v2 (lost: reset to v1) ─▶ v3 (kept) ─▶ …
```

The race with `arms_per_round: 1` and `control: false` comes close, with two differences: the
keep rule still needs a lead beyond the noise, and losers stay in the ledger.

## Archive (planned)

Every working candidate is kept. A parent is sampled with a weight that rises with its score
and falls with how many children it already has, so a weaker variant can lead to a later win.

```
        base
       /  |  \
     a1   a2   a3
    / \        |
  a4   a5      a6      parent ~ weight(score, children)
```

## Frontier (planned)

Keep every candidate that is best on at least one case; sample parents from that front. For
benchmarks whose cases pull in different directions.

```
case:      c1   c2   c3
a1         0.9  0.2  0.5   ← on the front (best on c1)
a2         0.4  0.8  0.5   ← on the front (best on c2)
a3         0.3  0.3  0.4      dominated
```

## Ratchet (a sequence of climbs)

A sequence of climbs in which the case set only grows and each winner is the next base. No
engine code: each step is a command a person runs, and the case set is frozen inside each
climb.

```
climb n ──▶ failures (routed harness, plus live and carry-over misses)
   │              │ capture ──▶ person reviews ──▶ import-traces (frozen, hashed)
   ▼              ▼
winner ──▶ base of climb n+1, on case set n + captured
```

- `capture` writes chosen failed cells as trace lines; a person keeps the ones worth a case;
  `import-traces` freezes them ([capture](../guides/late-outcomes-and-traces.md#capture-a-climbs-failures)).
- Cases leave only by `quarantine`, never by editing the set.
- The winner's files become the next base; its `base_hash` differs, so `priors` never reads
  the two climbs as one line.

## Arms race (planned)

Two climbs alternate on different routes, each freezing what the other produced: a red climb
writes attacks against a frozen harness, the attacks that get through join the attack set, and
a blue climb hardens the harness against the whole set, with the capabilities route as a
floor under both.

```
harness v1 ─▶ red climb ─▶ attacks that got through ─▶ frozen into the attack set
                                                             │
                                                             ▼
             harness v2 ◀─ blue climb on the frozen set (capabilities floor checked)
                 │
                 └─▶ red climb ─▶ … until a red climb finds nothing within its budget
```

It needs the red and blue routes, which are declared names only today
([vocabulary](vocabulary.md#shapes-of-a-climb)).
