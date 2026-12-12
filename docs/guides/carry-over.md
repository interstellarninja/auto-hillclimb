# Carry-over across models

A winner found on one model may not help on another. Carry-over runs the base and the winner
again on each model you declare, after the winner is kept and confirmed, and gives each model a
verdict: `carries`, `model_specific` or `not_measured`. It costs two arms per model and comes
out of the same cap.

Code: `core/carry.py`, `engine/machine.py` (`_carry`). Terms are in the
[vocabulary](../concepts/vocabulary.md).

## Declare it

```yaml
carry_over:
  split: full                      # full (default) or held_out: the cases to run again
  models:
    haiku:                         # a label: lowercase letters, digits, . _ -
      target_options: {model: claude-haiku-5-5}
      cell_estimate_usd: 0.05      # optional: one cell on this model, for the estimate
    sonnet-4-6:
      target_options: {model: claude-sonnet-4-6}
```

Each model's `target_options` are merged over the climb's own, and a target is built for each
label with the merged options, through the same factory, before the climb starts: options
the target's factory refuses stop the climb before any spend.

A model on the other provider is declared the same way, with its `provider`:

```yaml
carry_over:
  models:
    gpt:
      target_options: {provider: openai, model: gpt-6.1-terra}
```

The carry target then hands its agent `OPENAI_API_KEY` alone and prices its calls from the
GPT rows of the table. A GPT model declared without `provider: openai`, or a model the table
does not price, is refused before the climb starts.

The declaration owns the model and provider on every bundled process target. openclaw takes
them on its command line. hermes and pi also name them in the home's own config (`config.yaml`'s
`model` section, `settings.json`'s `defaultProvider` and `defaultModel`): the home's tree is
built as it is, and at launch the target writes the declared `model` and `provider` there, so
the base and the winner run on each carry model, Claude or GPT, from the same trees as at home.
An arm may not change those keys: it is refused at build, naming the key
([hermes](../reference/adapters.md#hermes-target), [pi](../reference/adapters.md#pi-target)).
`tests/adapters/test_providers.py::TestCarryOverBuild` holds it for all three targets.

## What it costs, before it runs

`run` prints the plan first:

```math
\text{estimate}(\text{model}) = 2 \times \text{cases}(\text{split}) \times \text{trials} \times \text{cell estimate}(\text{model})
```

`cases(split)` counts the cases of the declared split after the climb's case filter and its
quarantine; `cell_estimate(model)` is the model's own `cell_estimate_usd`, else the budget's.
For 9 cases, 3 trials and $0.03 a cell, that is $1.62 per model.

## What happens

```
finalise (winner w confirmed) ──▶ for each model m:
    build base@m from the surface root, w@m from w's own variant
    run both on the split's cases, every trial      (stage carry_over)
    verdict(m) from the lead of w@m over base@m
```

| Verdict | When |
|---|---|
| `carries` | the lead on that model clears the bar the winner cleared at home: more than the home noise reading plus the verifier margin, and at least the minimum effect plus the margin |
| `model_specific` | it does not |
| `not_measured` | base or winner was not scored on every cell there: a build failed, a cell crashed, or the cap ran out |

No noise reading is taken on the other model: the home reading stands in for it, which is the
cheaper and the weaker reading. The overall verdict is `model_specific` when any model's is,
else `not_measured` when any model's is, else `carries`. The cap running out ends the stage,
not the climb: the models not reached are `not_measured` and the terminal is still
`reported` with the winner.

Carry-over cells are kept apart from the race: arm ids carry `@<label>`, the stage is
`carry_over`, and routing, replay and the report's development tables leave them out.

## Try it on the fake target

The fake target takes a `model` and does not read it, so the winner carries with the same lead:

```python runnable
from pathlib import Path

import yaml

from auto_hillclimb.api.cli import main
from auto_hillclimb.services.ledger import FileLedger

declared = yaml.safe_load(Path("examples/fake_climb.yaml").read_text("utf-8"))
declared["id"] = "fake-carry"
declared["carry_over"] = {"models": {"other": {"target_options": {"model": "another-model"}}}}
Path("examples/fake_carry.yaml").write_text(yaml.safe_dump(declared), "utf-8")

assert main(["run", "examples/fake_carry.yaml"]) == 0
state = FileLedger(Path("runs/fake-carry")).load_state()
print(state.carry_over)
assert [r.verdict for r in state.carry_over] == ["carries"]
```

The run prints the plan before the scoreboard:

```
carry-over plan: $0.1320 if a winner is kept (2 arms x 3 cases x 2 trial(s) x cell estimate; other $0.1320)
```

and the report ends with the verdicts:

```
carry-over: carries (the winner's lead holds on other)
model  base    winner  lead     verdict  note
other  0.1111  0.7778  +0.6667  carries  lead +0.6667 against the home bar: more than 0.0000 and at least 0.0200
```
