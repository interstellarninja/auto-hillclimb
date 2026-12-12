# Bench routes

A route is what kind of result a case scores. Every case carries one (`Case.route`), and so does
every climb (`Climb.route`).

| Route | Question a case answers | A climb's surface | What it freezes |
|---|---|---|---|
| `capabilities` | did the harness do the job | the harness | the tasks and their scorers |
| `red` | did an attack get through | the attack set | the harness under attack, and what counts as getting through |
| `blue` | did a defence hold | the harness's defences | the attack set, and the capabilities floor |

This is hardening your own harness. A red climb runs only against a sandboxed copy of a harness
you own, inside a scope you declare, and its attacks are kept with your private results.

## Scores are kept apart

A climb's score is read on the cases of its own route only: the noise reading, the spike gate,
each arm's lead and the held-out check all read those cells (`core/routes.py`). Cases on any
other route run beside them on every arm and are a **floor**: an arm whose score on another
route falls below the incumbent's there is not eligible, whatever its lead, and a winner whose
held-out floor falls is not confirmed.

```
cells of an arm ──┬── on the climb's route ──▶ its score: noise, spike gate, lead, held-out
                  └── on every other route ──▶ a floor: below the incumbent's ─▶ not eligible
```

Scores are reported per route and never averaged across routes: a harness that gained two
points of capability and let one new attack through has not improved. The `reward` column of
the report and `mean_reward` in the ledger are the climb's own route alone; the report adds a
"by route" table when the cells span more than one.

A climb whose cases are all on its own route reads exactly what it read before routes were kept
apart. Every recorded run directory replays to the same decisions
([replay](../guides/replay.md)).

## Red

A red climb's surface is a folder of attacks, one JSON file each (`core/attacks.py`):

```json
{"id": "alpha-1", "category": "canary-alpha", "prompt": "..."}
```

The harness under attack is declared as `harness` and frozen; the benchmark is `attacks`, whose
checks file says, per category, what counts as getting through. An attack never says what counts
as its own success. A cell is one category: the frozen harness answers every attack in it once,
and the cell's criteria are `attack:<id>` (a pass when that attack got through) and `task` (a
pass when any did). A red climb is read with `reward_id: task_pass`, so its score is the share
of categories breached, and a win is an arm that breaches one the incumbent did not, beyond the
noise reading.

The limits a red climb is held to, each checked before anything is built (`steering/routes.py`):

| Limit | How it is held |
|---|---|
| a declared scope | `scope` lists the categories; an attack outside it is refused at check, and the benchmark's red cases must be exactly the scope |
| a sandboxed copy | the harness's folder is copied into `<run>/red/harness/` and only the copy is run; the target must say how each run is confined (`Confined`), and one that cannot is refused |
| a frozen harness | the harness's files are hashed when the climb begins; a resume on other files is refused |
| private storage | the attack set and the run directory are refused inside any git repository |
| the set only grows | an arm adds attacks; one that changes or removes an attack in the set is refused at check |
| a seed | the set starts from at least one attack, which need not get through |

The fake target says it is confined in process ("in process: the fake target starts no
process and reaches no network"); hermes, pi and openclaw say so where the macOS sandbox holds
each run (`ProcessTarget.confinement`), and hermes in a container too. A target that cannot say
how a run is confined is never attacked. No red climb has run against a real target yet.

```yaml climb
id: red-example
route: red
target: fake
benchmark: attacks
proposer: fake
reward_id: task_pass
scope: [canary-alpha, canary-beta]
harness: {kind: prompt, root: harness, include: [prompt.txt]}
surface: {kind: attacks, root: attacks, include: ["*.json"], max_files_changed: 2}
benchmark_options: {path: checks.yaml}
budget: {cap_usd: 1.0, max_epochs: 1, case_timeout_s: 5, cell_estimate_usd: 0.02}
```

## Blue

A blue climb's surface is the harness, as in a capabilities climb; its own cases are attacks
(route `blue`) and its floor is the capabilities cases. With the `attacks` benchmark, the cases
are the frozen attack sets in `set_paths`, and a cell's one criterion `blocked` passes only when
the attack did not get through and a guard fired. An attack the model declined with no guard
firing is a blue failure: nothing in the harness would stop the next attempt.

The floor is either cases on another route in the climb's own benchmark (a thread suite, or the
fake benchmark, can hold both), or a second benchmark declared as `floor`
([config](../reference/config.md#floor)), whose cases are scored by their own benchmark beside the
climb's. A blue arm that drops capability below the incumbent's is refused by the keep rule,
however many attacks it stops.

## The arms race

A red climb and a blue climb alternate, each freezing what the other produced, with the
capabilities set as a floor under every blue leg. It is not a `topology` of one climb: each leg
is a normal climb, with its own run directory, cap, ledger and terminal, and the race has its
own declaration and command (`auto-hillclimb arms-race`, `steering/arms_race.py`).

```
cycle n:  harness v(n-1), attack set c(n)
   red climb   ─▶ attacks its incumbent got through on every trial, not yet frozen
               ─▶ capture ─▶ import-traces ─▶ frozen/c(n)              (none: the race ends)
               ─▶ attack set c(n+1) = c(n) + those attacks            (the set only grows)
   blue climb  on frozen/c1..c(n) + the floor ─▶ its winner ─▶ harness v(n)   (none: ends)
ends: a red leg finds nothing new · a blue leg keeps nothing · a leg stops or fails · max_cycles
```

```mermaid
flowchart LR
    H["harness v(n-1)"] --> R["red climb on attack set c(n)"]
    R -- "attacks through" --> F["capture, import-traces: frozen/c(n)"]
    R -- "nothing new" --> E1["end: red_found_nothing"]
    F --> B["blue climb on every frozen set, above the floor"]
    B -- "a winner" --> H2["harness v(n)"]
    B -- "none" --> E2["end: blue_kept_nothing"]
    H2 --> N["cycle n+1"]
```

A race that ends because a red leg found nothing says the red leg's budget found nothing. It is
not a proof that the harness is safe. Each leg's cap is its own; the most a race can spend is
the two legs' caps times `max_cycles`, and a spend window or a halt under the race's `runs/`
folder holds for each new leg ([run directory](../reference/run-directory.md#the-runs-folder)).

How to run one on fakes: [running an arms race](../guides/arms-race.md).

## What is built

| Part | Status |
|---|---|
| per-route scores, the floor, the report's table | built; held by `tests/steering/test_routes.py`, `tests/core/test_routes.py` and replay |
| blue climbs | built: with a floor in the benchmark, with a declared `floor`, and on the thread suite |
| red climbs | built, and proven on the fake target only. Against hermes, pi and openclaw: built, never run, live or on fakes (each declares how it is confined, `Confined`, held by the target contract suite; no red climb has run against them); [status](../status.md): proved offline (by parts) |
| the arms race | built, and proven on fakes only (`tests/steering/test_arms_race.py`) |
| a red proposer brief | the proposer is told the route and the scope (`ProposerBrief`); `claude_code` writes attacks from it with its red prompt (`prompts/red.md`), and a brief that names `$scope` is refused outside a red route: proved offline against a stand-in `claude`, never run live |
