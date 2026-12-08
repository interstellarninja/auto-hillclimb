# Self-improvement session 1: what the climbs found about the loop, and what changed

8 December 2026. The first session that turned the loop on itself. The findings came from the
rules epoch on the private reference harness (a rules climb, its ACTIVE baseline climb and a
paired LAB run), from `first-build-findings.md`, and from the hermes and Terminal-Bench
calibrations. Spend: none. No model was called; every selection change is proved by replaying
saved ledgers.

## Triage

| # | Finding | Category | Evidence | Outcome |
|---|---|---|---|---|
| 1 | A cell that crashed before any model call is charged its full reservation | correctness (seen twice) | two LAB cells crashed in 0.4 s and 0.7 s with no tokens, USD 0.90 each; a Terminal-Bench cell whose image build timed out in staging; `first-build-findings.md` gap 2 | fixed in d47b643 |
| 2 | The A/A noise floor is \|Δ mean\|, which reads 0 while cases flip | correctness | the rules climb's base and base-repeat both scored 8 of 9 on pass^3, failing different cases | fixed in 5b509cb |
| 3 | A winner is kept on a one-case gain inside the true noise, and before the held-out set is read | correctness | the rules climb kept r1-a2 on +1 case of 9; held-out 0.75 against the base's 0.75 | fixed in 5b509cb and 9d754ea |
| 4 | One cell the judge could not mark fails the whole climb | correctness | the ACTIVE climb: 1 cell of 27 with no verdict twice, terminal `failed` | fixed in 45cdd98 |
| 5 | A guard benchmark whose loss disqualifies an arm | feature | the LAB pairing was run by hand: one climb arm lost 4 of 49 criteria against a floor of 3 | deferred (design below) |
| 6 | Take a defective case out of a frozen set | feature | held-out c03 failed on every run of every arm because its answer was in the card state | fixed in 888cea9 |
| 7 | Check that the mechanism binds before racing | feature | the hermes iteration-budget race on LAB: no run reached the budget (`hermes-iteration-budget-calibration.md`); on Terminal-Bench the check was made by hand | fixed in ad54a92 |
| 8 | One install path; LAB's readers were missing | friction | a LAB cell crashed: `openpyxl` not installed in a hand-built venv | fixed in 7af134c (the hook) and in the private adapter |
| 9 | Check the agent model's settings before the first scored cell | friction | a LAB cell crashed: the model refused `reasoning_effort` | fixed in 7af134c and in the private adapter |
| 10 | Resume auto mode when its driving agent dies | feature | none in these runs; auto mode is not built | deferred (design below) |

## What changed

- **A crashed cell is charged what it used.** A case that could not be staged costs nothing. A
  target that fails knowing its calls raises `TargetError(..., usage=rows)`, an empty tuple
  when it made none. Only a timeout or a failure with unknown usage is still charged its
  reservation.
- **The noise reading is case by case**: the mean, over the cases both baseline runs scored,
  of the difference between their case scores. With pass-or-fail cases it is the share of
  cases that flipped. It is never below the old reading, so no arm the old rule rejected can
  now win.
- **The held-out set confirms the winner.** A round's selection whose held-out score is not
  above the base's ends the climb reported with no winner, both scores in the reason.
- **Inconclusive cells.** A cell whose run ended and whose scoring raised is `inconclusive`:
  measured cost, no reward, left out of the score. An arm is crashed at a stage only past
  `max_inconclusive_share` of its cells (default 0.05).
- **Replay.** `auto-hillclimb replay <run_dir> ...` recomputes a recorded climb's decisions
  under the rule it was run with and under today's, at no spend; the recorded rule must
  reproduce the record.
- **`binds: {fact, min_share}`**: after the baseline, unless the base showed the fact on enough
  cells, the climb ends with no round run.
- **`quarantine: {case: reason}`**: the case is never staged, scored or shown; the climb runs
  on a new case set (`Climb.case_set_hash`); added mid-race it is refused as drift.
- **`Preflight`**: a target may check the built base once before any cell. The private adapter
  uses it to ask the harness, with no model call, whether its readers are installed and
  whether its model accepts the surface's settings.

## Replay results

Expected verdicts, written before the replay was run: the new rule rejects the rules climb's
r1-a2; the ACTIVE climb finishes with one inconclusive cell reported; the new floor on the
rules climb's A/A pair is at least one case of nine.

| Climb | Recorded (old rule) | New rule | Changed |
|---|---|---|---|
| rules climb | floor 0.0000; r1-a2 kept (+0.1111) | floor 0.2222 (2 of 9 cases differ: c01, c07); round 1 no winner; no winner | yes, as expected |
| ACTIVE baseline climb | failed: 1 cell of 27 crashed (no verdict) | reported, 1 inconclusive cell (c01 trial 0) listed | yes, as expected |
| LAB pairing, its two crashed attempts, and the rules climb's abandoned smoke | no noise reading; two failed at baseline; the smoke has no terminal | unchanged | no |
| first LAB race on the private reference harness, and its smoke | floor 0.0612 and 0.0000 (one case, one trial) | unchanged: with one case the two floors are equal | no |
| hermes and Terminal-Bench calibrations, smokes and probes (14 run directories) | no noise reading; one failed at baseline on a staging crash | unchanged: a staging crash is not inconclusive | no |
| `fake-climb` | r2-a1 | r2-a1 (held-out 1.0 against 0.0 confirms it) | no |

All 23 run directories replay under the recorded rule to the terminal on record. The rules
climb's r1-a2 would also have been refused by the held-out check alone (0.75 against 0.75).
Under the new rule its round 2 is scored against the base, since round 1 keeps nothing; its
arms were proposed from r1-a2, which the replay says.

The binding check, read against the saved hermes runs with `fact: budget_reached`: the LAB
calibration shows it on 0 of 1 base cells (the race would have stopped before any proposer
call), the Terminal-Bench probe at a budget of three on 4 of 4.

## Deferred, with a design

**5. A guard benchmark.** A climb names a second pairing, `guard: {target, benchmark, options,
case_ids, max_loss}`. At baseline the guard's base is scored twice and its own case-level floor
read. Each arm that reaches the full stage is also scored on the guard, once. An arm whose
guard score falls below the guard base's by more than the guard floor (or `max_loss`, if
declared) is ineligible, with a note, like a regressed group. The guard's cells go in
`cases.jsonl` under its own split, its hash is verified like the main benchmark's, and its
spend comes out of the same cap. It needs a second composed target and benchmark in the
machine. That is more than a session at zero spend can prove, since no recorded climb has a
guard to replay.

**10. Resume for auto mode.** The engine already resumes: a run is a replay, and an
interrupted climb and an uninterrupted one write the same ledger. What auto mode lacks is a
record of where its driver was between climbs: which epoch step, which climb directory, which
owner picks were open. The design is a small `epoch.json` beside the run directories, written
atomically after each step (declared, climbing, climbed, reported) with the step's input. A
new driver reads it and either re-runs the same `auto-hillclimb run` (safe: the climb resumes)
or moves to the next step. Deferred until auto mode exists, so the state has a reader.
