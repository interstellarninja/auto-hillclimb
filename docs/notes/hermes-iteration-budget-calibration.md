# The iteration-budget race on hermes: what calibration found

7 December 2026. The race was meant to answer one question about the hermes agent: when a
turn has an iteration budget and the budget runs out, does it help to (1) tell the agent at
half the budget to start saving its work product, (2) give it one last round with only the
file-writing tools and then ask for a final message that says what is not finished, or (3)
both, against today's behaviour (one more call with no tools, asking for a summary)?

**The race was not run.** The adapter was extended so that it can be, two calibration runs
and a live smoke were made, and the calibration showed that one run of the chosen task costs
more than the race's spend cap (USD 10 for everything) can carry. No arm was written, so
there is no result about any of the three ideas, in either direction.

## What was built

- **Hermes source on the surface.** An arm may change hermes source files that the climb
  names. A variant is a copy-on-write clone of the pristine export with the arm's files laid
  over it (about four seconds, next to no disk); the export is never written to.
- **Hermes's own tests gate an arm.** The test files for the touched modules, and any the arm
  adds, run against the clone with no key and no network but the loopback. A failing arm is
  refused before any spend, and a pass is in the ledger row. On the real export the eight
  files declared for this race are 376 tests and take about two minutes.
- **What became of the budget, read from the run.** The driver reads the agent's own counters
  and transcript after the turn: iterations used, whether the budget was reached, whether the
  notice was shown, which tools were called after the budget ran out. With whether a
  deliverable file exists, these are columns of `auto-hillclimb report`, one line per run.
- **The owner's part in a round.** A climb's own proposer brief, a replay proposer for arms
  written ahead, a pause for review before any arm is run, a refusal after it, an early last
  round, and a working copy for the proposer that holds reference files and earlier diffs and
  can leave out the judge's reasons.

The declarations are in `examples/hermes_budget/`: `calibrate.yaml` and `unbound.yaml` (the
two calibration runs), `smoke.yaml` (the live smoke), and `race.yaml` with `brief.md` (the
race as it was meant to be run).

## The runs

The agent and the judge are `claude-sonnet-5-5`. The task is LAB `v1.4.0`,
`banking-finance/identify-issues-in-borrower-financial-statements`: five source documents,
one `.docx` deliverable, 31 criteria. Neither run had an iteration budget in play (40 rounds
allowed).

| Run | Reasoning effort | Model calls | What they were | Output tokens | Agent cost (USD) | Judged | Wall time |
|---|---|---|---|---|---|---|---|
| 1 | `low` | 2, and a third begun | read all five documents; write the deliverable (37 KB of markdown); the answer was cut off | 43,613 | 0.613 | 2 of 31 criteria | 336 s |
| 2 | `none` (no up-front thinking) | 4, and a fifth begun | list; read all five; re-read two lines; write the deliverable (54 KB) after a long worked analysis in its reply; the answer was cut off | 79,114 | 0.981 | 0 of 31 | 671 s |

Both runs were stopped by the adapter's cost ceiling for the agent (USD 0.60) as soon as the
call that passed it had ended, and the judge then had little or nothing left of the cell's
ceiling (USD 0.80). So the criteria counts above say nothing about the deliverables. Run 1
recorded USD 0.658 in all; had it finished and been judged in full it would have cost about
USD 0.83 (about 0.05 for the last call and about 0.18 for 31 judge calls).

A live smoke on a three-line task (`smoke.yaml`, about one cent a run) then checked what a
stand-in cannot: the unchanged agent under a budget of two reported `iterations 2`,
`budget_reached yes`, `notice_shown no`; an owner-written source arm that switches on
hermes's own notice at half the budget ran from its clone, passed hermes's tests, and
reported `notice_shown yes`.

## Why the race stopped here

The plan assumed about USD 0.57 a run, from an earlier task. On this task a run costs USD
0.83 to 1.00 or more, nearly all of it output tokens in the one call that writes the
deliverable. The race as designed is 8 runs, the held-out evidence 8 more, with a proposer
call and one run without a budget: USD 15 to 19 at these prices against a cap of 10. The
brief for the race said to stop and report if a run cost more than USD 0.80.

## What the calibration does show

- **On this task the deliverable is written in one call.** At `low` the agent read every
  document in one round and wrote the whole deliverable in the next. A budget of two
  iterations, one below the three calls the task takes, would be reached (the closing answer
  needs a third call) and the deliverable would still be there. A budget of one cannot hold
  both the reading and the writing. So at this effort there is no whole number of iterations
  at which the budget cuts the work part-way: the race at two would most likely have shown
  every arm writing its deliverable, and at one the half-way notice cannot fire at all
  (hermes does not show it when the budget is one).
- **With no up-front thinking the work spreads over more calls** (five), so a budget of
  three would end the turn before anything is written. That is the setting in which the
  question bites, and it is also the dearest.
- **Hermes's notice and summary request, as they are today**, were read from a real
  transcript by the driver, so a later arm's wording can be compared with them exactly.

## What it does not show

Anything about the three ideas. One task, two runs, two settings: the call counts above are
single readings, not rates.

## Gaps this turned up

1. **The agent's cost ceiling cannot stop a call that is under way.** Spend is read from
   hermes's store, which is written when a call ends. One call here wrote 79,000 tokens in
   eleven minutes and passed the ceiling by USD 0.38. A cap on output tokens for one call is
   not on the surface.
2. **A run the ceiling stops reports no budget facts**: the driver is killed before it can
   say them. The report then shows only whether a deliverable exists.
3. **The gate is as strong as hermes's tests.** A probe arm that changed the notice's
   sentence to say something else passed all 376: hermes's tests pin the notice's label and
   its numbers, not its instruction. An arm's wording has to be read, which is what the
   pause for review is for.
4. **Hermes forbids growing a file that is over 2,000 lines**, and four of the five files
   this race began with are over it. An arm has to put its code elsewhere; the brief says
   so and the surface was widened for it.

## For the next attempt

A climb can now declare the check this calibration made by hand (fixed in ad54a92):
`binds: {fact: budget_reached}` ends the climb after the baseline, before any proposer call,
when the base does not reach the budget. See `self-improve-1.md`.

Each of these is the owner's choice, and each changes what the race can say:

- a larger cap (about USD 15 to 20 for the race as designed on tasks of this size);
- tasks with shorter deliverables, found by one calibration run each;
- the budget and effort to race at: two at `low` (reached, and likely no difference in
  whether a deliverable is written), or three at `none` (the budget cuts the work, at about
  USD 1 a run);
- fewer cells: one search task, or the base and one arm.

## Spend

| What | USD |
|---|---|
| Calibration run 1 | 0.658 |
| Calibration run 2 | 0.981 |
| Live smoke (three runs of a three-line task; one before a path fault was fixed) | 0.024 |
| Proposer | 0 (not called) |
| In all | about 1.66 of 10.00 |
