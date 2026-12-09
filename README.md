# auto-hillclimb

An auto hill-climb loop for agent harnesses. An agent harness is everything around a model
that makes it an agent: its instructions, its tool descriptions, its settings, its code.
`auto-hillclimb` turns "change something, run a benchmark, look at the number" into a declared,
recorded, resumable run under a hard spend cap: a proposer writes candidate changes, the loop
checks each one against a declared surface, scores it beside an unchanged control on a frozen
benchmark, and keeps it only if it clears the noise of two identical runs and a held-out set.
It does not promise a better harness. It makes the attempt honest.

Before 1.0, config keys and names may change; the docs describe what is built today.

## Why

- **A frozen evaluation.** The proposer gets a copy of the surface and nothing else. The loop
  computes every diff itself, refuses an arm that leaves the surface, and re-verifies the
  benchmark's and the scorer's hashes before every stage.
- **A noise floor.** The unchanged harness is scored twice first; how far the two runs
  disagree, case by case, is the bar a lead must clear, with a minimum effect and a margin for
  a weak verifier on top. A winner must then beat the base on a held-out set it never saw.
- **Spend caps.** One choke point reserves the expected cost of every cell and proposer call
  before it starts and settles the true cost after. The cap holds across resumes.
- **Every attempt is recorded.** Refused, crashed, gated and timed-out arms each get a ledger
  row. A run is a replay: rerun the command and it resumes; a recorded cell is never run twice.
- **Adapters for anyone's harness.** Targets, benchmarks and proposers are found by name
  through entry points. A harness of your own is a small package with four methods.

## Install

From a clone of this repository:

```bash
uv sync
```

Python 3.12 or later. The core package needs only `pydantic` and `pyyaml`; its tests need no
network, no key and no target harness. The LAB judge's client is an extra:
`uv sync --extra anthropic`.

## Sixty seconds, offline

```bash
uv run auto-hillclimb run examples/fake_climb.yaml
```

A fake target whose harness is one text file, a fake benchmark that looks for keywords, and a
scripted proposer: two rounds, six arms (three refused by the loop), a held-out check, no
network, play money. It prints the scoreboard:

```
terminal   reported: a winner cleared the noise reading
winner     r2-a1
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.5060 of $1.00   (agent $0.4600, judge $0.0460, proposer $0.0000)

arm          parent  round  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    6      0.1111  -        2/16      0.0660
r1-a3        base    1      check     refused   0      -       -        0/0       0.0000  outside the surface: scorer.py
r1-a1        base    1      full      scored*   6      0.5000  +0.3889  8/16      0.0660  Ask for citations
r2-a1        r1-a1   2      full      scored*   6      0.7778  +0.6667  12/16     0.0660  Ask for worked steps
...
```

Then:

```bash
uv run auto-hillclimb report runs/fake-climb     # the scoreboard again
uv run auto-hillclimb replay runs/fake-climb     # recompute every decision, no inference
```

The walk-through is [your first climb](docs/guides/first-climb.md).

## What is built

| Area | Built | Planned |
|---|---|---|
| Modes | workflow (code drives, nothing is promoted); the owner's review, refusal and last-round controls | interactive and auto modes |
| Topologies | the race: arms plus a control, a two-stage race, combined arms, comparison-only slots | line, archive, frontier, arms race |
| Routes | capabilities | red and blue (accepted as names only) |
| Selection | case-level noise, minimum effect, verifier-strength margins, pass^k, group no-regression, thresholds and goals, held-out confirmation | |
| Evaluation | frozen hashes, quarantine, a grouped held-out split with a leak check | |
| Around a climb | failure routing with queues, slices and levers; carry-over to other models; late outcomes; traces as cases; replay, route and priors | |
| Targets | `fake`, `hermes` | |
| Benchmarks | `fake`, `episodes`, `lab`, `terminal_bench` | |
| Proposers | `fake`, `claude_code`, `replay` | |

## Documentation

- [docs/index.md](docs/index.md): the map, with a reading order for users, adapter authors,
  contributors and coding agents.
- [Concepts](docs/index.md#concepts): the vocabulary, the state machine, the keep rule as
  formulas, the protocol and every path a climb takes.
- [Guides](docs/index.md#guides): a first climb, writing a target or benchmark adapter,
  building a case set from your records, running live safely.
- [Reference](docs/index.md#reference): every config key, CLI flag, run-directory field and
  closed vocabulary, checked against the code by `tests/docs`.
- [AGENTS.md](AGENTS.md): context for coding agents; [llms.txt](llms.txt): an index of the
  docs.

## Status

A first build, end to end on live inference on two harnesses and two real benchmarks. The live
runs measured the machinery: what a cell costs, how far identical runs differ, what holds a
proposer and a target in place. They are not evidence that any arm is better. What they found
is in [docs/notes/](docs/index.md#notes).

## Checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src tests && uv run pytest
```
