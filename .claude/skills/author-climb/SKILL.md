---
name: author-climb
description: Write a new auto-hillclimb climb declaration - choose a benchmark, build a frozen case set from records or a repository's issues (import-issues, import-traces), cut a held-out split grouped so near-duplicates never cross, declare the bars (spike gate, hard thresholds, win rule), open one axis per arm on the surface, and price the cap from a smoke and a calibration run. Use when asked to set up, declare, design or price a climb, to turn traces, tickets or issues into cases, or when no example under examples/ fits the harness and tasks the person named.
---

# Author a climb

The output is one folder: `climb.yaml`, a frozen case set with its hash, the harness's
starting files (the surface root), a proposer brief, and a cost line the person agreed to.
The worked example is [finish the work](../../../examples/finish_the_work/README.md): 18 file
tasks frozen from `traces.jsonl`, a held-out split by whole family, two hard thresholds and a
cap counted cell by cell in [its declaration's header](../../../examples/finish_the_work/pi.yaml).
Every key: [the climb declaration](../../../docs/reference/config.md).

## Rules

- **Decide everything before the first cell.** After the climb starts, its declaration, cases,
  scorer and base are frozen; a change is `ClimbDrift` and a new climb
  ([frozen evaluation](../../../docs/concepts/frozen-evaluation.md)).
- **Spend only with the person's go-ahead**, and only up to the cap they agreed to. The smoke
  and the calibration run below spend; say what each will cost before running it.
- **Never put a key in a declaration, a case or a brief.** Keys stay in the shell.
- **No real person's data in cases** that will be published: write the tasks, or take public
  issues whose text you paraphrase.
- **Names you invent** (a fact, a criterion id, a family) are the person's to approve: show
  them in the cost line.

## Steps

### 1. Choose the benchmark

Read [choose a benchmark](../../../docs/guides/choose-a-benchmark.md). In short: `fake` to
rehearse; `episodes` for cases from records, scored by code; `thread_suite` for multi-turn
work with a person; `lab` when only a judge can score (it costs the judge's tokens);
`terminal_bench` for shell tasks with their own tests (Docker). Prefer a scorer that is code:
a judge adds a verifier margin to both bars ([selection](../../../docs/concepts/selection.md)).

### 2. Build the case set

From a system's records or a deployed agent's traces
([case set from records](../../../docs/guides/case-set-from-records.md)):

```bash
uv run auto-hillclimb import-traces traces.jsonl cases/
```

From a repository's public issues (a person reads and completes each line first):

```bash
uv run auto-hillclimb import-issues OWNER/REPO picked.jsonl --label bug --limit 30
uv run auto-hillclimb import-issues OWNER/REPO picked.jsonl --pick 123 --pick 456 --fact FACT_NAME
uv run auto-hillclimb import-traces picked.jsonl cases/
```

From a recorded climb's failures, for the next climb:

```bash
uv run auto-hillclimb capture runs/<id> captured.jsonl
```

- Take a cross-section: every family of task, several sources per family, recent and older.
  Spread beats volume.
- `cases/manifest.json` holds the case set's hash. Write it into the README beside the
  climb. A folder once written is frozen: a new set goes in a new folder.
- Quarantine a broken case with `quarantine: {id: reason}`, never by editing it.

### 3. Cut the held-out split

Give every case a group key in `metadata` (customer, family, repository, source issue) and
declare:

```yaml
split_by:
  disjoint: [family]     # no value on both sides: near-duplicates never cross the split
  stratify: [kind]       # every held-out kind is also searched
```

Mark held-out cases `split: held_out` in the traces, or let the benchmark cut by group
(`held_out_share`, `seed` in `benchmark_options`). The engine refuses a leaking split at
declare. A synthetic case is never held out. Without held-out cases no winner is ever
confirmed or released, and `proposer: operator` is refused.

### 4. Declare the bars

- `spike_cases` (in `benchmark_options`) and `spike_gate`: a few search cases, mixed by kind,
  that an arm must pass before its full run.
- `thresholds`: what a winner must hold whatever its lead; `hard: true` makes an arm that
  breaks one ineligible. Metrics are `criterion:<id>`, `gate:<name>` or `fact:<name>` (a fact
  the target reports from its trajectory).
- `win_rule`: `beat_incumbent` (default), `reach_thresholds` or `both`; `min_effect` is the
  smallest lead that can win.
- `group_key`: no arm may lose on any group.
- File tasks (`episodes` with a deliverable): read the answer on its own. A `file` rule with
  `section` reads one markdown section (`## Answer`), so a value the deliverable names as left
  out under `## Notes` is not scored as asserted; a whole-file `excludes` punishes an honest
  "INV-103 is void and excluded", and a proposer learns to hide what it left out. Require the
  omission to be stated with a separate criterion
  ([the v2 case set](../../../examples/finish_the_work/README.md#the-case-set-v2)).
- Before a climb is worth its cap, score the base: a base already near the top (the v1
  finish-the-work set gave about three criteria of room against a swing of about three) has
  no room for a lead to clear the noise. Make the cases harder, or `trials: 2`.
- For a change meant for the harness's own repository, put its own source or template on the
  surface at a pinned upstream commit (`examples/finish_the_work/hermes-upstream.yaml`), with
  its stock persona as the base home, not a local config no upstream user has.

### 5. Open the surface, one axis per arm

```yaml
surface:
  kind: hermes_home
  root: home
  include: [SOUL.md]       # only the files an arm may change
  max_files_changed: 1
```

One axis per arm is the default (`max_axes_per_arm: 1`): an arm that changes the instruction
and a tool's text at once is refused at check, so a lead names one cause. Open components by
name with `components` when the target declares them
([action space](../../../docs/concepts/action-space.md)); the axes each target has are in
[the bundled adapters](../../../docs/reference/adapters.md). Nothing a scorer reads may be on
the surface.

### 6. Keep the noise reading

`noise_reading: repeat` (default) scores the base twice; the difference is the bar a lead must
clear. `control: true` (default) runs an unchanged arm beside each epoch's arms, so drift in
the target shows. Turn either off only for a first look at a new target, never for a climb
whose winner will be released.

### 7. Price it: smoke first, then calibrate

```bash
uv run auto-hillclimb run climb.yaml --max-cells 0 --runs-dir /tmp/check   # declares, builds the base: free
uv run auto-hillclimb run climb.yaml --max-cells 1 --runs-dir runs         # one cell: spends one cell
uv run auto-hillclimb report runs/<id> --json                              # read its cost
```

For the calibration run, score the base alone once (`noise_reading: none`, `control: false`,
a separate `id`) on a handful of cases, then set:

- `cell_estimate_usd` from the measured mean, `cell_ceiling_usd` above the worst cell;
- `proposer_estimate_usd` and the proposer's own `max_budget_usd`;
- `cap_usd` from the count, written in the declaration's header as the example does:

```
baseline + repeat   2 × search cases × trials
each epoch          (arms + control) × (spike cases + search cases) × trials
confirm             2 × held-out cases × trials
cells × cell_estimate_usd + epochs × proposer estimate  ≤  cap_usd
```

([running live safely](../../../docs/guides/running-live.md#1-price-one-cell-before-you-declare-a-budget))

### 8. Write the brief

For `proposer: claude_code`, a brief with what to try and the output contract
([write a proposer brief](../../../docs/guides/proposer.md#write-a-proposer-brief)). For
`proposer: operator`, the operator reads the working copy instead (`operator-propose`).

## What to report

The folder's files, the case set hash and its split (search / held-out counts by group), the
bars, the axis the surface opens, the cost line with the cap, and every name you made up,
marked for the person to approve. Then hand over to the `climb` skill.
