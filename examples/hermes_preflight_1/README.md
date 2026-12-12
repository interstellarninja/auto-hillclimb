# The record of a real climb on hermes

`run/` is the run directory of climb 3 of [pre-flight 1](../../docs/notes/preflight-1.md): the
loop on hermes's own source (`hermes-src/agent/prompt_builder.py`), the
[finish-the-work](../finish_the_work/README.md) v1 case set, two epochs of three arms. Winner
`v2` (`e2-a3`), $1.33 of an $8.00 cap; search cases 27/36 → 33/36, held-out 12/18 → 15/18.
The release patch is the draft pull request
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647).

Read it with no network, no key and no spend:

```bash
uv run auto-hillclimb report examples/hermes_preflight_1/run   # the scoreboard of climb 3
uv run auto-hillclimb replay examples/hermes_preflight_1/run   # recompute every decision
```

Both only read the folder. The printed scoreboard and replay are byte for byte those of the
original run directory.

## What was kept

Only what `report` and `replay` read, plus the changes themselves:

| Kept | Why |
| --- | --- |
| `climb.json`, `state.json`, `ledger.jsonl`, `cases.jsonl` | what `report` and `replay` read |
| `events.jsonl`, `decisions.jsonl` | the climb's timeline and the person's release decision, read by `status` and `asks` |
| `asks.jsonl`, `reservations.jsonl` | the release ask the person answered and each cell's spend reservation, kept as the audit trail |
| `arms/<arm>/patch.diff` | each arm's change to the source (empty for `base`, `base-repeat` and the controls) |
| `release/e2-a3.patch`, `release/e2-a3.json` | the released patch and what the person approved |

Left out (2.6 GB): the hermes source checkouts each arm ran on, the arms' full file copies
(`arm.json`, which carry hermes's whole source file), the proposers' sessions, the per-cell
working folders and traces, and the agents' outputs. Commands that read those, such as
`release-check` and `release`, need the original run directory.

## Local paths

The run's absolute paths are replaced by two placeholders: `<runs>/finish-the-work-hermes-upstream`
for the run directory itself (each cell's `trace_path` in `cases.jsonl`) and `<repo>/` for the
clone the climb was declared from (`surface.root`, `benchmark_options.path` and
`proposer_options.prompt_path` in `climb.json`). The person's request id in `decisions.jsonl`
lost its initials. Nothing else was edited.

`state.json` keeps the climb fingerprint recorded at declare, taken over the original
`climb.json`; with the paths replaced the two no longer match. Only resuming a climb checks
that fingerprint, so `report`, `replay`, `status` and `asks` read the record unchanged; a
resume on it is refused with `ClimbDrift`, as it should be for a record not meant to resume.
