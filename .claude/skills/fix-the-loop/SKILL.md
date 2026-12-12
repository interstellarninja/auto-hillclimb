---
name: fix-the-loop
description: Fix a bug in auto-hillclimb itself that a climb exposed - reproduce it offline, write a test that fails first, fix it on a branch between climbs, run the four checks and the replay check, update the docs in the same commit, and merge only while no climb runs on the old code. Use when a climb refused, crashed, charged, selected or reported something wrong because of the loop (not the harness), when replay exits 4, when a run directory will not resume although nothing changed, or when asked to fix, harden or change the loop's engine, selection, spend gate, ledger or command line.
---

# Fix the loop

The loop's verdicts are only worth something if the loop holds still while a climb runs and
every change to it is proved against the climbs already recorded. The contributor's guide is
[AGENTS.md](../../../AGENTS.md): its commands, layering and the seven invariants apply here
in full.

## Rules

- **Between climbs only.** Wait for every climb that runs on this checkout to reach a pause
  or a terminal (`uv run auto-hillclimb status --runs-dir runs`). Never edit the installed
  package under a running climb, and never resume a paused climb on changed code until the
  replay check below passes.
- **On a branch.** One fix per branch, one change per commit, each with the test that holds
  it. No direct commit to the main branch.
- **Never weaken a guard to get a winner.** Selection, the noise reading, `min_effect`, the
  thresholds, the held-out confirmation, the freeze (hashes, `ClimbDrift`), the spend gate
  and the ledger are what make a winner real. A change that lets a climb produce a winner it
  did not produce before is a rule change: it is proved by replay against verdicts written
  down in advance ([proving a change to the rule](../../../docs/guides/replay.md#proving-a-change-to-the-rule)),
  and the person decides it. A test edited to pass is not a fix.
- **No live inference, no key, no spend** to reproduce or test. Every test runs offline.

## Steps

### 1. Reproduce

From the run directory the climb left, with free commands:

```bash
uv run auto-hillclimb status runs/<id> --json
uv run auto-hillclimb report runs/<id> --json
uv run auto-hillclimb replay runs/<id> --json     # 4: a recorded rule did not reproduce
uv run auto-hillclimb triage runs/<id>
```

Then the smallest offline reproduction: the fake target, fake benchmark and fake proposer
(`examples/fake_climb.yaml`), or the test helpers in `tests/support.py`. Name the invariant
or documented behaviour that broke, with the file and line.

### 2. A test that fails first

Add the test in the folder of `tests/` that mirrors the code, named
`test_given_<state>_when_<action>_then_<outcome>`, asserting full values. Run it and see it
fail for the reason you named.

### 3. The fix, on a branch

```bash
git switch -c fix/<short-name>
```

Read the `CLAUDE.md` of the package you change (its allowed imports and status). Keep the
layering (`tests/test_layering.py`). A stored name that changes goes through `RENAMED` in
`core/legacy.py`; a new `Climb` field with a default goes in `_LATER_FIELDS`, so old run
directories keep their fingerprint and resume.

### 4. The four checks

As in [AGENTS.md, Commands](../../../AGENTS.md#commands), in order:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest -m "not docker"
```

### 5. The replay check

Every saved run directory must replay the same, byte for byte, before and after the fix:

```bash
bash .claude/skills/fix-the-loop/references/replay-check.sh save   before/ RUN_DIR ...
# ... apply the fix ...
bash .claude/skills/fix-the-loop/references/replay-check.sh compare before/ RUN_DIR ...
```

The script is [replay-check.sh](references/replay-check.sh). Give it every run directory you
have: your recorded climbs plus the golden ones (`tests/integration/golden/old-names/run`
and `tests/integration/golden/old-names/thread-run`). It ends
with `replay diffs: 0 of N`. Any diff is either the bug the fix is meant to correct (then
write down, before running, which run directories change and to what verdict, and show the
person) or a regression (then the fix is wrong).

### 6. Docs in the same commit

The reference pages, the package `CLAUDE.md`, the vocabulary, `docs/status.md` and
`llms.txt` change with the code; `uv run pytest tests/docs` holds them to it. A fix found by
a climb gets a line in `CHANGELOG.md`.

### 7. Commit and merge between climbs

```bash
git commit -m "<what changed>"   # message names the test that holds it, and any test whose meaning changed and why
```

Merge only once the checks and the replay check pass and no climb is running on the old
code. A climb paused before the fix resumes on the fixed code only if its replay was in the
check.

## What to report

The bug (what the climb did, what it should have done, the invariant), the failing test,
the fix's commits on the branch, the four checks, `replay diffs: 0 of N` (or each diff with
the verdict written down in advance), and any test whose meaning changed and why.
