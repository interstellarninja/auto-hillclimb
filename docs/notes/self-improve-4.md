# Self-improvement session 4: eight correctness fixes, then the shape between climbs

9 December 2026. The owner's order: first the correctness bugs found while writing the docs
and the base-drift bug from the [topologies findings](persistent-agents-topologies.md), each
with a test watched failing on the old code; then items 2 to 6 of those findings, each as
small as the evidence supports. Item 7 (goal to check) was out of scope. Spend: USD 0. No
model was called; every proof ran on fakes or by replaying saved run directories.

## What was built

| Item | Commit | Kind |
|---|---|---|
| A failed run on a model with no price is recorded at its reservation, not raised out of the runner (`UnpricedModel`) | 9ad66c1 | correctness |
| The `claude_code` proposer refuses a call capped at 0 USD | 8ac8696 | correctness |
| `train` routing needs `min_cells` scored cells, as `case_defect` does | 59d3c59 | correctness |
| A stopped or failed climb names a `leader_id`, never a `winner_id` | 9b07654 | correctness |
| Each selection says which arm the noise reading belongs to (`noise_measured_on`, `incumbent_noise`) | 23b8632 | correctness (reported, not read) |
| Classifier calls reserve and settle through the spend gate (`Classification`, `classifications`) | 0d3fa44 | correctness |
| A call in flight when a process died is charged on resume (`reservations.jsonl`) | a35c8fc | correctness |
| The base arm's fingerprint is its surface content; a resume on a drifted base is refused (`base_hash`) | 0467310 | correctness |
| A hermes variant home that says too much is `refused`, not `crashed` | e24ae41 | correctness (docs pass) |
| The LAB factory refuses a benchmark option it does not read | 032750c | friction (docs pass) |
| `capture`, and `import-traces` reading the rollout export as it is; the ratchet documented | bc64b27 | feature (item 2) |
| Stock trajectory facts from a run's trace (`trajectory_facts`), adopted by `fake` and `hermes` | 0d22cde | feature (item 3) |
| `slots_from: slices` | 15c1c44 | feature (item 4) |
| Arm-level late outcomes and the `promotion` check | d241ceb | feature (item 5) |
| A halt flag, a spend window and one climb per target under a runs folder | 5bc0f61 | feature (item 6) |

Every name below is PROPOSED.

### The correctness fixes

- **Unpriced model.** `pricing_for` raised a bare `KeyError`; pricing a `TargetError`'s usage
  happened inside the runner's error handler, so the error left the runner, the cell had no
  row and its reservation was released. The meter now raises `UnpricedModel` (a `KeyError`);
  the runner records the cell `crashed`, charged its reservation, with the model named. A run
  that ended and whose usage is unpriced stays `inconclusive` at its reservation, as the docs
  said.
- **Proposer cap of zero.** With neither `proposer_options.max_budget_usd` nor
  `budget.proposer_estimate_usd`, every call got `--max-budget-usd 0.00`. The factory refuses
  the climb.
- **`min_cells` and `train`.** The rule written in `core/routing.py` and on
  `FailureRouting.min_cells` said neither `case_defect` nor `train` is called on fewer cells;
  the code skipped the floor for `train`. Treated as a correctness fix, since the code
  disagreed with the declared rule.
- **Leader, not winner.** A climb the cap stopped after a kept round wrote that arm as
  `winner_id`, though the held-out set never confirmed it. It is now `Terminal.leader_id`; only
  a `reported` climb names a winner. Replay's current rule reads an old stopped or failed
  `winner_id` as the leader; the recorded rule reproduces the record unchanged.
- **Whose noise reading.** The least invasive honest fix: selection still reads the base's
  reading, and every selection whose incumbent is not the base says so in its reason
  (`noise_measured_on`), with the round's control (an unchanged rerun of the incumbent the
  round paid for anyway) against the incumbent, case by case, beside it (`incumbent_noise`).
  Using that reading in the keep rule would change selection, and waits for replays that show
  which climbs it would move.
- **Classifier spend.** A classifier may return `Classification` (route, usage, cost). Every
  call goes through `Runner.classify` under `(classifier, <stage>-<round>:<case>, 0)`, rated at
  `budget.classifier_estimate_usd` until measured, recorded in `state.json`
  (`classifications`), restored on resume and never asked again. The fake classifier takes
  `cost_usd` to prove it at no spend.
- **Spend in flight.** The runner journals every call that may spend in `reservations.jsonl`:
  `open` before the target, proposer or classifier is called, `close` once its cost is
  recorded. A resume marks every entry still open `lost` and charges its reservation, on that
  and every later resume; the report shows it as lost in flight. A cell is opened only after
  it is staged, so a sibling cancelled before it called the target is not charged.
- **Base hash.** `surface_hash` hashes the files the surface's globs take in. A new climb
  records it as `base_hash` and uses it as the base arm's fingerprint, so every arm's
  fingerprint chains from the content it was proposed against. A resume whose surface hashes
  otherwise raises `ClimbDrift` before anything runs. A run directory without `base_hash`
  keeps the old constant and is not checked. `priors` shows each climb's base hash.

### The features

- **Capture (item 2).** `auto-hillclimb capture <run_dir> <out.jsonl> [--cell ARM:CASE:TRIAL]`
  writes the trace importer's line shape (`provenance: recorded`, `source_run`, `source_case`,
  `source_arm`, `source_trial`, `failed_criteria`, the case's `target` when it has one); with no
  cell named, every scored cell below one. `import-traces` now also reads chat-message prompts
  and completions and a rollout record's `reward` and `info`, so `queues/train-rollouts.jsonl`
  imports as it is, each cell named `<climb>.<case>.<arm>.<trial>`; lines it read before keep
  their hash. The **ratchet** is a documented sequence of climbs; no engine code.
- **Trajectory facts (item 3).** `adapters/common/trace.py` gains `read_trace` and
  `trajectory_facts`: `steps`, `repeated_tool_calls`, `tool_errors_unrecovered`,
  `claimed_done_after_error`, `model_calls`. The fake target writes a trace with
  `target_options: {trace: true}` and a `tool_error` fault makes the silent failure; hermes adds
  the facts from its own trace. A climb declares `{metric: fact:claimed_done_after_error, op:
  "<=", value: 0, hard: true}` with no adapter code. The Terminal-Bench adapter is a benchmark,
  not a target, and writes no agent trace of its own: not adopted.
- **Slot per slice (item 4).** `failure_routing.slots_from: slices` writes `feedback/slots.md`:
  `a1` the largest slice, `a2` the next, a slot past the last slice free. Climbs that declare
  no `slots_from` keep their fingerprint.
- **Arm outcomes (item 5).** `outcome --arm A` with no `--case`/`--trial` records what became
  of an arm (`--reverted`, `--clears`). `auto-hillclimb promotion <run_dir>
  [<earlier_run_dir> ...]` reads the arm-level outcomes of the winner's lineage and exits 5
  when a reverted arm, or a late reward below the winner's held-out score beyond the noise,
  blocks it, until a later `--clears`. No recorded verdict reads an outcome.
- **Climbs on a trigger (item 6).** `auto-hillclimb halt <runs_root> --reason R | --clear`,
  `auto-hillclimb window <runs_root> --usd X --days D`, and `locks/<key>.lock` held by every
  `run` for its target and surface. The halt and the window are read before a new climb is
  declared, so a refusal writes nothing. No scheduler.

## Tests watched failing on the old code

| Fix | Test | Failure on the old code |
|---|---|---|
| unpriced model | `test_runner.py::...failed_run_on_an_unpriced_model...` | `KeyError: no price for model 'unpriced-model'` out of the runner |
| proposer cap | `test_claude_code_proposer.py::TestClaudeCodeBudget::...no_cap_and_no_estimate...` | no refusal; a $0 cap |
| `min_cells` | `test_routing.py::...below_min_cells...then_not_train` | routed `train` on 3 cells |
| leader | `test_machine.py::...cap_that_runs_out_after_a_kept_round...` and `...in_the_held_out_set...` | `winner_id='r1-a1'` (and `'r2-a1'`) on a stopped climb |
| noise | `test_race.py::TestRaceNoiseOfTheIncumbent` (2) | no record of where the reading was measured |
| classifier | `test_failure_routing.py::TestClassifierSpend` (3), run against the old source | the old port had no cost channel; nothing charged |
| in flight | `test_workflow.py::...killed_climb...`, `...counted_once` | the killed cell's spend not counted (6 cells ran under the cap, not 5) |
| base hash | `test_machine.py::...surface_file_changed_after_start...` | `DID NOT RAISE ClimbDrift` |
| hermes refusal | `test_hermes_target.py::...says_more_than_a_variant_may...` (12 cases) | `TargetError`, not `ArmRefused` |
| LAB options | `test_lab_adapter.py::TestLabFactory` | a misspelt `held_ot` accepted |

## Replay, against the verdicts written before running

25 saved run directories: 17 earlier climbs of this repository and 8 from two epochs of the
private reference harness (copied to a scratch folder, never written). Before any change, all
25 replays reproduced their record.

| Change | Expected, written before | Result |
|---|---|---|
| `min_cells` on `train` | no routing changes: every recorded `train` case has 5 cells, at or above the default 4 | as expected: `route` output identical on all 25 |
| leader, not winner | no verdict changes: no recorded climb stopped or failed with an incumbent | as expected: all 25 replays identical |
| noise belongs to the base | every terminal unchanged; the reason of fake-climb's round 2 (against r1-a1) gains the note with the control's reading 0.0000 under both rules; the private rules climb's round 2 (against r1-a2) gains the note under the recorded rule only, since the current rule keeps no arm in round 1 | as expected; the rules climb's round 2 ran no scored control, so no reading is given beside the note |
| base hash, classifier records, journal | every directory loads and replays unchanged; `priors` says "base not hashed" for each | as expected |
| final, after every commit | all 25 reproduce their record; the only replay differences from the first run are the two round reasons above; the two climbs whose verdict already changed under the current rule (from earlier rounds) still do, and no other | as expected |

No change in this session altered a recorded verdict. One older run directory of this
repository (`fake-climb`) no longer matches its own declaration fingerprint, on `main` as on
this branch: it was declared before a field was added. Replay does not read the fingerprint;
a resume of it would be refused as drifted.

## Deferred, and why

- **Using the incumbent's own noise reading in the keep rule.** It changes selection; it needs
  a replay showing which climbs it moves, and a repeat of the incumbent where a round runs no
  control.
- **The stock proposer prompt assumes document tasks marked by a judge.** A prompt change is an
  arm to race, not an edit made blind; climbs on other tasks already pass `prompt_path`.
- **`--review` pauses again on resume** when given again; the guide says to run without it to
  continue. Recording that a round was reviewed is a state change for a small gain.
- **Lineage across climbs by hash.** `promotion` reads earlier climbs the person names;
  following `base_hash` back to the climb whose winner it is would find them unasked.
- **Trajectory facts in the Terminal-Bench adapter.** It is a benchmark; its agent is a target
  (hermes), which reports them already.
- **An unpriced judge** is charged its reservation and left `inconclusive`, as before; a judge
  on a model the table lacks should report its cost.

## PROPOSED names

1. `UnpricedModel` (error)
2. `Terminal.leader_id`
3. `Selection.noise_measured_on`, `Selection.incumbent_noise`
4. `Classification`, `ClassificationRecord`, `ClimbState.classifications`, `budget.classifier_estimate_usd`, the reservation key `(classifier, <stage>-<round>:<case>, 0)`
5. `reservations.jsonl`, `ReservationEntry` with events `open`, `close`, `lost`; "lost in flight" in the report
6. `ClimbState.base_hash`, `surface_hash`; drift check (shape)
7. `auto-hillclimb capture`, `--cell ARM:CASE:TRIAL`; the line metadata `source_run`, `source_case`, `source_arm`, `source_trial`, `failed_criteria`; ratchet (topology)
8. `steps`, `repeated_tool_calls`, `tool_errors_unrecovered`, `claimed_done_after_error`, `model_calls`; `read_trace`, `trajectory_facts`; fake `target_options.trace`, fault kind `tool_error`
9. `failure_routing.slots_from: slices`, `feedback/slots.md`, slot aim
10. `LateOutcome` arm level (`case_id`, `trial` null), `reverted`, `clears`; `auto-hillclimb promotion`, exit 5 when blocked
11. `auto-hillclimb halt` (`--reason`, `--clear`), `HALT`; `auto-hillclimb window` (`--usd`, `--days`), `spend-window.json`; `locks/<key>.lock`; watch (topology)
12. fake classifier `classifier_options.cost_usd`
