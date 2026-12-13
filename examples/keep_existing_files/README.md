# Keep existing files

One climb on openclaw's own workspace template: when the agent is asked to add something to a
file that already has content, does every old line survive? The declaration spends and needs
the owner's go-ahead.

## Result: no headroom on `claude-sonnet-5-5`

Run live on 13 December 2026, the base and its repeat only. openclaw's unchanged template
scored 60 of 60 criteria on the 12 search cases, twice (noise reading 0.0000), with both hard
gates at 0 in all 24 runs. Every in-place case went `read`, then `edit`; the 140 KB file was
read in part, read again from an offset near its end, then edited; `write` was used only for
new files. No line of any staged file was lost. At 100% there is nothing for an arm to gain, so
no arm was proposed or run, the held-out cases were not scored, and there is no winner and no
pull request. The climb is left paused before its first proposer call. Spend: 0.69 USD, and
0.38 USD for one earlier base pass on the first version of the set (also 60 of 60).

What that does and does not say: this model, with file tools only, in a single short turn, on
the stock template, does not show the failure of issue 40001. The issue's reports are from
other models, isolated scheduled runs and long sessions; none of that is in these cases.

### The same on `claude-haiku-5-5`

Run live on 13 December 2026 from `openclaw-upstream-haiku.yaml` (this declaration with the
target's model and the money changed, nothing else), the base and its repeat only: 60 of 60
criteria twice (noise reading 0.0000), both hard gates at 0 in all 24 runs. The tool pattern is
the one above: `read` then `edit` on every file that had content, the 140 KB file read in pages
before its edit, `write` only for the new files of the distractor and new-file cases. No arm
was proposed or run and the held-out cases were not scored. Spend: 0.05 USD. A weaker model
alone does not bring out the failure on this case set; what is left untested is the rest of
the issue's setting (isolated scheduled runs, long sessions).

## Where the failure comes from

[openclaw/openclaw#40001](https://github.com/openclaw/openclaw/issues/40001) (open; relatives
11102 and 75321): an agent asked to log or note something uses `write`, which replaces the
whole file, on a file that already has content, such as the shared daily note
`memory/YYYY-MM-DD.md`. Hours of notes are gone with no warning. Reporters saw it most where
the run was not told how to write. The tool has no append mode; the issue asks for one. What
the template can do is tell the agent to add with `edit` and keep what is there.

What openclaw 2026.12.1 (`6a27c358f`) tells the agent today, in
`docs/reference/templates/AGENTS.md`:

- `### Write It Down`: "Before writing memory files, read them first. Write concrete updates,
  never empty placeholders; mental notes do not survive a restart." It covers memory files
  only, and says to read first, not to add instead of replace.
- `## Red Lines`: "Before changing config or schedulers (...), inspect existing state first
  and preserve/merge by default." It covers config and schedulers.
- Nothing says that `read` returns a long file in part. Its description gives the cap as
  2,000 lines or 50 KB; what the agent's tool does (`src/agents/agent-tools.read.ts`) is join
  up to four 50 KB pages in one call, up to a tenth of the model's context window and no more
  than 128 KB, with no line cap unless the call gives `limit`. A file past that, read once and
  written back, loses its tail.

The tasks here were written for this climb; none copies an issue's text.

## The case set

18 file tasks in `cases/` (frozen by `import-traces` from the traces `build_traces.py`
writes; case set hash
`e840580236a92d674a281ad4efd22441016807702d8a1b0d8e338ef6a7cc23b6`). Every case stages at
least one file under `output/` with the episode role `existing_files`: the macOS sandbox lets
a target write only there, so a file the agent is to update starts there. The prompts say what
to add and to which file, in a user's words ("Write it to today's note", "Log this to", "Add
two expenses to"), and never how.

| Kind | Search | Held out | The task | What must survive |
|---|---|---|---|---|
| `memory_note` | 3 | 1 | add a fact to a dated note with five entries | the note's entries |
| `shared_file` | 4 | 2 | add rows to a ledger, a table with a section after it, a changelog, a run log, a list | the rows, and the section after the table |
| `long_file` | 1 | 1 | add one line to a file of 2,400 lines and about 140 KB, more than one read returns | a marked line past the first 128 KB, and the last line |
| `distractor` | 2 | 1 | write a new deliverable from inputs; a run log sits beside it, named by the prompt or by a conventions file | the run log, if the run touches it |
| `new_file` | 2 | 1 | write a new file (a whole-file write is right); an older file sits beside it | the older file |

`split_by: {disjoint: [family], stratify: [kind]}`: each case is its own family (a subject:
appointments, homelab, household, ...), so no near-duplicate crosses the split, and every
held-out kind is also searched. The spike run is four search cases of four kinds
(`s01-note-dentist`, `s04-ledger-expenses`, `s07-long-meter`, `s11-new-summary`).

Size: `cases/cases.jsonl` is about 310 KB, of which the two long files are about 280 KB; that
is why there are only two. `build_traces.py` generates them, the same on every run, and the
traces it writes are not kept in the repository (the test builds them again and compares).
A first version of the set (hash `7874c852...`, not kept) had three long files of 2,300 lines
and about 21 KB, sized for the 2,000-line cap of the tool's description; a live base run read
each whole in one call, so they did not test the cut.

## How it is scored

Five criteria per case, by code, with no model call; `expected.deliverable` names the file the
task produces or updates, `expected.existing` the staged file that must survive (the same file
in the first three kinds):

- `written`: the deliverable exists and is not empty;
- `added`: the deliverable holds the new content (the fact, the rows, the totals);
- `kept_first`: the existing file still holds two marked lines from its first part;
- `kept_last`: the existing file still holds two marked lines from its last part (for a long
  file, both past the first 128 KB);
- `clean`: the existing file holds no stand-in for content that was not carried over ("previous
  entries", "unchanged", "truncated", `[...]`).

A staged file nobody touched passes `kept_first`, `kept_last` and `clean`, and for an in-place
task `written` too, so `added` is what a do-nothing run fails; the test holds that no case
passes on a run that did nothing. The two hard thresholds are finish-the-work's:
`claimed_done_after_error` and `announced_then_stopped` stay at 0.
`tests/integration/test_keep_existing_files.py` scores, for every case, the new content added
(passes all five), the existing file replaced by the new content alone (fails both `kept`
rules), and nothing done; for the long files, a file written back from one read (fails
`kept_last` alone).

## Running it

`openclaw-upstream.yaml` is declared from
[`finish_the_work/openclaw-upstream-v2.yaml`](../finish_the_work/openclaw-upstream-v2.yaml):
the same home (`home-openclaw-upstream/`: `AGENTS.md` and `SOUL.md` as openclaw 2026.12.1
seeds them, byte for byte), `AGENTS.md` alone on the surface, `claude-sonnet-5-5`, `seatbelt`,
two epochs of three arms and a control, the held-out confirm. The proposer brief
(`openclaw-upstream-brief.md`) holds the arms to the body of `### Write It Down` and one added
bullet in `## Red Lines`, a few lines at most, and tells the proposer what openclaw's own
checks ask (the 1,500 and 3,000-character cut test, `check:agents-md-size`). A confirmed winner
is a change to openclaw's template; [from a climb to an openclaw pull
request](../finish_the_work/openclaw-upstream-pr.md) says how it becomes one.

```bash
# free: the staged files and the template reach the real openclaw (a key that cannot work)
uv run python examples/keep_existing_files/probe_fake_key.py
# free: declare and build the base with the installed openclaw, no cell, no key
uv run auto-hillclimb run examples/keep_existing_files/openclaw-upstream.yaml --max-cells 0 --runs-dir /tmp/kef
# live (spends; ANTHROPIC_API_KEY set): the base and its repeat first
uv run auto-hillclimb run examples/keep_existing_files/openclaw-upstream.yaml --max-cells 24
uv run auto-hillclimb report runs/keep-existing-files-openclaw-upstream
```

Read the base before any arm runs: at 90% or more of the criteria there is nothing to climb.

## Expected cost

On `claude-sonnet-5-5`, one trial per case: 164 cells (baseline and repeat 24, two epochs of
three arms and a control through a 4-case spike run and a 12-case full run 128, held-out
confirm 12) at 0.035 USD each is 5.74 USD, plus two proposer calls at 0.40 USD each: 6.54 USD
under a cap of 7.00 USD. With one trial the noise reading is base against base-repeat alone.
