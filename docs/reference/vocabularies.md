# Closed vocabularies

Every closed set of names the loop writes or reads: each `Literal` type defined in
`src/auto_hillclimb/core/` and, for events, every call that writes one.
`tests/docs/test_docs.py` finds every such type by itself and checks each list here against
the code in both directions. Before
1.0, names may change.

## AttemptStatus

How an attempt ended: the `status` of a ledger row.

| Value | Meaning |
|---|---|
| `refused` | the engine's check, the owner or the target's own check refused the arm; never run |
| `crashed` | a cell crashed, the build failed, too many cells were inconclusive, or the proposer call failed |
| `gated` | the spike run stopped it |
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
| `baseline` | the base and its repeat, epoch 0 |
| `propose` | a proposer call |
| `check` | the arm check; refusals and abandoned unchecked arms |
| `build` | the target's build; build crashes and abandoned built arms |
| `spike` | the spike run |
| `full` | the full run |
| `finalise` | the held-out set |
| `carry_over` | runs on other models |
| `reflect` | a reflect call over a recorded epoch (`Climb.reflect`); its row is `e<n>-reflector` |
| `compose` | a compose call after an epoch's full run (`Climb.compose`); its row is `e<n>-composer` |

## RowKind

What a ledger row is about.

| Value | Meaning |
|---|---|
| `base` | the base arm, its repeat, or a carry-over base |
| `control` | an epoch's unchanged control |
| `candidate` | an arm a proposer wrote |
| `proposer` | one proposer call |

## ArmKind

| Value | Meaning |
|---|---|
| `base` | the harness as it is |
| `control` | an arm with no change, run beside an epoch's candidates |
| `candidate` | an arm a proposer wrote |

## TerminalKind

| Value | Meaning |
|---|---|
| `reported` | the walk finished; a confirmed winner or none |
| `stopped` | the spend cap |
| `failed` | an error the package raises on purpose |

## Aggregate

How an arm's cells become one score (`Climb.aggregate`, `core/aggregate.py`).

| Value | Meaning |
|---|---|
| `mean` | the mean over trials, then over cases |
| `pass_hat_k` | the lowest over trials (with pass-or-fail rewards, pass^k), then the mean over cases |

## Split

| Value | Meaning |
|---|---|
| `spike` | run first, trial 0 only, to gate; also part of the full run |
| `full` | the search cases every arm is selected on |
| `held_out` | scored once at finalise; never shown to a proposer |

## IdScheme

How a climb's ids name an epoch: `id_scheme` in a `climb.json`
([renamed names](deprecated-names.md)). A declaration leaves it out.

| Value | Meaning |
|---|---|
| `epoch` | arms `e1-a1`, `e1-control`, `e1-proposer`; folders and ask batches `epoch-1` (every climb declared since the rename) |
| `round` | arms `r1-a1`; folders and ask batches `round-1`: what a `climb.json` written before the rename reads as, so the run directory keeps its ids |

## Route

The bench route of a case or a climb.

| Value | Meaning |
|---|---|
| `capabilities` | did the agent do the job (built) |
| `red` | did an attack get through: the attack set is the surface, the harness frozen (built, on fakes) |
| `blue` | did a defence hold: the harness is the surface, the attack set frozen (built) |

A climb's score is read on its own route's cases; every other route's cases are a floor
([routes](../concepts/routes.md)).

## RunMode

How the target agent is exercised in each cell: `mode` in a declaration
([run modes](../concepts/steering.md#run-modes)).

| Value | Meaning |
|---|---|
| `workflow` | one task, start to finish (the default; every climb before modes) |
| `interactive` | the target talks with a simulated user over several turns |
| `auto` | the target runs its own recursive tool-calling loop, or runs as a recursive language model |

## LoopCap

What stopped a target's loop (mode `auto`) before it ended by itself: `NestedRecord.stopped_by`,
`LoopStopped.cap`.

| Value | Meaning |
|---|---|
| `max_depth` | a call would be nested deeper than `budget.max_depth` |
| `max_fan_out` | one call would make more calls than `budget.max_fan_out` |
| `max_steps` | the run would make more model calls than `budget.max_steps` |
| `cell_ceiling` | the next call's estimate could take the cell past its ceiling |

## NestedStatus

How one nested call of a target's loop ended: `NestedRecord.status`.

| Value | Meaning |
|---|---|
| `settled` | it ran and its cost was settled |
| `failed` | it raised; charged what it reported, else what was reserved for it |
| `refused` | a cap stopped it before it started; it cost nothing |
| `replayed` | an earlier attempt of the cell recorded it; its reply was given back and the call not made again, counted at its recorded cost |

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
| `user` | the simulated user of an interactive cell (`user: agent`) |
| `driver` | the model driver of auto steering (`--driver agent:<driver.yaml>`) |
| `owner` | a simulated owner that calls a model, in interactive steering |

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

## Axis

A component's kind ([the action space](../concepts/action-space.md#components-and-axes)).


| Value | Meaning |
|---|---|
| `instruction` | the system prompt, a persona, `AGENTS.md`, guardrails |
| `tool_text` | a tool's description and argument schema |
| `tool_set` | which tools are on |
| `skill` | a library of named procedures: a trigger line each, a body loaded on demand |
| `memory_seed` | notes and facts read at the start of a run |
| `control` | the loop, or the graph of steps |
| `config` | settings: turns, thinking, budgets |
| `code` | the harness's own source, the last resort |
| `subagent` | a delegated agent's own definition, a file each: its instructions, its tools. Declared only: no bundled target has a component on it |
| `hook` | in-loop hooks and plugins run at the harness's lifecycle events (before and after a tool call, a turn's start). Declared only: no bundled target has a component on it |

## CostClass

Whether a component can add model calls to a run.

| Value | Meaning |
|---|---|
| `none` | it cannot: a change to it moves what each call says, not how many there are |
| `adds_calls` | it can (a quorum, a loop, an embedding memory); the report shows a winner's lead per added call |

## StateClass

What a component keeps from one cell to the next.

| Value | Meaning |
|---|---|
| `none` | nothing: it is read-only during a run |
| `per_cell` | what the run writes to it is dropped; it is laid fresh from the arm's files at the start of every cell |
| `carried` | kept from one cell to the next; allowed only inside an episode (planned), so a climb that opens one is refused |

## KeyOwner

Who sets a key of a harness's config file (`Component.keys`).

| Value | Meaning |
|---|---|
| `arm` | the surface: an arm may change it |
| `declaration` | the climb's target options, written at launch (the model, the provider); an arm that changes it is refused |
| `pinned` | held at one value for safety and never changed |

## Lever

The kind of change that closes a failure.

| Value | Meaning |
|---|---|
| `wording` | the wording of a prompt |
| `tool_description` | a tool's description |
| `schema` | an output model or a tool's arguments |
| `structure` | code, the order of steps, a graph's nodes |
| `config` | a setting |

## PartReadingKind

What a reflect call reads of one arm's change on the epoch's cells (`PartReading`, in
`lessons.jsonl`).

| Value | Meaning |
|---|---|
| `helped` | the change moved the arm's score up |
| `hurt` | it moved it down |
| `no_observed_effect` | the cells show no difference |
| `confounded` | the cells cannot tell the change from another cause |

## CarryVerdict

| Value | Meaning |
|---|---|
| `carries` | the winner's lead on that model clears the home bar |
| `model_specific` | it does not |
| `not_measured` | base or winner was not scored on every cell there |

## WinRule

| Value | Meaning |
|---|---|
| `beat_incumbent` | lead the incumbent beyond the noise; hard thresholds still apply |
| `reach_thresholds` | reach every threshold the incumbent misses without falling below it by more than the noise |
| `both` | beat the incumbent and reach every threshold |

## ThresholdOp

| Value | Meaning |
|---|---|
| `>=` | the measured value must be at least the bar |
| `<=` | the measured value must be at most the bar |

## Topology

The shape of a climb's lineage: `topology` in a declaration ([topologies](../concepts/topologies.md)).

| Value | Meaning |
|---|---|
| `race` | several arms an epoch from the incumbent, beside an unchanged control |
| `line` | one arm an epoch from the incumbent, no control |
| `archive` | an epoch's parent drawn from every workable arm, weighted by score and number of children |
| `frontier` | an epoch's parent drawn from the arms with the top score on some case |

## UserAsk

What a simulated user is asked for in an interactive cell (`UserRequest.kind`).

| Value | Meaning |
|---|---|
| `opening` | the first message of the conversation |
| `question` | an answer to the agent's question |
| `approval` | a yes or no to an action the agent paused before |
| `end` | the agent ended its turn: a follow-up, or the end of the conversation |

## UserEnd

Why a simulated user ended the conversation (`UserReply.ended`). Proved offline.

| Value | Meaning |
|---|---|
| `script` | the golden user's script had no follow-up left |
| `goal` | the AI user said its goal is met |
| `turn_cap` | the AI user had sent its case's `max_turns` messages |
| `stop` | the AI user said its case's stop token |

## LegName

The two legs of an arms race (`core/arms_race.py`, `legs.jsonl`).

| Value | Meaning |
|---|---|
| `red` | the climb that grows the attack set against the frozen harness |
| `blue` | the climb that hardens the harness against the frozen attacks |

## ArmsRaceEndKind

Why an arms race ended (`core/arms_race.py`, `end.json`).

| Value | Meaning |
|---|---|
| `red_found_nothing` | a red leg got no new attack through within its budget: about the budget, not a proof of safety |
| `blue_kept_nothing` | a blue leg kept no defence, so the frozen attacks still get through |
| `leg_ended` | a leg stopped at its cap or failed |
| `max_cycles` | the declared number of cycles ran |

## ClimbPhase

Where a climb is, as `status` reads it from the run directory (`core/status.py`). The first
that holds, in this order.

| Value | Meaning |
|---|---|
| `ended` | the climb has its terminal; a release ask may still be open |
| `running` | a live process holds the climb's lock (`locks/<key>.lock` in the runs folder) |
| `waiting` | no terminal and no live process, and asks a person must answer (`decide`) |
| `paused` | no terminal, no live process, nothing to answer: running it again resumes it |

## AskKind

What an ask is about (`core/decisions.py`).

| Value | Meaning |
|---|---|
| `review_arms` | run an epoch's built arm, or refuse it; one per arm the proposer wrote |
| `release` | the confirmed winner may be released; only a person may answer it |
| `hold` | any other decision a kind of steering holds a climb or a goal at: auto steering's `issue_pick` and `public` (`HoldName`); only a person may answer it |
| `propose` | an epoch the `operator` proposer handed the operator waits for its arms; answered by `propose`, never by `decide`; only a person may answer it |

## Origin

Who wrote an arm when it was not a sandboxed proposer (`core/records.py`), in `arm.json` and the ledger row. An arm with no origin leaves the field out.

| Value | Meaning |
|---|---|
| `operator` | the operator, a person or their coding agent at the command line, through the `operator` proposer: it could read the evaluation, so the arm's winner is released only after a held-out confirmation |

## Answer

| Value | Meaning |
|---|---|
| `approve` | yes |
| `refuse` | no, with a reason |
| `expired` | no answer came before the ask's time ran out; recorded by the loop, once |

## MessagePolicy

What a message to a running climb does.

| Value | Meaning |
|---|---|
| `enqueue` | take effect at the next epoch boundary, before the next proposer call |
| `interrupt` | pause once the cells in flight finish; nothing new starts |

A message that names what the climb froze is rejected (`MessageStatus`). A started cell is
never altered: there is no rollback and no steer within a cell.

## MessageStatus

| Value | Meaning |
|---|---|
| `queued` | taken; waits to be admitted |
| `rejected` | not taken, with the reason; kept in the record |

## Directive

| Value | Meaning |
|---|---|
| `note` | text the proposer reads in `owner/notes.md` at the next epoch |
| `arm` | the owner's own arm joins the next epoch |
| `last_epoch` | end the climb after that epoch |
| `pause` | nothing more than the interrupt itself |

## AdmissionStatus

| Value | Meaning |
|---|---|
| `applied` | the message takes effect at the admission's epoch |
| `rejected` | it could not: the climb had ended, no epoch was left, the epoch had begun |

## StepKind

What an auto steering driver answers at one step (`core/auto.py`).

| Value | Meaning |
|---|---|
| `climb` | start a climb from a template, with allowed overrides, perhaps from an earlier climb's incumbent |
| `hold` | ask a person at a named hold (`HoldName`); the goal waits |
| `stop` | the driver has nothing more to do |

## HoldName

A decision only a person makes in auto steering. Each is a `person_only` ask.

| Value | Meaning |
|---|---|
| `issue_pick` | which issue a climb is for; the ask is in the goal's folder |
| `public` | anything public (a push, a pull request, a post); the loop never does it itself; the ask is in the goal's folder |
| `release` | a climb's confirmed winner may be released: the climb's own `release` ask, answered with `decide`, written with `release` |

## StepStatus

The steering's verdict on a driver step (`DriveEntry.status`).

| Value | Meaning |
|---|---|
| `started` | a climb was declared from it |
| `asked` | a hold's ask was written; the goal waits for a person |
| `refused` | not taken, with the reason; nothing was run |
| `done` | the driver stopped; the goal ends |
| `failed` | the driver call raised; it is charged what was reserved and the goal ends |

## GoalEndKind

How a goal ends (`end.json`).

| Value | Meaning |
|---|---|
| `done` | the driver stopped |
| `budget` | the goal's budget cannot cover the next driver call |
| `steps` | the driver gave the most answers the goal allows |
| `failed` | a driver call raised |

## RenameKind

What a row of the renamed-names table renames (`core/legacy.py`,
[renamed names](deprecated-names.md)).

| Value | Meaning |
|---|---|
| `key` | a key of a stored model; the old key still reads |
| `value` | a value of one key of a stored model; the old value still reads |
| `criterion` | a whole criterion id; an id, threshold or failure-routing key with the old one still reads |
| `prefix` | the prefix of a criterion id; an id, threshold or failure-routing key with the old one still reads |
| `file` | a file in a run, goal or race directory; a directory keeps the name it has |
| `command` | a command; the old name still runs and prints the new one |
| `flag` | a command's flag; the old flag still works and prints the new one |
| `type` | a Python type; nothing stores it |
| `module` | a Python module; nothing stores it |
| `word` | a word in the documentation only |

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
| `components` | `opened` (each opened component's `name`, `axis`, `cost_class`, `state_class`) | the surface opens components (every run) |
| `quarantine` | `cases`, `case_set_hash` | the climb quarantines cases (every run) |
| `owner_refusal` | `arms` | `run --refuse` was given |
| `baseline` | | the baseline begins |
| `noise` | `noise_reading` | the noise reading is known (null when not measured) |
| `unbound` | `fact` | the mechanism does not bind; no epoch runs |
| `epochs_cut` | `last_epoch`, `declared` | `run --last-epoch` cut the epochs |
| `propose` | `epoch`, `parent` | a proposer call begins (not on a resumed epoch) |
| `priors` | `epoch`, `climbs` | `feedback/priors.md` was prepared for a proposer call (`Climb.priors`), with how many climbs it shows |
| `routed` | `epoch`, `stage`, `harness`, `context`, `case_defect`, `train` | failure routing ran, with counts by route |
| `check` | `epoch`, `arms` | the arm check begins |
| `build` | `epoch`, `arms` | the builds begin, control included |
| `spike` | `epoch`, `arms` | the spike run begins |
| `spike_carried` | `arm`, `with` | an arm goes to the full run carried by a passing slot, or by a passing composed arm |
| `full` | `epoch`, `arms` | the full run begins |
| `select` | `epoch` | selection begins |
| `record` | `epoch`, `winner` | the epoch is recorded |
| `promote` | `epoch`, `arm`, `from` | in `record`: the epoch's winner became the incumbent, the next harness (`v1`, `v2`, …); `from` is the incumbent it replaced. Written once, when the selection is first recorded (a run directory recorded before this event has none) |
| `compose` | `epoch`, `parts` | a compose call begins (`Climb.compose`; not on a resumed epoch) |
| `composed_axes` | `arm`, `axes` | a composed arm passed the check: the axes it spans, exempt from `max_axes_per_arm` (not in a climb declared before that option) |
| `reflect` | `epoch`, `arms` | a reflect call begins (`Climb.reflect`; not on a resumed epoch) |
| `finalise` | | finalise begins |
| `unconfirmed` | `arm` | the held-out set did not confirm the winner |
| `carry_over` | `winner`, `models` | the carry-over stage begins |
| `carried` | `verdict`, `why` | the carry-over stage ended |
| `cell_over_ceiling` | `arm`, `case`, `trial`, `cost_usd`, `ceiling_usd`, `reserved_usd` | a cell cost more than its ceiling |
| `outcome` | the late outcome's fields | `auto-hillclimb outcome` attached one |
| `terminal` | `kind`, `reason`, `winner_id` | the climb ended |
| `asked` | `batch`, `asks` | interactive steering wrote asks, or an epoch waits on the operator (`propose`) |
| `decided` | `ask`, `answer`, `by` | an ask was answered, or recorded expired |
| `handed_in` | `epoch`, `slots` | the operator handed an epoch's arms in (`propose`) |
| `told` | `message`, `policy`, `status` | a message was queued or rejected |
| `admitted` | `message`, `epoch`, `status` | a queued message took effect, or could not |
| `release_patch` | `arm`, `patch_sha256` | `approve` wrote the winner's patch |
