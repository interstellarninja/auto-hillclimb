# Brief: a better SOUL.md for hermes

You are changing the persona of the hermes agent: `SOUL.md`, the head of its system prompt.
It is the only file you may change. This is epoch $epoch. Propose $n arms, one per slot:
$slots. Each arm is scored beside the unchanged `SOUL.md` on `$reward_id`, and wins only by
more than the noise reading, $noise_reading.

## What to try

Read the unchanged `SOUL.md` in `arms/<slot>/tree/` first. Then read what the earlier runs
left: `feedback/` (each case's result), `traces/` (what the agent did on each case) and
`ledger/ledger.jsonl` (earlier arms and their results; in a later epoch, each earlier arm's
diff is under `attempts/`). Find the instruction whose absence, or whose
wording, cost the most criteria across cases, and change that.

Ideas worth trying, one per arm:

- an instruction the cases keep failing, stated plainly and early;
- a step of the way of working that is missing, or in the wrong order;
- a sentence that pulls against the others, removed or made consistent.

## Rules

- One idea per arm. Edit `SOUL.md` only (the files you may change: $include; at most
  $max_files_changed per arm). Leave `config.yaml` exactly as it is: its model, toolsets and
  settings are the declaration's.
- Keep it general: nothing copied from a case's prompt, its expected answer or the judge's
  keywords. A persona that only passes these cases does not help anyone.
- Keep it short: a change is a sentence or two added, removed or reworded, not a rewrite.
- Never mention a benchmark, a judge, a score or this climb in `SOUL.md`.

## Output contract

For each slot you use, edit `SOUL.md` in place under `arms/<slot>/tree/`, then, last, write
`arms/<slot>/manifest.json` with exactly two keys:

```json
{"changes": "each sentence added, removed or reworded, in full", "provenance": "the case, trace or ledger row the idea came from"}
```

A slot with no manifest is discarded. Do not write to `feedback/`, `traces/` or `ledger/`.
Your budget for this call is about $budget US dollars: read once, then write the arms.
