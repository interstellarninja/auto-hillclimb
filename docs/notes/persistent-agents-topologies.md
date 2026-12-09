# Improvement topologies for a loop that never stops: findings

9 December 2026. A read of an industry white paper on persistent agents (agents that pursue a
goal across many runs, stay on, and improve from their own traces), mapped onto this loop. The
question was which **improvement topologies**, the shapes in which a harness gets improved,
the loop should add after the race. No code was changed. Every new name below is PROPOSED.

The paper was read in full. Three things it does not say, which matter below: how failures are
clustered (it says they are, not how); who approves a proposed metric or a proposed fix, or how
a metric is checked before it is trusted; and how a schedule or trigger is cancelled (its kill
switch stops runs in flight and queued, not future triggers). Its five policies for a message
that arrives mid-run (reject, enqueue, interrupt, rollback, steer) appear only in a figure; the
text explains two.

## Verdict

The loop already holds most of the paper's improvement machinery inside one climb: routing,
slices, levers, late outcomes, a trace importer, facts read from the trace, hard gates. What it
lacks is the shape **between** climbs: failures captured as cases for the next climb, the base
checked for drift, and a standing cap and stop for climbs that start on a trigger. Build those
first; they are small and they reuse what is there. Reject the parts that let the system write
the check it is scored by.

## Ranked: leverage per unit of work

| # | Add | Leverage | Work | Answers |
|---|---|---|---|---|
| 1 | Hash the base's surface content; refuse a resume or a comparison across a drifted base | high (a wrong comparison today) | small | Q4 |
| 2 | Capture: a reviewed failure becomes a frozen case in the next climb's set | high | small | Q7 |
| 3 | Trajectory facts every adapter reports, read by gates and thresholds | high | medium (per adapter) | Q6 |
| 4 | Slot per slice: the proposer's slots each aim at one failure slice | medium | small | Q1 |
| 5 | Arm-level late outcomes, read at promotion, never by selection | medium | small | Q3 |
| 6 | A standing cap and a halt flag across climbs, for climbs started on a trigger | medium now, high with auto mode | small to medium | Q5 |
| 7 | Goal to check: a check proposed from a plain goal, frozen only after an audit | high, but risky | large | Q2 |

### 1. The base's content is not in its fingerprint (correctness; Q4)

**Has:** each arm's fingerprint hashes its parent and its changed files
(`core/types.py`, `arm_fingerprint`). `climb.json` is hashed and a changed declaration is
refused on resume.

**Missing:** the base arm's fingerprint is `arm_fingerprint(None, ())` (`engine/machine.py`),
the same constant for every base. If a skill file, a memory file or any other surface file
changes in the target between a climb's start and its resume, or between two climbs, nothing
records it: resumed cells of the base and new cells of an arm are compared as if one base ran.
This is the paper's "behaviour changes with no code change" in its sharpest form, and it is a
loop bug, not a design gap.

**Add:**
- the base fingerprint becomes a hash of the surface files as the snapshot holds them;
- resume refuses a run directory whose base hash no longer matches (as a changed declaration is
  refused today);
- `priors` shows each climb's base hash, so two climbs on different bases are never read as one
  line.

**Drift as an arm.** When the drift is deliberate (a skill was edited, a consolidation job
rewrote memory), race it: the pinned old base is the control, the drifted content is one arm,
under the same noise reading. This needs no new code once the base is hashed: declare the
drifted files as a candidate. PROPOSED name for the shape: **drift check**.

**Re-baseline:** drift means a new climb, with its own base repeat and its own noise reading.
The noise floor is measured once on the base today and reused for every later incumbent (an
open finding from the docs pass); a drifted base makes that worse, not different.

### 2. Capture: failures become cases between climbs (Q7)

**Has:** inside a climb, every failure is already a frozen case: it came from the case set.
Failures are routed (`harness`, `context`, `case_defect`, `train`) and queued per run
directory; `train` cells are exported as rollouts. `import-traces` turns a deployed agent's
traces with outcomes into a frozen case set, with `provenance` and `split` roles, and the
`episodes` benchmark scores such a set by code.

**Missing:** the rule "every failure becomes a regression case" is not carried out across
climbs. Three gaps:
- a failure seen outside the case set (a live check, a carry-over model, a deployed agent) has
  no path into the next climb except a hand-written traces file;
- the rollout export writes the prompt as chat messages, while the importer wants a string, so
  a climb's own failed cells do not feed the importer as they are;
- a case a winner fixed is not kept as a guard in later climbs on another case set.

**Add:** `auto-hillclimb capture <run_dir> <out>` (PROPOSED), writing the importer's line shape
from chosen cells, with the source run, the failed criteria and `provenance: recorded`. A person
reviews the lines; `import-traces` freezes them; the next climb declares the grown set. The case
set never changes inside a climb, so the frozen surface holds. A captured case needs a check:
from the benchmark the cell came from when it has one, else a `target` for `episodes`, else it
stays queued.

PROPOSED topology: **ratchet**, a sequence of climbs in which the case set only grows (reviewed
captures in, nothing out except by quarantine) and each winner is the next base.

```
climb n ──▶ failures (routed harness, plus live and carry-over misses)
   │              │ capture ──▶ person reviews ──▶ import-traces (frozen, hashed)
   ▼              ▼
winner ──▶ base of climb n+1, on case set n + captured
```

### 3. Trajectory facts (Q6)

**Has:** `RunOutcome.facts` and `CaseResult.facts` carry counts and yes-or-no facts the target
reads from its trace; `binds` reads a fact; thresholds read `fact:<name>`; per-case hard gates
refuse an arm with one unsafe cell; levers can be keyed `fact:<name>=<value>`. So a trajectory
check can be expressed today, if the adapter reports the fact.

**Missing:** a stock set every adapter reports the same way, so a climb can declare a gate
without writing adapter code. The paper's failure list gives the set:
- `repeated_tool_calls`: the most times one tool was called with the same arguments;
- `tool_errors_unrecovered`: tool errors after which the run ended without a successful call of
  that tool;
- `claimed_done_after_error` (the silent failure): the final reply claims completion while the
  last call of some tool failed;
- `steps`, `model_calls`, `wall_seconds`, already partly recorded per cell.

**Add:** the names and their definitions in the vocabulary, computed by a shared helper over the
trace (`adapters/common/trace.py` writes one already), adopted adapter by adapter. A climb then
declares, for example, a hard threshold on `fact:claimed_done_after_error`. Selection is
unchanged.

### 4. Slot per slice (Q1)

**Has:** the proposer is not blind. It sees only harness-routed failures, `feedback/slices.md`
groups them by declared metadata keys with their levers, and `priors` lists what earlier climbs
tried.

**Missing:** the proposer decides alone how its slots spread over the slices; nothing asks for
one arm per slice, so three arms can chase the largest family. Clustering is by declared keys
only, never by the content of the failed runs.

**Add:** `slots_from: slices` (PROPOSED): slot `a1` is briefed on the largest slice, `a2` the
next, and so on; the comparison stays a race. Clustering by content (a model reading failed
traces) waits until the classifier hook is metered by the spend gate (an open finding); until
then, declared keys and fact values are the clusters.

When slices pull in different directions, this leads to the planned **frontier** topology
(keep every arm that is best on some slice), already described in
[topologies](../concepts/topologies.md#frontier-planned).

### 5. Late outcomes at promotion (Q3)

**Has:** `outcome` attaches a late reward to a recorded cell, in `outcomes.jsonl`; the report
shows it beside the cell's reward; the ledger is never rewritten.

**Missing:** the late outcomes that matter for a harness are per arm, not per cell: the
winner's change was merged, reverted, or regressed in use. And nothing reads outcomes when a
winner is promoted.

**Add:** an outcome keyed by arm (`--arm` with no case), and a promotion check that reports
them: a reverted winner, or a deployed-use outcome below the climb's held-out score beyond the
noise, blocks the next promotion from that lineage until a person clears it. Outcomes never
change a recorded verdict: selection reads the frozen run, promotion reads the world.

### 6. Climbs on a trigger (Q5)

**Has:** a hard cap per climb, reserve and settle at one choke point, a per-stage cap, resume
from the ledger (the resume key is arm, case, trial), and workflow mode. Interactive and auto
modes are not built.

**Missing, for a climb that a schedule or an event starts:**
- **a standing cap:** a spend window over every climb under a runs root (USD per day or per
  week), checked before a climb is declared, so many small climbs cannot add up past what a
  person approved;
- **stopping future triggers:** a halt flag in the runs root (`auto-hillclimb halt <runs_root>`,
  PROPOSED) that every trigger checks before it declares a climb, and that only a person clears;
  stopping the current climb alone does not stop the next one;
- **one climb per target at a time:** a lock, so a trigger does not start a second climb on a
  base the first is about to replace;
- **the named gates**, written into auto mode: the issue pick, anything public (a push, a pull
  request, a post), and promotion each wait for a person; a trigger can start a climb, never
  pass a gate.

**The scheduler itself is not ours:** cron, a CI schedule or a queue starts `run`; the loop
supplies the cap, the halt flag, the lock and resume.

PROPOSED topology: **watch**, a ratchet whose next climb starts when enough new captured
failures are waiting (a count, not a clock), within the standing cap.

For interactive mode, the paper's mid-run message policies map onto a climb with one change:
a cell is never altered once started, because every arm must run the same case the same way.
Enqueue (apply at the next round) is the default; interrupt means stop after the cells in
flight; reject is for a message that would change the frozen surface. Rollback and steer within
a cell are rejected.

### 7. Goal to check (Q2)

**Has:** thresholds and `goal: beat_base | reach_thresholds | both`, declared up front; the
verifier class adds a margin to the keep rule; the frozen surface keeps every check out of the
proposer's working copy, and its hash is checked before every stage.

**The paper's step:** a plain-English goal, a proposed metric, runs that met it compared with
runs that missed it. It does not say how the metric is checked.

**Lean:** build only the audit, not the self-trust. A check proposed from a goal is an input to
a climb, never an output of one:
- it is written in a separate session from any arm, by a proposer with no surface files;
- it must fail on some runs the base made and pass on others (a check that cannot fail on the
  base cannot select anything; the open "base shows misses" idea is the same test);
- a mutant run (a known-bad answer) must fail it;
- a judge check is calibrated on hand labels before it is used and declared with its verifier
  class;
- a person approves it, then it is hashed into the frozen surface like any other check.

This is the largest item and the one with the reward-hacking risk; it comes after 1 to 6.

## Rejected, and why

- **The system rewriting its own checks or case set during a climb.** It breaks the frozen
  surface, the one guarantee every verdict rests on. Growth happens between climbs, reviewed.
- **Scoring live traces online inside the loop.** Online scoring belongs to the deployment; the
  loop's bridge to it is `import-traces` and `outcome`.
- **A consolidation job that rewrites the proposer's memory unattended.** `priors` is the
  read-only form. A lesson enters a later climb's brief only from an arm kept beyond the noise,
  and the planned `reflect` state stays planned until a climb shows it would have helped.
- **Self-scheduling.** A climb that sets its own next start can run up spend overnight; the
  trigger is outside the loop and the halt flag outranks it.
- **Identity, gateways, registries, channels, multiple users.** Deployment concerns, not an
  improvement loop's.
- **Opening pull requests from a trigger.** Anything public is a named gate.

## Gaps to close next

- [ahc] correctness: the base fingerprint is a constant, so a resume or a comparison across a
  drifted base goes unseen (item 1). Under the self-improvement trigger, a correctness finding
  means a fix session is due. Fixed in 0467310.
- [ahc] feature: no capture path from a failure outside the case set into the next climb; the
  rollout export's prompt shape does not match the importer's (item 2). Fixed in bc64b27.
- [ahc] feature: no stock trajectory facts (item 3, fixed in 0d22cde); no slot-per-slice brief
  (item 4, fixed in 15c1c44); no arm-level outcome (item 5, fixed in d241ceb); no standing cap,
  halt flag or lock (item 6, fixed in 5bc0f61).
- [ahc] correctness: the noise floor is measured once on the base and reused for every later
  incumbent (item 1, "Re-baseline"). Each selection now says which arm the reading belongs to
  and gives the round's control against the incumbent beside it; fixed (reported, not read by
  selection) in 23b8632.
- Item 7 (goal to check) is open, by the owner's scope for round 4.

## PROPOSED names

drift check, capture (command), ratchet, `repeated_tool_calls`, `tool_errors_unrecovered`,
`claimed_done_after_error`, `slots_from: slices`, halt (command), watch.
