---
name: climb
description: Operate an auto-hillclimb climb end to end from the command line - fetch the target, doctor, write or pick a declaration, run or interactive, status --wait, show the person each ask and record their answers, hand in operator arms, resume, report, replay, release-check and release. Use when asked to improve, climb, benchmark or tune a harness with this loop ("improve hermes on these tasks", "run the climb", "resume runs/<id>", "what did the climb find", "release the winner"), or when a climb is waiting, paused or ended and someone asks what to do next.
---

# Operate a climb

A climb is one run of the loop on one harness: a baseline scored twice, then epochs of
propose, check, build, spike run, full run, select and record, under a hard spend cap, ending
in exactly one terminal. Terms: [vocabulary](../../../docs/concepts/vocabulary.md). Every
command and flag: [the command line](../../../docs/reference/cli.md). The path this skill
follows, with every exit code: [climb hermes](../../../docs/guides/quickstart-hermes.md).

## Rules

1. **Money.** Never start a run that spends unless the person asked for it, and keep the cap
   they gave. `run`, `interactive`, `try`, `auto`, `arms-race` and `bench score` spend; every
   other command is free. Rehearse on the fake target first. A cap is never raised mid-climb:
   a new cap is a new climb ([running live safely](../../../docs/guides/running-live.md)).
2. **Keys.** The provider's key lives in the shell the person set it in, and reaches only the
   target's child process. Never print it, echo it, write it to a file, put it in a
   declaration, a commit or a message, or read a `.env`. `doctor` checks the variable by name
   and never prints its value.
3. **A climb's inputs are frozen.** Never edit a running or paused climb's declaration, case
   files, scorer, surface base files or `climb.json`. A resume compares them with what was
   started and refuses with `ClimbDrift` (exit 2, naming the fields); a hash mismatch on the
   benchmark fails the climb. To change any of them, end the climb and declare a new one
   (`redirect` or `widen` write the next declaration for you)
   ([frozen evaluation](../../../docs/concepts/frozen-evaluation.md)).
4. **The loop's own code is fixed only between climbs.** If a climb exposes a bug in the
   loop, stop at the climb's next pause or terminal, and fix it on a branch with the four
   checks and the replay check (the `fix-the-loop` skill). Never patch the installed package
   under a running climb, and never resume a climb on changed loop code without that check.
5. **Person-only asks.** A review, a release and an expiring hold are the person's. Show
   them the asks (`asks --json`) and the diffs under `runs/<id>/arms/<arm>/patch.diff`, then
   record exactly what they said with `decide`. Never answer for them, never pick for them,
   never apply a release patch yourself.
6. **Report honestly.** No winner is a result: say so, with the noise reading and the best
   lead. A lead inside the noise is not a win. A winner the held-out set did not confirm is
   not released. Quote numbers from `report --json`, not from memory.

## Steps

### 0. Rehearse offline (free)

```bash
uv sync
uv run auto-hillclimb run examples/fake_climb.yaml --runs-dir /tmp/runs   # exit 0
```

The quickstart's `bash offline` block is the full rehearsal of the interactive path, asks
included.

### 1. Fetch and check the target (free)

```bash
uv run auto-hillclimb target fetch hermes --ref REF       # needs the network; calls no model
uv run auto-hillclimb doctor --target hermes --benchmark episodes --proposer claude_code
```

| `doctor` exit | Do |
|---|---|
| 0 | go on |
| 8 | each `FAIL` line is followed by the command that fixes it; run it (or ask the person, for a login or a key), then `doctor` again |

Write down the commit `target fetch` printed: the climb ran on it, and an upstream pull
request starts from it. For hermes, the fetch also prints three `export
AUTO_HILLCLIMB_HERMES_*=` lines (PYTHON, EXPORT, TEST_PYTHON). It links the default paths only
where no real folder is there, so with an earlier install or a second ref the defaults are
another hermes: export the three lines in every shell that runs, resumes, checks or releases
the climb (`run`, `interactive`, `release-check`, `release`, `widen`). A climb on hermes's own
source builds its base from that export. For a new process target, run its fake-key probe once before any real
call ([keep the key out](../../../docs/guides/running-live.md#4-keep-the-key-out)).

### 2. Pick or write a declaration

- An example under `examples/` that fits (each says what it costs in its header), or
- a new one: use the `author-climb` skill. It ends with a priced cap, a frozen case set with
  a held-out split, and a smoke (`--max-cells 1`) already read.

Check a declaration without spending: `uv run auto-hillclimb run climb.yaml --max-cells 0
--runs-dir /tmp/check` declares it and builds the base arm, and runs no cell.

### 3. Run

Workflow (nobody reviews arms; the release still waits on a person):

```bash
uv run auto-hillclimb run climb.yaml --runs-dir runs > run.log 2>&1 &
uv run auto-hillclimb status runs/<id> --wait --timeout 3600
```

Interactive (the person reviews each epoch's arms before they run):

```bash
uv run auto-hillclimb interactive climb.yaml --runs-dir runs > interactive.log 2>&1 &
uv run auto-hillclimb status runs/<id> --wait --timeout 3600
```

Cheap looks first, before a whole climb: `--max-cells 1` (one cell, then pause), `--review`
(pause once the arms are built), `--last-epoch 1`.

A base that leaves no headroom (it already scores at or near the top): pause after the
baseline with `--max-cells N` (N the baseline's cells), show the person the report, and on
their word end the climb at no further cost. No proposer is called and no held-out cell runs:

```bash
uv run auto-hillclimb run runs/<id> --last-epoch 0
```

### 4. Branch on the exit code

| Exit | Means | Do |
|---|---|---|
| 0 | reported with nothing to answer, or paused with nothing to answer | `report`; if paused, run the `next` line `status` printed |
| 1 | ended `stopped` (the cap, a halt) or `failed` | `report`; say which and why; do not restart with a bigger cap unasked |
| 2 | refused: one line on standard error | read it; `ClimbDrift` means an input changed (rule 3); nothing was spent |
| 6 | waiting on a person, or (`proposer: operator`) on the operator's arms | step 5 |
| 7 | `status --wait` timed out | still running: wait again; paused: run its `next` line |
| 8 | `doctor`: something missing | step 1 |

To stop everything under a runs folder: `uv run auto-hillclimb halt --runs-dir runs --reason
TEXT`. Only a person clears it (`uv run auto-hillclimb halt --runs-dir runs --clear`).

### 5. Answer what waits

```bash
uv run auto-hillclimb asks runs/<id> --json
```

A review or a release ask: show the person each ask's `summary` and the arm's `patch.diff`.
Record their answer, word for word, with an idempotency id so a retry writes nothing twice:

```bash
uv run auto-hillclimb decide runs/<id> epoch-1.e1-a1=approve "epoch-1.e1-a2=refuse:REASON" --request-id review-1
```

A `propose` ask (`proposer: operator`): `decide` does not answer it. Write the arms with the
`operator-propose` skill, then hand them in:

```bash
uv run auto-hillclimb propose runs/<id> --request-id propose-1
```

Then resume from the run directory alone, with the command that started it:

```bash
uv run auto-hillclimb run runs/<id> > run.log 2>&1 &
uv run auto-hillclimb interactive runs/<id> > interactive.log 2>&1 &
```

and go back to `status --wait`.

### 6. Read the result (free)

```bash
uv run auto-hillclimb report runs/<id> --json
uv run auto-hillclimb replay runs/<id>          # exit 0: the recorded decisions reproduce
```

`replay` exit 4 means a recorded rule did not reproduce its record: report it as a loop bug
(`fix-the-loop`), not as a result.

### 7. Release (person only)

```bash
uv run auto-hillclimb release-check runs/<id>   # 0 clear or no winner; 5 blocked
uv run auto-hillclimb release runs/<id>         # first call: prints the release ask
uv run auto-hillclimb decide runs/<id> release=approve --request-id release-1   # only on the person's yes
uv run auto-hillclimb release runs/<id>         # writes release/<arm>.patch, prints the apply line
```

Under `interactive`, the release ask is already open at the terminal (exit 6). Show the
person the ask's summary (held-out scores, files, patch hash) and the patch before they
answer. `release` exits 5 when the winner may not be released (no held-out confirmation, a blocked
lineage, a base that changed). Applying the patch is the person's act; for a pull request to
the harness's own repository, use the `upstream-pr` skill. The printed apply line
(`git -C <surface root> apply`) fits a home or prompt surface; a hermes source patch (paths
under `hermes-src/`) applies to a hermes clone at the fetched commit with `git apply -p2`.

## What to report

- The terminal and the winner (or "no winner"), with the harness version (`v1 (e1-a1)`).
- The noise reading, the winner's lead and its held-out score; for no winner, the best lead
  and why it did not clear (inside the noise, a hard threshold, not comparable).
- Spend against the cap, by role, from `report --json`.
- Anything the person must decide: the open asks, verbatim.
- Any loop problem seen (a refusal you think is wrong, a replay that did not reproduce), as a
  finding for `fix-the-loop`, with the run directory.
