# The command line

Every command and flag of `auto-hillclimb`, from `src/auto_hillclimb/api/cli.py`.
`tests/docs/test_docs.py` checks this page against the parser in both directions. Run any
command with `--help` for argparse's own text.

| Exit code | Meaning |
|---|---|
| 0 | done: a climb reported or paused, a replay reproduced its record, a command succeeded |
| 1 | `run`: the climb ended `stopped` or `failed` |
| 2 | refused: an `AutoHillclimbError` (a refused or drifted declaration, a refused outcome), an invalid file (`ValidationError`), or a file system error. One line on standard error |
| 3 | `bench check`: a scorer was not sound; `bench score`: no score was made |
| 4 | `replay`: a recorded rule did not reproduce its record |

## auto-hillclimb run

```
auto-hillclimb run <climb.yaml> [--runs-dir DIR] [--max-cells N] [--review]
                   [--refuse ARM=REASON ...] [--last-round N]
```

Run or resume the climb the YAML file declares, in `<runs-dir>/<id>/`, then print its
scoreboard and the run directory. A climb with a terminal returns it and runs nothing. With
`carry_over` declared, the carry-over plan's estimate is printed first.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | `runs` | the folder run directories are made in |
| `--max-cells` | none | start at most N new cells, then pause with no terminal; the next run resumes |
| `--review` | off | pause, with no terminal, once a round's arms are built and before any is run, to read their diffs under `arms/` |
| `--refuse` | none | `ARM=REASON`: refuse an arm after reading its diff; repeatable; kept in the state for later runs |
| `--last-round` | none | end the climb after round N though more were declared (event `rounds_cut`) |

## auto-hillclimb halt

```
auto-hillclimb halt <runs_root> --reason TEXT
auto-hillclimb halt <runs_root> --clear
```

Write `<runs_root>/HALT`: every new climb `run` would declare under that folder is refused,
before anything is built or written, until a person clears it. A climb already declared there
still resumes ([the runs folder](run-directory.md#the-runs-folder)).

| Flag | Default | Meaning |
|---|---|---|
| `--reason` | one of the two is required | why; kept in the flag and named in each refusal |
| `--clear` | one of the two is required | remove the flag |

## auto-hillclimb window

```
auto-hillclimb window <runs_root> --usd X --days D
```

Write `<runs_root>/spend-window.json`: a new climb is refused when its cap, added to what the
climbs declared there in the last `D` days are held to (a finished climb its spend, a running
one its cap), would pass `X` USD.

| Flag | Default | Meaning |
|---|---|---|
| `--usd` | required | the most the window's climbs may be held to together |
| `--days` | required | the window, in days back from now |

## auto-hillclimb report

```
auto-hillclimb report <run_dir>
auto-hillclimb report --compare <run_dir> <run_dir> ...
```

Print a run directory's scoreboard, generated from the directory alone: the terminal, the
winner, the noise reading, spend by role, one line per attempt, each round's standings, the
groups, the held-out set, carry-over verdicts, late outcomes and one line per run with its
facts.

| Flag | Default | Meaning |
|---|---|---|
| `--compare` | none | print these run directories side by side instead, one line per arm. Nothing is ranked: runs on different harnesses share a task and a judge, not a noise reading |

## auto-hillclimb replay

```
auto-hillclimb replay <run_dir> ... [--verifier CLASS] [--declare FILE]
```

Recompute each recorded climb's decisions under the rule it was run with and under the
current rule, with no inference ([replaying a climb](../guides/replay.md)).

| Flag | Default | Meaning |
|---|---|---|
| `--verifier` | none | `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind` or `judge_uncalibrated`: how the rewards were verified, for climbs that declared none |
| `--declare` | none | a YAML mapping of climb fields (`thresholds`, `goal`) the current rule reads as declared |

## auto-hillclimb route

```
auto-hillclimb route <run_dir>
```

How a recorded climb's failed cases route (harness, context, case_defect, train) before each
proposer call and at the end, with the deterministic signals and no inference
([failure routing](../guides/failure-routing.md)). No flags.

## auto-hillclimb priors

```
auto-hillclimb priors <runs_root> [--out FILE]
```

What the climbs under a folder tried, kept and lost, as Markdown, with no inference.

| Flag | Default | Meaning |
|---|---|---|
| `--out` | standard output | write the text to this file |

## auto-hillclimb outcome

```
auto-hillclimb outcome <run_dir> --arm A [--case C --trial T] --reward R --source S [--at ISO] [--note TEXT] [--reverted] [--clears]
```

Attach what became of a recorded cell, or of an arm as a whole (no `--case` and `--trial`),
after the climb, in `outcomes.jsonl`. Refused on a climb with no terminal and on a cell or arm
the climb never ran ([late outcomes](../guides/late-outcomes-and-traces.md)). No recorded
verdict reads it.

| Flag | Default | Meaning |
|---|---|---|
| `--arm` | required | the arm id |
| `--case` | none: the arm | the cell's case id |
| `--trial` | none: the arm | the cell's trial |
| `--reward` | required | the late reward, 0 to 1 |
| `--source` | required | who or what reported it |
| `--at` | now, in UTC | when it was known, ISO 8601 |
| `--note` | empty | free text |
| `--reverted` | off | arm only: its change was taken back out after promotion |
| `--clears` | off | arm only: a person clears the lineage's earlier blocks |

## auto-hillclimb promotion

```
auto-hillclimb promotion <run_dir> [<earlier_run_dir> ...]
```

Whether the climb's winner may be promoted, from the arm-level late outcomes of its lineage:
the winner and its ancestors in this climb, and the winners of the earlier climbs named. It is
blocked by a reverted arm, or by a late reward below the winner's held-out score (else its
full-stage score) by more than the noise reading, until a later outcome that clears it.
Exits 0 when clear or when there is no winner, 5 when blocked. No flags; nothing is written
([late outcomes](../guides/late-outcomes-and-traces.md#arm-outcomes-and-promotion)).

## auto-hillclimb import-traces

```
auto-hillclimb import-traces <traces.jsonl> <out_dir>
```

Turn a deployed agent's traces with outcomes into a frozen case set: `cases.jsonl` and
`manifest.json` with the set's hash. A folder once written is not overwritten with different
cases ([importing traces](../guides/late-outcomes-and-traces.md#import-a-deployed-agents-traces)).
No flags.

## auto-hillclimb capture

```
auto-hillclimb capture <run_dir> <out.jsonl> [--cell ARM:CASE:TRIAL ...]
```

Write chosen cells of a recorded climb as trace lines in the importer's shape, for a person to
review and `import-traces` to freeze into the next climb's case set. Each line has the case's
prompt and context, the cell's output as `completion`, its reward as `outcome`,
`provenance: recorded`, the case's `target` when it has one, and `source_run`,
`source_case`, `source_arm`, `source_trial` and `failed_criteria` in its metadata. The climb's
benchmark is built to read its cases; no model is called and the run directory is not written.
`<out.jsonl>` must not exist ([capture](../guides/late-outcomes-and-traces.md#capture-a-climbs-failures)).

| Flag | Default | Meaning |
|---|---|---|
| `--cell` | every scored cell with a reward below one | a cell to capture; repeat it. A cell the climb never ran, or one with no reward, is refused |

## auto-hillclimb bench fetch

```
auto-hillclimb bench fetch lab --tasks AREA/TASK ... [--tag TAG] [--also PATH ...] [--cache-dir DIR]
auto-hillclimb bench fetch terminal-bench [--commit SHA] [--cache-dir DIR]
```

Fetch only the tasks asked for, at a pinned tag or commit, outside the repository (under
`~/.cache/auto-hillclimb/` unless `--cache-dir` names a folder).

| Flag | Default | Meaning |
|---|---|---|
| `--tasks` | none; required for `lab` | the LAB tasks to fetch |
| `--tag` | `v1.4.0` | the LAB tag |
| `--also` | none | other repository paths to fetch with the LAB tasks |
| `--commit` | the pinned commit | the Terminal-Bench commit |
| `--cache-dir` | the cache | where to put the checkout |

## auto-hillclimb bench check

```
auto-hillclimb bench check terminal-bench --tasks TASK ... [--commit SHA] [--cache-dir DIR] [--out DIR]
```

Prove each task's scorer with no agent and no model call: the task's own solution, in a fresh
container, must be marked a pass, and an untouched container a fail. Needs Docker.

| Flag | Default | Meaning |
|---|---|---|
| `--tasks` | required | the tasks to check |
| `--commit` | the pinned commit | the Terminal-Bench commit |
| `--cache-dir` | the cache | the checkout to read |
| `--out` | `runs/bench-check` | where the check's records go |

## auto-hillclimb bench score

```
auto-hillclimb bench score lab --task AREA/TASK --run-dir DIR [--cap-usd 1.50] [--out DIR]
                           [--tag TAG] [--cache-dir DIR] [--judge-model MODEL] [--effort LEVEL]
                           [--compare results.jsonl]
```

Judge one stored run's deliverable (in `<run-dir>/output/`) with the real judge, under a cap.
An estimate is printed first and no call is made when it is over the cap. Needs the
`anthropic` extra and `ANTHROPIC_API_KEY`.

| Flag | Default | Meaning |
|---|---|---|
| `--task` | required | the LAB task |
| `--run-dir` | required | a folder holding `output/` |
| `--cap-usd` | `1.50` | the most the judging may cost |
| `--out` | `runs/bench-score/<task>` | where the verdicts go |
| `--tag` | `v1.4.0` | the LAB tag |
| `--cache-dir` | the cache | the checkout to read |
| `--judge-model` | `claude-sonnet-5-5` | the judge |
| `--effort` | `low` | the judge's effort setting |
| `--compare` | none | a stored `results.jsonl` to compare verdicts with |
