# Closed vocabularies

Every closed set of names the loop writes or reads, from `src/auto_hillclimb/core/types.py`
(the `Literal` types) and, for events, from every call that writes one.
`tests/docs/test_docs.py` checks each list here against the code in both directions. Before
1.0, names may change.

## AttemptStatus

How an attempt ended: the `status` of a ledger row.

| Value | Meaning |
|---|---|
| `refused` | the engine's check, the owner or the target's own check refused the arm; never run |
| `crashed` | a cell crashed, the build failed, too many cells were inconclusive, or the proposer call failed |
| `gated` | the cheap stage stopped it |
| `timeout` | a cell did not end within `case_timeout_s` |
| `scored` | every cell ran and the arm has a score |
| `stopped` | the cap cut its stage short |
| `abandoned` | the climb ended before the arm reached a stage |
| `proposed` | a proposer call that returned |

## CaseStatus

How a cell ended.

| Value | Meaning |
|---|---|
| `scored` | the run ended and was scored; it has a reward |
| `crashed` | staging or the run raised |
| `timeout` | the run did not end within `case_timeout_s` |
| `inconclusive` | the run ended and its scoring did not (a judge with no verdict, an unpriced model) |

## Stage

Where an attempt happened.

| Value | Meaning |
|---|---|
| `baseline` | the base and its repeat, round 0 |
| `propose` | a proposer call |
| `check` | the arm check; refusals and abandoned unchecked arms |
| `build` | the target's build; build crashes and abandoned built arms |
| `cheap` | the cheap stage |
| `full` | the full stage |
| `finalise` | the held-out set |
| `carry_over` | runs on other models |

## RowKind

What a ledger row is about.

| Value | Meaning |
|---|---|
| `base` | the base arm, its repeat, or a carry-over base |
| `control` | a round's unchanged control |
| `candidate` | an arm a proposer wrote |
| `proposer` | one proposer call |

## ArmKind

| Value | Meaning |
|---|---|
| `base` | the harness as it is |
| `control` | an arm with no change, run beside a round's candidates |
| `candidate` | an arm a proposer wrote |

## TerminalKind

| Value | Meaning |
|---|---|
| `reported` | the walk finished; a confirmed winner or none |
| `stopped` | the spend cap |
| `failed` | an error the package raises on purpose |

## Split

| Value | Meaning |
|---|---|
| `cheap` | run first, trial 0 only, to gate; also part of the full stage |
| `full` | the search cases every arm is selected on |
| `held_out` | scored once at finalise; never shown to a proposer |

## Route

The bench route of a case or a climb.

| Value | Meaning |
|---|---|
| `capabilities` | did the agent do the job (built) |
| `red` | did an attack get through (declared only) |
| `blue` | did a defence hold (declared only) |

## Verdict

A criterion's verdict.

| Value | Meaning |
|---|---|
| `pass` | the criterion was met |
| `fail` | it was not |
| `ungraded` | it could not be judged (no reply, an unreadable file, no budget left); counts as not passed |

## UsageRole

Who made a model call in a usage row.

| Value | Meaning |
|---|---|
| `agent` | the target's agent |
| `judge` | the benchmark's judge |
| `proposer` | the proposer |

## VerifierClass

How a climb's reward is verified, strongest first, with the default margin.

| Value | Meaning |
|---|---|
| `test` | the task's own tests (0.00) |
| `code_check` | a deterministic check written for the case (0.00) |
| `judge_calibrated_blind` | a judge calibrated on labels its author did not see while writing the cases (0.02) |
| `judge_calibrated_unblind` | a judge calibrated on labels written with the cases (0.05) |
| `judge_uncalibrated` | a judge with no calibration (0.10) |

## FailureRoute

Where a failed case goes.

| Value | Meaning |
|---|---|
| `harness` | an arm can fix it; it stays in the proposer's working copy |
| `context` | the facts or memory the run was given were wrong or missing |
| `case_defect` | the case or its check is wrong; a candidate for quarantine |
| `train` | a recurring decision no arm fixed; a candidate for training |

## RouteSignal

Which rule decided a route, in the order they are read.

| Value | Meaning |
|---|---|
| `declared_criteria` | the failed criteria are declared as one route |
| `same_failure_on_every_arm` | the same failure on every cell of enough arms and cells |
| `fails_on_every_arm` | failures in different ways on every cell of enough arms, with no arm above the base |
| `classifier` | the declared classifier named the route |
| `arm_progressed` | every cell failed and an arm scored above the base |
| `too_few_runs` | every cell failed, too few to tell |
| `passed_elsewhere` | another cell of the case passed |

## Lever

The kind of change that closes a failure.

| Value | Meaning |
|---|---|
| `wording` | the wording of a prompt |
| `tool_description` | a tool's description |
| `schema` | an output model or a tool's arguments |
| `structure` | code, the order of steps, a graph's nodes |
| `config` | a setting |

## CarryVerdict

| Value | Meaning |
|---|---|
| `carries` | the winner's lead on that model clears the home bar |
| `model_specific` | it does not |
| `not_measured` | base or winner was not scored on every cell there |

## Goal

| Value | Meaning |
|---|---|
| `beat_base` | lead the incumbent beyond the noise; hard thresholds still apply |
| `reach_thresholds` | reach every threshold the incumbent misses without falling below it by more than the noise |
| `both` | beat the incumbent and reach every threshold |

## ThresholdOp

| Value | Meaning |
|---|---|
| `>=` | the measured value must be at least the bar |
| `<=` | the measured value must be at most the bar |

## Rewards

Not a `Literal`: the rewards registered in `core/reward.py` (`REWARDS`), named by
`reward_id`.

- `criterion_pass_rate` — passed criteria over all criteria; `ungraded` counts as not passed.
- `task_pass` — 1 when the criterion named `task` passed, else 0.

## Events

The `event` of each line of `events.jsonl`, with the detail keys it carries.

| Value | Detail | Written when |
|---|---|---|
| `declare` | `climb` | the declaration was accepted (every run) |
| `quarantine` | `cases`, `case_set_hash` | the climb quarantines cases (every run) |
| `owner_refusal` | `arms` | `run --refuse` was given |
| `baseline` | | the baseline begins |
| `noise` | `noise_floor` | the noise reading is known (null when not measured) |
| `unbound` | `fact` | the mechanism does not bind; no round runs |
| `rounds_cut` | `last_round`, `declared` | `run --last-round` cut the rounds |
| `propose` | `round`, `parent` | a proposer call begins (not on a resumed round) |
| `routed` | `round`, `stage`, `harness`, `context`, `case_defect`, `train` | failure routing ran, with counts by route |
| `check` | `round`, `arms` | the arm check begins |
| `build` | `round`, `arms` | the builds begin, control included |
| `cheap` | `round`, `arms` | the cheap stage begins |
| `cheap_carried` | `arm`, `with` | an arm goes to the full stage carried by a passing slot |
| `full` | `round`, `arms` | the full stage begins |
| `select` | `round` | selection begins |
| `record` | `round`, `winner` | the round is recorded |
| `finalise` | | finalise begins |
| `unconfirmed` | `arm` | the held-out set did not confirm the winner |
| `carry_over` | `winner`, `models` | the carry-over stage begins |
| `carried` | `verdict`, `why` | the carry-over stage ended |
| `cell_over_ceiling` | `arm`, `case`, `trial`, `cost_usd`, `ceiling_usd`, `reserved_usd` | a cell cost more than its ceiling |
| `outcome` | the late outcome's fields | `auto-hillclimb outcome` attached one |
| `terminal` | `kind`, `reason`, `winner_id` | the climb ended |
