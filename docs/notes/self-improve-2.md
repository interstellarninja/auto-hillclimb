# Self-improvement session 2: routing failures, verifier strength, carry-over, late outcomes

9 December 2026. Four design directions chosen by the owner on 8 December, each built as small
as the evidence supports. Spend: none. No model was called; everything is proved on the fake
target, benchmark, proposer and classifier, and by replaying the saved ledgers of every
recorded climb (the rules climb on the private reference harness among them).

## What was built

| # | Item | Commit | Status |
|---|---|---|---|
| 3 | Verifier strength and a margin per class in the keep rule | 3f7a36b | built |
| 1 | Failure routing, queues, rollout export, classifier hook, `route` | b7157f2 | built |
| 2 | Carry-over stage on other models, with a plan-time estimate | 0a5e89e | built (fake target only) |
| 4a | Late outcomes beside the original reward | cfc8345 | built |
| 4b | Traces with outcomes as a frozen case set | 867c7cc | built (importer only) |

### Failure routing (`failure_routing`, `core/routing.py`)

Before each proposer call, each failed case goes to the cheapest fix:

    failed case ─▶ its failed criteria all declared as one route other than harness ─▶ that route
                ─▶ the same failure on every cell of >= 2 arms (>= 4 cells) ─▶ case_defect
                ─▶ failures on every cell of >= 3 arms (>= 4 cells), different criteria,
                   no arm above the base ─▶ train
                ─▶ a declared classifier names a route ─▶ that route
                ─▶ else harness

Only `harness` cases reach the proposer's working copy. The others are written to
`queues/<route>.jsonl`; a `train` case's cells are exported to `queues/train-rollouts.jsonl` as
`{prompt, completion, reward, info}` lines, with prompt and completion as chat messages. Every
cell's answer is now kept under `outputs/`, so a completion is there to export. The climb
routes once more over every cell, the held-out set included, when it ends. A cell failed when
it was scored and its reward is below `fail_below` (default 1). Unscored cells are not
failures. The base's repeat and a round's control add cells and no arm. The classifier hook is
an entry-point group (`auto_hillclimb.failure_classifiers`); only a fake that routes the cases
its options name is registered. `route <run_dir>` routes a recorded climb with the
deterministic signals, at no spend.

### Verifier strength (`verifier`, `verifier_margins`)

A climb declares how its reward is verified: `test`, `code_check`, `judge_calibrated_blind`,
`judge_calibrated_unblind` or `judge_uncalibrated`. The keep rule adds the class's margin to
both the noise reading and the minimum effect (defaults 0, 0, 0.02, 0.05, 0.10). Undeclared,
no margin is added, so every recorded climb keeps its fingerprint and its verdict.
`replay --verifier CLASS` reads an old climb as if it had declared one.

### Carry-over (`carry_over`, `core/carry.py`)

Once a winner is kept, after the held-out check, base and winner are run again on each
declared model (`base@<label>`, `<winner>@<label>`, stage `carry_over`), out of the same cap.
Each model gets `carries`, `model_specific` or `not_measured`. A model carries when the lead
there clears the bar the winner cleared at home. The home noise reading stands in for the
other model's, which is the cheaper and the weaker reading. The cap running out ends the
stage, not the climb. Cost, printed by `run` before the climb starts:

    estimate(model) = 2 arms x cases(split) x trials x cell_estimate(model)
    total           = sum over the declared models

`cell_estimate(model)` is the model's declared `cell_estimate_usd`, else the climb's
`budget.cell_estimate_usd`. Example: 9 cases, 3 trials, $0.03 a cell is $1.62 per model.

### Late outcomes and traces as cases

`outcome <run_dir> --arm --case --trial --reward --source [--at] [--note]` appends to
`outcomes.jsonl` and to the events. It is refused on a climb with no terminal or on a cell
the climb never ran. The report shows each outcome beside the reward the cell was given;
`cases.jsonl` and `ledger.jsonl` are never rewritten. `import-traces <traces.jsonl>
<out_dir>` writes `cases.jsonl` and a manifest with the case set's hash; the same traces give
the same hash, and a written folder is not overwritten with other cases.

## Replay results

Expected routing of the rules climb, written before running: before rounds 1 and 2, c01 and
c07 harness (each failed on one arm and passed on another); at the end, c03 (held-out)
`case_defect` on 6 of 6 cells over base and r1-a2, c01 and c07 harness; the cell with no judge
verdict not routed; no `context`, no `train`.

| When | Case | Route | Signal | Cells failed |
|---|---|---|---|---|
| before round 1 | c01 | harness | passed elsewhere | 1/6 |
| before round 1 | c07 | harness | passed elsewhere | 1/6 |
| before round 2 | c01, c07 | harness | passed elsewhere | 1/12 each |
| at the end | c01 | harness | passed elsewhere | 1/17 |
| at the end | c07 | harness | passed elsewhere | 3/18 |
| at the end | c03 | case_defect | same failure on every arm | 6/6 |

As expected. The proposer of that climb would have been shown the same cases: c03 is held out
and was never shown. The routing would have queued c03 for quarantine with no person reading
the run.

Routing every other recorded climb at its end: most failures are `harness` with too few runs
to call anything else. Two cases call for care:

- A Terminal-Bench smoke failed one task identically on two arms, one cell each. Before the
  `min_cells` floor it routed to `case_defect`. One failed run per arm is not a pattern, so
  `min_cells` (default 4) was added; it now routes to harness.
- The two single-task LAB climbs route their task to `train`. Their reward is a share of
  rubric criteria, so every cell is below 1. With `fail_below: 0.5` nothing fails. A climb on
  a rubric reward has to declare `fail_below`.

Verifier strength, expected before running: no verdict changes. The rules climb has no winner
under today's rule already (floor 0.2222). Every climb with a noise reading either had no
winner or, for the fake climb, is `code_check` with no margin.

| Climb | Class read as | Today's rule | With the margin | Changed |
|---|---|---|---|---|
| rules climb | judge_calibrated_unblind (0.05) | no winner | no winner | no |
| ACTIVE baseline climb | judge_calibrated_unblind | no winner | no winner | no |
| first LAB race and its smoke | judge_uncalibrated / code_check | no winner | no winner | no |
| `fake-climb` | code_check | r2-a1 | r2-a1 | no |
| 18 other run directories (calibrations, smokes, probes, LAB pairings) | by benchmark | unchanged | unchanged | no |

All 23 directories still replay under the recorded rule to the terminal on record. The margin
alone would also have refused the rules climb's r1-a2 under the recorded floor of 0: its lead
of 0.1111 is below 0.10 + 0.05.

## Deferred, and why

- **A model-backed classifier.** The hook is there; a classifier that calls a model has to
  reserve and settle through the runner's spend gate first. Not built at zero spend.
- **A benchmark that reads an imported trace set.** The importer writes the cases; scoring a
  new run against a trace's outcome needs a check per case. That depends on the deployment
  the traces come from. No such set exists yet to build it against.
- **A noise reading on the carry-over model.** Scoring the base twice there would add one
  more arm's cost per model. The home reading stands in until a live carry-over shows it
  misleads.
- **Acting on the queues.** Queued `case_defect` cases are suggestions; quarantine stays a
  person's declaration.
