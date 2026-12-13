---
name: operator-propose
description: Write an epoch's arms by hand when an auto-hillclimb climb declares proposer operator - read the handed working copy and its feedback (ledger, slots, slices, traces, priors, earlier diffs), write one arm per slot with one change on one axis each, write each manifest, hand them in with propose and resume. Use when a climb exits 6 waiting on the operator, when asks shows a propose ask, when status says an epoch waits on the operator, or when asked to "propose the arms" or "write this epoch's candidates" yourself.
---

# Propose as the operator

With `proposer: operator`, each epoch stops at propose and hands the operator (a person or
their coding agent) the same working copy a sandboxed proposer would get. The loop diffs and
checks what comes back exactly as it checks any proposal. The rules and the reasons:
[when the operator proposes](../../../docs/guides/proposer.md#when-the-operator-proposes) and
[arms the operator wrote](../../../docs/concepts/frozen-evaluation.md#arms-the-operator-wrote).

## Rules

- **Never touch the evaluation.** You can read the whole run directory, cells and judge's
  reasons included. Do not change, copy into an arm, or quote in a manifest anything from the
  benchmark's cases, rubric, scorer or expected answers. Never open the held-out cases: they
  are what your arms are confirmed on. An arm that holds grader text is refused at check.
- **Edit only the slots.** Write under `runs/<id>/operator/epoch-<n>/workcopy/arms/<slot>/`
  and nowhere else: not the surface root, not `climb.json`, not the cases, not the loop's
  code. Anything else is `ClimbDrift` or simply ignored.
- **One arm per slot, one change on one axis each.** An arm spanning two axes is refused
  (`max_axes_per_arm`); two ideas in one arm make its lead unreadable. A slot you leave as it
  was proposes nothing.
- **Your arms are marked.** Each is `origin: operator` in `arm.json`, the ledger, `report`,
  `status` and `release-check`, and a winner in their lineage is released only after a
  held-out confirmation. Say so when you report.
- **Your work is not metered.** The loop charges nothing for the epoch's propose step; any
  model you call yourself is outside its cap, so do not spend on it unasked.

## Steps

### 1. Find what waits

```bash
uv run auto-hillclimb status runs/<id> --json
uv run auto-hillclimb asks runs/<id> --json
```

The ask (kind `propose`) names the epoch and the slots (`a1 … an`). The working copy is
`runs/<id>/operator/epoch-<n>/workcopy/`.

### 2. Read the evidence

| Path in the working copy | Read it for |
|---|---|
| `arms/<slot>/tree/` | the incumbent's surface files: what you change (empty when the surface names a file the incumbent does not have, as pi's optional `SYSTEM.md`: create it there) |
| `ledger/ledger.jsonl`, `ledger/cases.jsonl` | every attempt so far and its per-case results (no held-out rows) |
| `feedback/<run>.md` | per scored run, the criteria not passed and why |
| `feedback/slices.md`, `feedback/slots.md` | where the fixable misses fall, and what each slot is aimed at |
| `feedback/priors.md` | what other climbs on the same base kept |
| `traces/<run>.jsonl` | what the agent actually did, trimmed |
| `attempts/<arm>.diff` | every earlier arm's diff, refused ones too: do not repeat a loser |
| `reference/` | files the surface names as reference, read-only |

The full list: [the isolation boundary](../../../docs/concepts/protocol.md#the-proposers-isolation-boundary).
For a past climb's queues and lessons, `uv run auto-hillclimb triage runs/<id>` and
`uv run auto-hillclimb priors --runs-dir runs` are free.

Name the failure each arm aims at, from a criterion or a fact that failed on several cases,
not from one case's wording.

### 3. Write each arm

For each slot you fill:

1. Edit files under `arms/<slot>/tree/`, only those the surface's `include` allows, at most
   `max_files_changed`, text only, no symlinks.
2. Write `arms/<slot>/manifest.json`:

   ```json
   {"changes": "Name the missing input before writing the deliverable",
    "provenance": "feedback: facts failed on 3 of 4 missing-input cases; trace shows the turn ends after the read"}
   ```

   `changes` is one line on what changed; `provenance` is the evidence it came from. Both
   must be non-blank.

Vary the slots across ideas (different failures, or different axes), not across wordings of
one idea. The full refusal list: [refusal rules](../../../docs/concepts/action-space.md#refusal-rules).

### 4. Hand in and resume

```bash
uv run auto-hillclimb propose runs/<id> --request-id propose-epoch-1
uv run auto-hillclimb run runs/<id> > run.log 2>&1 &
uv run auto-hillclimb status runs/<id> --wait --timeout 3600
```

Under `interactive`, resume with `uv run auto-hillclimb interactive runs/<id>` instead.
`propose` prints each slot and whether it holds a manifest; it judges nothing. The next run
diffs and checks each slot: read refusals with `report` (status `refused`, stage `check`, the
rule's reason). Exit 6 again means the next epoch waits on you: back to step 1.

## What to report

Per slot: the arm id it became (`e<n>-a<k>`), its one-line change, its axis, the evidence,
and whether it was refused at check and why. Then, once the epoch is scored, each arm's lead
against the noise reading, and a reminder that every arm here is `origin: operator` and needs
the held-out confirmation before any release.
