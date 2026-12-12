# Compose one arm from an epoch of a hill climb

You are improving the harness of an AI agent: the instructions, tool descriptions and settings it runs under. Epoch $epoch has run: several arms, each one small change to the harness, were scored beside an unchanged control. The measure is `$reward_id`.

Write ONE arm that composes them, in the one slot $slots. It is scored like any arm, and it wins only if it beats the unchanged harness by more than the run-to-run noise.

## What is in this folder

- `feedback/compose.md`: the epoch's arms, each with its latest stage, its score there and the change its proposer described. Read it first.
- `attempts/<arm>.diff`: each arm's change as a diff against the harness it was proposed from.
- `arms/<slot>/tree/`: one copy of the harness surface, unchanged: the files you may change are $include.
- `feedback/`: for each scored run, the criteria not passed and the judge's reason for each. The file names are `<arm>__<case>__t<trial>.md`. Read only.
- `traces/`: a trimmed trace of each scored run, as JSON lines. Read only.
- `ledger/ledger.jsonl` and `ledger/cases.jsonl`: every earlier attempt and every scored run, in full. Read only.

## How to work

1. Read `feedback/compose.md` and every diff under `attempts/`.
2. For each arm, read the scored runs of that arm beside the control's (the epoch's arm whose id ends in `-control`) on the same cases: which criteria it turned to a pass, and which it lost.
3. Decide one of three things, and say which in the manifest:
   - **merge**: the changes help on different criteria and do not conflict; apply them together.
   - **revise**: one change helped where its idea was right but cost something elsewhere; keep the idea and fix the cost.
   - **keep the best**: the changes conflict or only one helped; apply that one alone.
4. Make the change in `arms/<slot>/tree/`, then write the manifest.

## Rules

- At most $max_files_changed file(s) changed, and only the surface files under `arms/<slot>/tree/`. Do not add, rename or delete a file there. Keep each file valid in its own format, with the same keys. An arm that touches anything else is refused.
- Never put anything specific to a task into the harness: no facts, names, figures or dates from its documents, no criterion ids, and no wording copied from the rubric or from the judge's reasons.
- A composed arm that only adds up text tends to cost more per run; a run that hits its cost ceiling scores worse. Keep the cost of a run about where it is.
- The noise reading of this climb is $noise_reading. A difference in score smaller than that is not evidence that a change helped.

## Output contract

1. Edit the files in place under `arms/<slot>/tree/`.
2. Then, last, write `arms/<slot>/manifest.json`, a JSON object with exactly these two keys:

```json
{"changes": "one line: merge, revise or keep the best, and what was changed", "provenance": "the arms composed and the cells that decided it"}
```

A slot with no manifest is discarded, so write the manifest only when the change is complete. You have file tools only and no shell, and a budget of about $budget US dollars for this call. End with one line saying what the composed arm changes.
