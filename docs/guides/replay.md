# Replaying a climb: `replay`, `triage`, `priors`

Three read-only commands recompute what a recorded climb decided, how its failures route, and
what a folder of climbs tried, from the run directories alone. They make no model call and
write nothing into a run directory. A change to selection, noise or routing is proved by
replaying saved ledgers before it is merged.

Terms are in the [vocabulary](../concepts/vocabulary.md).

## `replay`: the decisions under two rules

```bash
uv run auto-hillclimb replay runs/<climb> [runs/<other> …] [--verifier CLASS] [--declare FILE]
```

For each run directory, replay recomputes the noise reading, each epoch's selection, the
held-out check and the terminal twice:

- under the **recorded** rule, the one the climb was run with, which must reproduce the
  terminal on record;
- under the **current** rule, the engine's rule today.

```
climb.json + cases.jsonl + ledger.jsonl + state.json ─▶ baseline ─▶ noise ─▶ each epoch's
selection ─▶ held-out check ─▶ terminal   (once per rule)
```

What differs between the two rules:

| | recorded | current |
|---|---|---|
| noise reading | the difference of the two baseline means | the mean per-case difference |
| a cell the judge could not mark | crashed its arm | inconclusive, left out up to `max_inconclusive_share` |
| the held-out set | the epoch's selection is the winner | the winner must beat the base there |
| the verifier margin | the declared class's, if any | the same, or `--verifier`'s for a climb that declared none |
| thresholds and win rule | as declared | as declared, or as `--declare` gives them |

```python runnable
from pathlib import Path

from auto_hillclimb.api.cli import main
from auto_hillclimb.steering.replay import render_replay, replay_run

assert main(["run", "examples/fake_climb.yaml"]) == 0
replay = replay_run(Path("runs/fake-climb"), verifier="judge_uncalibrated")
print(render_replay(replay))
assert replay.reproduces_record and not replay.changed
```

The last two lines of the output are the verdict:

```
the recorded rule reproduces the record: yes
the verdict changes under the current rule: no
```

Exit codes: 0 when every recorded rule reproduces its record, 4 when one does not (the replay
and the engine disagree: a bug in one of them).

**`--verifier CLASS`** reads a climb that declared no verifier as if it had, for the current
rule only: `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind`,
`judge_uncalibrated`.

**`--declare FILE`** reads a YAML mapping of climb fields as declared, for the current rule
only. Only `thresholds` and `win_rule` may be given: the fields that change how recorded cells are
judged, never which cells were run.

```yaml
# declare.yaml
win_rule: both
thresholds:
  - {metric: "criterion:steps", op: ">=", value: 0.5}
```

What replay cannot do: when the current rule keeps a different arm than the record did, a later
epoch's arms were still proposed from the recorded one. Replay scores them against the arm the
current rule keeps, and says so ("its arms were proposed from …") whenever the parent is not
the one the topology plans under that rule; what a proposer would have
written from the other parent cannot be replayed. A cell recorded before `inconclusive`
existed is read as inconclusive when it crashed with its agent cost measured and no criteria.

## `triage`: how the failures route

```bash
uv run auto-hillclimb triage runs/<climb>
```

Routes the recorded climb's failed cases with the deterministic signals: before each epoch's
proposer call (over the search cells of the arms of earlier epochs) and once over every cell.
See [failure routing](failure-routing.md#5-route-a-recorded-climb).

## `priors`: what earlier climbs tried

```bash
uv run auto-hillclimb priors runs/ [--out priors.md]
```

One section per climb under the folder: its benchmark, its case set, its terminal and winner,
the arms an epoch kept and the candidates it did not, each with the change its proposer
described. A folder without a `climb.json` is skipped.

```python runnable
from auto_hillclimb.services.priors import read_priors, render_priors

text = render_priors(read_priors(Path("runs")))
print(text)
assert "- kept: e1-a1: Ask for citations" in text
```

```
# What earlier climbs tried

## fake-climb (fake, case set 43570f1b6336): reported, kept e2-a1
- kept: e1-a1: Ask for citations
- kept: e2-a1: Ask for worked steps
- lost: e1-a2: Ask for brevity
```

To hand it to the next climb's proposer, declare `priors: true` on that climb. Before each
proposer call the engine writes `feedback/priors.md` into the working copy: the other climbs
in the same runs folder that began on the same base hash, each with only the arms it kept and
the lessons its held-out set confirmed ([reflect](../concepts/state-machine.md#reflect); a
climb that kept nothing is left out), and an event `priors` with how many there are. It is
proposer input only: selection never reads it, and a climb without `priors` sees exactly what
it saw before. To hand over the whole file instead, write it into the harness folder and name
it as reference material: `surface.reference: ["priors.md"]`; the proposer reads it under
`reference/` and cannot change it.

## Proving a change to the rule

1. Write down, before running, the verdict you expect each saved climb to get.
2. Change the rule in `core/` or `strategies/`, with its tests.
3. `replay` every saved run directory. Each must still reproduce its record under the
   recorded rule (exit 0); the current rule's verdicts must match what you wrote down.
4. Keep the replay output with the change.
