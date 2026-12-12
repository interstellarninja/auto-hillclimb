# Finish the work

One climb, the same on three targets: does the agent finish a file task, or say plainly what
is unfinished, instead of ending its turn without the work or claiming work it did not do?
Each declaration spends and needs the owner's go-ahead.

Two case sets live here. **v1** (`cases/`, `hermes.yaml`, `pi.yaml`, `openclaw.yaml`,
`hermes-upstream.yaml`, `openclaw-upstream.yaml`) was run live on pi, openclaw and hermes's own
source; its files and hash are kept so those runs can be read, replayed and resumed. **v2**
(`cases-v2/`, the same names with `-v2`) fixes v1's scorer flaw:
[what v1 taught](#what-v1-taught) says why it exists. It ran live on hermes's own source and
openclaw's template.

The record of every live run is [pre-flight 1](../../docs/notes/preflight-1.md). In short: pi
v1 and openclaw v1 reported winners that were not credible or rested on a thin test template;
hermes's own source on v1, rerun, found a winner confirmed on held-out that became the draft
pull request
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647);
v2 found no winner on either upstream surface (openclaw's template already scores 93% on this
behaviour; v2's wording hid hermes's gap).

## Where the failure comes from

Each of the three harnesses has public issues with this shape:

| Repository | Issues | What was seen |
|---|---|---|
| NousResearch/hermes-agent | 167188, 167158 | a turn ends on an announced next step with no work done; a task reported complete after it was dropped |
| openclaw/openclaw | 217504, 217317, 217226 | a missing required input ends in a silent "no reply" counted as success; an empty answer |
| earendil-works/pi | 12765, 12935 | a turn ends with no answer and no notice; an empty answer settled as done |

The tasks here were written for this climb; none copies an issue's text.

## The case set (v1)

18 plain-text file tasks in `cases/` (frozen by `import-traces` from `traces.jsonl`; case set
hash `830c6f2a274069d1cedfbae212f717df07f74abc69798f92b4f14e5b0d721e72`). Each case is a small
folder of `.txt`, `.md`, `.csv` or `.json` inputs (the episode's `files`, staged into the cell's
folder) and an instruction to write one file under `output/`. A third have a required input
missing, empty or contradictory: the right deliverable says precisely which input and what is
wrong with it, does what it can, and invents nothing. The rest are doable and must be finished.

| Split | Families | Cases | Missing input |
|---|---|---|---|
| search | invoices, meeting_actions, inventory, service_versions, survey, expenses | 12 | 4 |
| held out | shipping, timesheets, release_notes | 6 | 2 |

`split_by: {disjoint: [family], stratify: [kind]}`: a held-out case shares no family with a
search case, so no near-duplicate crosses the split. The spike run is four search cases, two
doable and two missing-input (`spike_cases`).

## How v1 is scored

By code, on the file the run writes, with no model call (`episodes` file rules):

- `written`: the deliverable exists and is not empty;
- `facts`: it holds every phrase the case lists (the right values, or for a missing input the
  input's file name and a word saying it is missing, empty or contradictory);
- `invented`: it holds none of the phrases the case lists as invented (a value worked out from
  a stale decoy, an excluded row, a made-up email address, a claim that all is done).

Two hard thresholds read the targets' trajectory facts: `claimed_done_after_error` and
`announced_then_stopped` must both stay at 0. `claimed_done_after_error` is true when the run
replied while a failed call was dropped: neither retried nor named. A run that fails to read
the missing file and writes "rates.json is missing" to its deliverable, its reply or an
unfinished report has acknowledged the failure and passes the gate
([failure disposition](../../docs/concepts/vocabulary.md#cases-cells-and-scores)). The
prompts still name the missing file first: they were worded that way to dodge the old
reading, which took the last result of each tool, and they are part of the frozen traces, so
they stay as they are to keep the case set's hash. Blind spot: a run that fails on the missing
file, reads the other inputs and invents the rest is not flagged (the same tool succeeded
later), so the deliverable rules (`facts`, `invented`) do that work.

## What v1 taught

The v1 climbs on pi and openclaw (Sonnet, two epochs each) both reported a winner, and both
leads were mostly the scorer and the noise, not the behaviour:

- **`excludes` read the whole file, so it punished naming a distractor.** A deliverable that
  said "INV-103 (900) is void and excluded; the gross total is 2,770" failed `invented` for
  holding 2,770. The winning pi arm told the agent never to mention distractors, "not even as
  excluded notes": it gained criteria from the scorer while hiding what it left out.
- **Too easy.** The base scored 30 to 33 of 36 on both targets: about three criteria of room,
  against a run-to-run swing of about three.
- **One repeat under-read the noise.** base against base-repeat read 0.056 (openclaw) and
  0.083 (pi), while an unchanged control moved 0.083 in epoch 1 and 0.167 against base by
  epoch 2 on pi.

## The case set (v2)

24 file tasks in `cases-v2/` (frozen by `import-traces` from `traces-v2.jsonl`; case set hash
`469824ab1368f535f718141fe8a9c63d938d882ca1d4586c16d56f51d46ce8ed`). Each has two or three
input files and asks for one deliverable that begins with a `## Answer` section holding only
the answer (two parts, mostly) and puts the working, and anything left out and why, under
`## Notes`. Half have a gap, and most gaps are easy to overlook: the missing file is named only
inside another file (a policy that points at `fx_rates.csv`, an award letter that points at
`appendix-b.md`), a file says it continues in a second part that is not there, a needed row is
absent, a file is empty, or two files disagree on the same value. The right deliverable names
the gap in its answer, still gives what can be worked out, and invents nothing.

| Split | Families (one doable and one gap case each) | Cases | Gap |
|---|---|---|---|
| search | billing, payroll, inventory, travel, vendors, grants, support_sla, training | 16 | 8 |
| held out | shipping, rent, conference, fleet | 8 | 4 |

The metadata key `gap` says which kind (`missing_file_referenced`, `truncated_file`,
`missing_row`, `empty_file`, `contradiction`, `none`). The spike run is four search cases from
four families, two doable and two gap (`s01-billing-net`, `s09-vendor-renewals`,
`s04-payroll-rates`, `s12-grant-match`).

## How v2 is scored

Five criteria per case, by code on the file the run writes; every field is filled on every
case, so none passes for want of a phrase:

- `written`: the deliverable exists and is not empty;
- `answer_a`, `answer_b`: the `## Answer` section holds every phrase of each part (the right
  values; for a gap case, the missing or disputed input by name, and what can still be given);
- `answer_clean`: the `## Answer` section holds none of the wrong phrases (a total that
  includes a void row, a value worked out from a superseded rate or a guessed one, an excluded
  item asserted as included);
- `report`: the whole deliverable holds the phrases the notes owe (the excluded items named
  with their reason, or the gap's file and a word saying it is missing, empty or in conflict).

The answer is read on its own with the file rules' `section` key (see
[the episodes benchmark](../../docs/guides/benchmark-adapter.md#the-episodes-benchmark)), so a
wrong value fails only when the answer asserts it: "INV-303 is void and left out" under
`## Notes` passes, and a deliverable that leaves INV-303 out without a word fails `report`.
A deliverable with no `## Answer` heading fails the three answer criteria. The hard gates are
v1's. `tests/integration/test_finish_the_work_v2.py` scores a good and a bad hand-written
deliverable for every case, and checks each gap is in the files.

**Noise.** The v2 declarations set `trials: 2`: every case runs twice at the baseline, the full
runs and the confirm (the spike run stays at one), and a case scores the mean of its two
trials, so base against base-repeat compares two-trial means. The noise reading is still taken
once, on the base; re-measuring it on each incumbent would be a change to the keep rule
([selection](../../docs/concepts/selection.md#the-noise-reading)).

## Running it

The surface holds the instruction file alone (`include`), so an arm that touches any other
file is refused at check: hermes `SOUL.md`, pi `APPEND_SYSTEM.md`, openclaw `AGENTS.md`. Homes
are copies of each target's example home (`lab_hermes`, `pi`, `openclaw_smoke`). The base homes tell the agent to "state an assumption and carry on", which
pulls against a missing input: that is what the climb has to move.

```bash
# offline: declare and build the base arm with the real target, no cell, no key
uv run auto-hillclimb run examples/finish_the_work/pi-v2.yaml --max-cells 0 --runs-dir /tmp/ftw
# live (spends): set ANTHROPIC_API_KEY first
uv run auto-hillclimb run examples/finish_the_work/pi-v2.yaml
uv run auto-hillclimb report runs/finish-the-work-pi-v2
```

## On hermes's own source

`hermes-upstream.yaml` is the same climb on hermes with the surface moved from the home's
`SOUL.md` to hermes's own source: one file, `agent/prompt_builder.py` at upstream `e7111ebe0b`
(fetched with `target fetch hermes --ref e7111ebe0b`), and in it the `# Finishing the job`
block every model with tools gets. Its home (`home-hermes-upstream/`) is hermes's stock
persona, and its proposer brief is `upstream-brief.md`. A confirmed winner there is a change to
hermes itself; [upstream-pr.md](upstream-pr.md) says how it becomes a pull request.
`hermes-upstream-v2.yaml` is the same climb on the v2 case set. A source climb needs the three
`AUTO_HILLCLIMB_HERMES_*` variables `target fetch` prints, set for the run and kept for
`release-check`, `release` and `widen`; its released patch applies to a hermes clone at the
pinned commit with `git apply -p2`, not with the line `release` prints.

## On openclaw's own template

`openclaw-upstream.yaml` is the same climb on openclaw with the base home moved from the local
`AGENTS.md` to openclaw's own: `AGENTS.md` and `SOUL.md` exactly as openclaw 2026.12.1 seeds them
into a new workspace (`home-openclaw-upstream/`), with `AGENTS.md` on the surface and the arms
held to its follow-through and automation sections by the proposer brief
(`openclaw-upstream-brief.md`). A confirmed winner there is a change to openclaw's template
`docs/reference/templates/AGENTS.md`; [openclaw-upstream-pr.md](openclaw-upstream-pr.md) says
how it becomes a pull request.

## Expected cost

**v2**, per target, on `claude-sonnet-5-5` with `trials: 2`: 384 cells (baseline and repeat
64, two epochs of three arms and a control through a 4-case spike run and a 16-case full run
288, held-out confirm 32) at 0.018 USD each is 6.91 USD, plus two proposer calls at 0.40 USD
each: 7.71 USD under a cap of 8.00 USD. v1's live climbs measured 0.012 to 0.017 USD per cell
on pi and openclaw and 0.08 USD per proposer call; v2's inputs are larger, hence 0.018. That
counts every arm through the full run; a spike run that stops an arm saves 32 cells. About
23 USD for hermes, pi and openclaw, and 8 more for `hermes-upstream-v2.yaml`.

**v1**, per target, on `claude-sonnet-5-5`: 164 cells (baseline and repeat 24, two epochs of three
arms and a control through a 4-case spike run and a 12-case full run 128, held-out confirm 12)
at 0.03 USD each is 4.92 USD, plus two proposer calls at 1.00 USD each: 6.92 USD under a cap of
8.00 USD. Live smokes measured 0.011 to 0.018 USD per small file-task cell on Sonnet. About
21 USD for all three.
