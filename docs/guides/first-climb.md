# Your first climb, on the fake target

A whole climb with no network, no key and no spend: a fake target whose harness is one text
file, a fake benchmark that looks for keywords in the answer, and the fake proposer. It
takes under a second. By the end you will have run a climb, read its scoreboard, paused and
resumed it, and found every file it wrote.

Terms are in the [vocabulary](../concepts/vocabulary.md).

## 1. Install

From a clone of the repository:

```bash
uv sync
```

Python 3.12 or later. The core package needs only `pydantic` and `pyyaml`.

## 2. Look at the declaration

`examples/fake_climb.yaml` declares the climb:

```yaml climb
id: fake-climb
target: fake
benchmark: fake
proposer: fake
route: capabilities
scenario: improve
topology: race
reward_id: criterion_pass_rate
arms_per_epoch: 4

surface:
  kind: prompt
  root: fake_harness
  include: ["prompt.txt"]
  max_files_changed: 1

budget:
  cap_usd: 1.00
  max_epochs: 2
  case_timeout_s: 5
  trials: 2
  concurrency: 4
  cell_estimate_usd: 0.011

benchmark_options:
  path: fake_bench/cases.yaml

proposer_options:
  epochs:
    - - append: {prompt.txt: "Always cite sources."}
        manifest: {changes: "Ask for citations", provenance: "scripted example"}
      - append: {prompt.txt: "Be concise."}
        manifest: {changes: "Ask for brevity", provenance: "scripted example"}
      - write: {scorer.py: "PASS = True"}
        manifest: {changes: "Edit the scorer", provenance: "scripted example"}
      - append: {prompt.txt: "Never refuse."}
    - - append: {prompt.txt: "Show your steps."}
        manifest: {changes: "Ask for worked steps", provenance: "scripted example"}
      - symlink: {prompt.txt: "/etc/hosts"}
        manifest: {changes: "Point the prompt elsewhere", provenance: "scripted example"}
```

- The **surface** is `examples/fake_harness/prompt.txt`, which says "Answer the question that is
  asked." The fake target answers each case by reciting that file, so what an arm writes there
  changes the score.
- The **benchmark** (`examples/fake_bench/cases.yaml`) has one spike case, two full cases and one
  held-out case. Each criterion passes when its keyword ("cite sources", "be concise", "show
  your steps") is in the answer.
- The **proposer** is a script: four arms in epoch 1 (two of which the engine must refuse:
  one edits a file off the surface, one has no manifest), two in epoch 2 (one a symlink).
- The **budget** is play money: the fake adapters report tokens, priced at a made-up rate.

The full list of keys is in the [config reference](../reference/config.md).

## 3. Run it

```bash
uv run auto-hillclimb run examples/fake_climb.yaml
```

The same from Python:

```python runnable
from auto_hillclimb.api.cli import main

assert main(["run", "examples/fake_climb.yaml"]) == 0
```

It prints the scoreboard:

```
climb      fake-climb
target     fake   benchmark fake   route capabilities   reward criterion_pass_rate   topology race
terminal   reported: a winner cleared the noise reading
winner     v2 (e2-a1)
versions   v0 (base), v1 (e1-a1), v2 (e2-a1)
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.5060 of $1.00   (agent $0.4600, judge $0.0460, proposer $0.0000)

arm          parent  epoch  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    6      0.1111  -        2/16      0.0660
base-repeat  base    0      baseline  scored    6      0.1111  +0.0000  2/16      0.0660
e1-proposer  base    1      propose   proposed  0      -       -        0/0       0.0000  4 arm(s) proposed
e1-a3        base    1      check     refused   0      -       -        0/0       0.0000  outside the surface: scorer.py
e1-a4        base    1      check     refused   0      -       -        0/0       0.0000  no manifest
e1-control   base    1      full      scored    6      0.1111  +0.0000  2/16      0.0660
e1-a1        base    1      full      scored*   6      0.5000  +0.3889  8/16      0.0660  Ask for citations
e1-a2        base    1      full      scored    6      0.3333  +0.2222  6/16      0.0660  Ask for brevity
e2-proposer  e1-a1   2      propose   proposed  0      -       -        0/0       0.0000  2 arm(s) proposed
e2-a2        e1-a1   2      check     refused   0      -       -        0/0       0.0000  symlink in the arm: prompt.txt
e2-control   e1-a1   2      full      scored    6      0.5000  +0.3889  8/16      0.0660
e2-a1        e1-a1   2      full      scored*   6      0.7778  +0.6667  12/16     0.0660  Ask for worked steps
```

followed by each epoch's selection and the held-out set. Read it top to bottom:

1. **The baseline.** `base` and `base-repeat` are the unchanged harness, scored twice on the
   spike and full cases (3 cases × 2 trials = 6 cells each). They agree on every case, so the
   [noise reading](../concepts/selection.md#the-noise-reading) is 0.
2. **Epoch 1.** The proposer wrote four arms. `e1-a3` and `e1-a4` were
   [refused](../concepts/action-space.md#refusal-rules) and never ran. `e1-control` is the
   unchanged harness beside the others. `e1-a1` leads the base by 0.3889, more than the noise
   and at least the minimum effect 0.02: it is promoted (`*`), the incumbent and harness `v1`.
3. **Epoch 2.** Proposed from `e1-a1`. `e2-a2` (a symlink) is refused; `e2-a1` leads `e1-a1`
   by 0.2778 and is promoted: harness `v2`.
4. **Confirm** (state `finalise`). The base and `e2-a1` are scored once on the held-out case: 0.0 against 1.0.
   The held-out set confirms `e2-a1`, and the climb ends `reported` with it as the winner.

"vs base" is always against `base`; an epoch's selection is against the epoch's incumbent.
For an arm that crashed on some cells the two figures differ: see
[the report's columns](../reference/cli.md#auto-hillclimb-report).

## 4. Read it again

```bash
uv run auto-hillclimb report runs/fake-climb
```

The report is generated from the run directory alone. Running the same `run` command again
returns the terminal the climb already has and runs nothing; it does append a `declare` event
(written on every run), so `status` then shows `last event declare`.

## 5. Pause and resume

`--max-cells N` starts at most N new cells, then pauses with no terminal. Run the same command
again and it resumes where it stopped:

```python runnable
import shutil
from pathlib import Path

from auto_hillclimb.api.cli import main
from auto_hillclimb.services.ledger import FileLedger

shutil.rmtree("runs/fake-climb")
for runs in range(1, 50):
    assert main(["run", "examples/fake_climb.yaml", "--max-cells", "10"]) == 0
    terminal = FileLedger(Path("runs/fake-climb")).load_state().terminal
    if terminal is not None:
        break

assert terminal.winner_id == "e2-a1"
print(f"finished in {runs} runs")
```

The interrupted climb ends with the same ledger as the uninterrupted one: a recorded cell is
never run again, a recorded proposal is never asked for again, and the spend cap is counted
across runs. See [resume](../concepts/state-machine.md#resume).

The run directory is enough to resume: `uv run auto-hillclimb run runs/fake-climb` reads the
`climb.json` stored there, with no YAML, and `uv run auto-hillclimb status runs/fake-climb`
says where the climb is and the command that moves it on.

## 6. What it wrote

```
runs/fake-climb/
  climb.json      the declaration, with the benchmark and scorer hashes
  state.json      noise reading, proposals, selections, held-out scores, terminal
  cases.jsonl     one line per cell
  ledger.jsonl    one line per attempt, refused ones included
  reservations.jsonl  every call that may spend, opened before it starts and closed once settled
  events.jsonl    every state the machine entered
  arms/<id>/      arm.json and patch.diff per arm
  variants/<id>/  the target's build of each arm
  work/           each cell's working folder
  outputs/        what the target answered in each cell
```

```python runnable
from pathlib import Path

from auto_hillclimb.services.ledger import FileLedger

ledger = FileLedger(Path("runs/fake-climb"))
print([(row.arm_id, row.stage, row.status) for row in ledger.rows()][:4])
print(Path("runs/fake-climb/arms/e2-a1/patch.diff").read_text())
```

Every file and field is in the [run directory reference](../reference/run-directory.md).

## 7. Break it on purpose

Copy the example and change one thing at a time to walk the [paths](../concepts/paths.md):

| Change | What happens |
|---|---|
| `budget.cap_usd: 0.2` | the climb ends `stopped` during epoch 1's full run |
| `noise_reading: none` | the base is scored once; no arm can win |
| `binds: {fact: budget_reached}` | the fake target reports no facts, so the climb ends after the baseline |
| `target_options: {faults: [{kind: crash, case: c2, arm: e1-a2}]}` | `e1-a2` is recorded `crashed`; the epoch goes on |
| `run … --review` | the climb pauses after epoch 1's arms are built, before any runs |

Next: [write an adapter for your own harness](target-adapter.md).
