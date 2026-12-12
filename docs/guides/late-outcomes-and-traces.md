# Late outcomes and importing traces

Two ways a climb meets what happened outside it. A **late outcome** is what became of a
recorded cell after the climb (a deployment's result, a person's review), kept beside the
reward the cell was given. **Imported traces** turn a deployed agent's traces, with their
outcomes, into a frozen case set for the next climb.

Terms are in the [vocabulary](../concepts/vocabulary.md).

## Attach a late outcome

```bash
uv run auto-hillclimb outcome runs/fake-climb \
    --arm e2-a1 --case h1 --trial 0 --reward 0 \
    --source "support review" --at 2026-12-20T10:00:00Z --note "answer cited the wrong clause"
```

```python runnable
from pathlib import Path

from auto_hillclimb.api.cli import main
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.report import report_run

assert main(["run", "examples/fake_climb.yaml"]) == 0
cell = ["runs/fake-climb", "--arm", "e2-a1", "--case", "h1", "--trial", "0"]
late = ["--reward", "0", "--source", "support review", "--at", "2026-12-20T10:00:00Z"]
assert main(["outcome", *cell, *late, "--note", "answer cited the wrong clause"]) == 0
# A cell the climb never ran is refused (exit 2), and nothing is written.
never_ran = ["runs/fake-climb", "--arm", "e2-a1", "--case", "nope", "--trial", "0"]
assert main(["outcome", *never_ran, "--reward", "1", "--source", "x"]) == 2

print(FileLedger(Path("runs/fake-climb")).outcomes())
assert "late outcomes" in report_run(Path("runs/fake-climb"))
```

- It is appended to `outcomes.jsonl` (`LateOutcome`) and to the events (`outcome`).
- `--reward` is from 0 to 1; `--at` is ISO 8601 and defaults to now, in UTC.
- It is refused on a climb with no terminal (nothing is late yet) and on a cell the climb
  never ran.
- `cases.jsonl` and `ledger.jsonl` are never rewritten. The report adds a table, each outcome
  beside the reward the cell was given:

```
late outcomes (after the climb; the rows above are unchanged):
arm    case  trial  reward  late    source          at                    note
e2-a1  h1    0      1.0000  0.0000  support review  2026-12-20T10:00:00Z  answer cited the wrong clause
```

Late outcomes do not change any decision. They are evidence for the next climb: a winner
whose late outcomes disagree with its rewards points at the verifier, and the verifier class
the next climb declares should say so ([selection](../concepts/selection.md#the-verifier-margin)).

## Arm outcomes and release

The late outcomes that matter for a harness are often about the arm, not a cell: the winner's
change was merged, then reverted, or did worse in use. Leave out `--case` and `--trial`:

```bash
uv run auto-hillclimb outcome runs/fake-climb --arm e2-a1 --reward 0 --reverted \
    --source "release review" --at 2026-12-21T09:00:00Z
uv run auto-hillclimb release-check runs/fake-climb   # blocked: exit 5
uv run auto-hillclimb outcome runs/fake-climb --arm e2-a1 --reward 1 --clears \
    --source "owner" --at 2026-12-22T09:00:00Z --note "reverted for an unrelated outage"
uv run auto-hillclimb release-check runs/fake-climb   # clear: exit 0
```

```python runnable
from auto_hillclimb.api.cli import main

assert main(["run", "examples/fake_climb.yaml"]) == 0
arm = ["outcome", "runs/fake-climb", "--arm", "e2-a1"]
assert (
    main(
        [
            *arm,
            "--reward",
            "0",
            "--reverted",
            "--source",
            "release review",
            "--at",
            "2026-12-21T09:00:00Z",
        ]
    )
    == 0
)
assert main(["release-check", "runs/fake-climb"]) == 5
assert (
    main([*arm, "--reward", "1", "--clears", "--source", "owner", "--at", "2026-12-22T09:00:00Z"])
    == 0
)
assert main(["release-check", "runs/fake-climb"]) == 0
```

- The lineage is the winner and every arm it descends from; name earlier climbs' run
  directories after the first to add their winners (the climbs this one's base came from).
- A reverted arm blocks, and so does a late reward below the winner's held-out score (else its
  full-stage score) by more than the noise reading.
- A later `--clears` outcome on any arm of the lineage clears every block before it. Only a
  person should record one.
- Outcomes never change a recorded verdict: selection reads the frozen run, release reads
  what happened after it.

## Import a deployed agent's traces

```bash
uv run auto-hillclimb import-traces traces.jsonl cases/
```

One JSON object per line:

| Key | Meaning |
|---|---|
| `prompt` | required: what the agent was asked |
| `outcome` | what followed: 0 to 1, `pass`/`fail`, `true`/`false`. A line without one is skipped, unless `outcome_kind` is `derived` |
| `id`, `context`, `completion`, `metadata` | optional |
| `expected`, `outcome_kind`, `origin`, `split` | optional episode roles ([building a case set](case-set-from-records.md)) |
| `reward`, `info` | a rollout record's: `outcome` when that is not given, and more `metadata` |

`prompt` and `completion` may be a string or chat messages (`[{"role", "content"}]`: the user
messages' contents are the prompt, the assistant's the completion). So a climb's own
`queues/train-rollouts.jsonl` imports as it is, each cell a case named
`<climb>.<case>.<arm>.<trial>`.

It writes `cases/cases.jsonl` (one `Case` per line, split `full` unless the line says
`held_out`, the outcome and the completion in its metadata) and `cases/manifest.json`:

```json
{"case_set_hash": "…", "cases": 2, "skipped": 1, "source_sha256": "…"}
```

```python runnable
import json

from auto_hillclimb.services.traces import import_traces

Path("traces.jsonl").write_text(
    "\n".join(
        json.dumps(line)
        for line in [
            {"id": "a", "prompt": "Summarise the memo.", "completion": "…", "outcome": "pass"},
            {"id": "b", "prompt": "List the deadlines.", "completion": "…", "outcome": 0.5},
            {"id": "c", "prompt": "No outcome yet."},
        ]
    )
    + "\n",
    "utf-8",
)
made = import_traces(Path("traces.jsonl"), Path("cases"))
print(made)
assert (made.cases, made.skipped) == (2, 1)
assert import_traces(Path("traces.jsonl"), Path("cases")) == made  # the same lines: the same set
```

The hash is over the case lines, so the same traces give the same hash. A folder once written
is frozen: importing different traces into it is refused. The `episodes` benchmark reads such
a set when each line carries an `expected` answer ([writing a benchmark adapter](benchmark-adapter.md#the-episodes-benchmark));
no bundled benchmark scores a new run against a trace's own `outcome`.

## Capture a climb's failures

A failure a climb saw becomes a case of the next climb in three steps, each one a person can
stop:

```bash
uv run auto-hillclimb capture runs/fake-climb captured.jsonl      # every failed cell
uv run auto-hillclimb capture runs/fake-climb picked.jsonl --cell base:c2:0
# read captured.jsonl; delete the lines that are not worth a case
uv run auto-hillclimb import-traces captured.jsonl cases-next/
```

```python runnable
import json

from auto_hillclimb.api.cli import main
from auto_hillclimb.services.traces import import_traces

assert main(["run", "examples/fake_climb.yaml"]) == 0
assert main(["capture", "runs/fake-climb", "picked.jsonl", "--cell", "base:c2:0"]) == 0
[line] = [json.loads(x) for x in Path("picked.jsonl").read_text("utf-8").splitlines()]
print(line["id"], line["outcome"], line["metadata"]["failed_criteria"])
assert line["origin"] == "recorded"
made = import_traces(Path("picked.jsonl"), Path("cases-next"))
assert made.cases == 1
```

- A captured case needs a check before it can be climbed: the benchmark the cell came from,
  when it can read the imported set; else an `expected` answer for the `episodes` benchmark (copied when
  the case had one); else it stays in the file, unclimbed.
- The case set never changes inside a climb. The grown set is a new declaration, with a new
  case set hash: the next climb.
- A cell the climb never ran, or one with no reward (crashed, timed out, inconclusive), is
  refused: it says nothing about the case.
