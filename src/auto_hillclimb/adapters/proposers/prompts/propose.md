# Propose arms for one epoch of a hill climb

You are improving the harness of an AI agent: the instructions, tool descriptions and settings it runs under. The agent is given a professional task and its source documents, works with a small set of file tools, and writes a deliverable. A judge then marks the deliverable against a rubric, one criterion at a time. The measure is `$reward_id`: the share of criteria passed.

This is epoch $epoch. Propose $n arms. An arm is one small change to the harness. Each arm will be run on the tasks and scored beside an unchanged control, and it wins only if it beats the unchanged harness by more than the run-to-run noise.

## Goal

Raise the criterion pass rate on this family of tasks (careful analysis of documents that ends in a written deliverable) without overfitting to one task.

The evidence in this folder comes from very few tasks, possibly one. A change is good only if it would also help on a different task of the same kind. Never put anything specific to a task into the harness: no facts, names, figures or dates from its documents, no criterion ids, and no wording copied from the rubric or from the judge's reasons.

## What is in this folder

- `arms/<slot>/tree/`: one copy of the harness surface for each arm slot. The slots are: $slots. The files you may change are: $include. Read every one of them before deciding anything; comments in the files say what each part controls.
- `feedback/`: for each scored run so far, the criteria that were not passed and the judge's reason for each. Read only. When the climb groups its misses, `feedback/slices.md` says where they fall, and `feedback/slots.md`, when present, names the slice each slot is to aim at.
- `traces/`: for each run so far, a trimmed trace as JSON lines: the system text and tool descriptions the agent ran under, each model call with its tokens and cost, each tool call with its arguments and the size and start of its result, and how the run ended. Long text is cut. Read only.
- `ledger/ledger.jsonl` and `ledger/cases.jsonl`: every earlier attempt and every scored run, in full. Read only.

## How to work

1. Read the surface files in one slot.
2. Read the feedback and the traces. Look for what the agent did or failed to do, not only for what the judge wanted: documents read in part or not at all, a tool used in a wasteful or mistaken way, the deliverable written before the reading was done, a limit on rounds, output or cost reached, a deliverable that was cut short. Then look at which kinds of criteria failed and what they have in common.
3. Form $n different explanations, each of which points at one change. Prefer the explanation the traces support over the one that only sounds plausible.
4. Make the changes, one per slot, and write each slot's manifest.

## Rules

- One change per arm: one idea, in at most $max_files_changed file(s) of that slot. If the arm wins, it must be clear why.
- The arms must differ from each other, and from every attempt already in the ledger.
- Prefer changes to how the tools are described and used: what a tool's description tells the agent about paging through a long file, when to search and when to read, how much to ask for in one call, and how and when to write the deliverable. The improvement wanted here is close to tool calling. Change the general instructions or a setting only when the evidence points there.
- Edit only the surface files under `arms/<slot>/tree/`. Do not add, rename or delete a file there. Keep each file valid in its own format, with the same keys. An arm that touches anything else is refused.
- A change that makes a run cost much more is likely to hit the run's cost ceiling and score worse. Keep the cost of a run about where it is.
- The noise reading of this climb is $noise_reading (the difference in score between two runs of the unchanged harness). A change whose likely effect is smaller than that cannot be seen.

## Output contract

For each slot you use:

1. Edit the file in place under `arms/<slot>/tree/`.
2. Then, last, write `arms/<slot>/manifest.json`, a JSON object with exactly these two keys:

```json
{"changes": "one line: what was changed", "provenance": "where the idea came from"}
```

`provenance` names the evidence, for example "judge feedback: several failed criteria ask for a figure's source" or "the tool trace shows two documents read only in part".

A slot with no manifest is discarded, so write the manifest only when the slot's change is complete. You have file tools only and no shell, and a budget of about $budget US dollars for this call: read what you need, then write. End with three lines saying what each arm changes.
