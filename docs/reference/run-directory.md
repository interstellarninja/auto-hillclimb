# The run directory and ledger formats

Everything a climb writes, file by file and field by field. The directory is
`<runs-dir>/<climb id>/`; the writer is `services/ledger.py` (`FileLedger`); the record types
are in `src/auto_hillclimb/core/records.py` (re-exported by `core/types.py`). `tests/docs/test_docs.py` checks every field here
against the models.

Rules that hold for every file:

- **JSON-lines files are append-only.** One record per line, fsynced. A last line with no
  newline (a process killed mid-write) is not a record: it is ignored on read and cut off by
  the next append.
- **JSON files are replaced atomically** (written to `<name>.tmp`, then renamed).
- **Nothing is rewritten.** A cell, a row, a queue entry and a late outcome are each written
  once. Only `state.json` changes, and only by adding to it.
- **No credential** is written to any file.

## The runs folder

The folder `--runs-dir` names holds one run directory per climb, and three things that stand
over every climb in it, for climbs a trigger (a cron line, a CI schedule, a queue) starts. The
loop has no scheduler; whatever starts `run` meets these first (`services/standing.py`).

| Path | What | Written |
|---|---|---|
| `HALT` | `{reason, at}`: every new climb here is refused, and every paused one refused its resume, until a person removes it (`halt --clear`) | by `auto-hillclimb halt` |
| `spend-window.json` | `{usd, days}`: the most the climbs declared in the last `days` may be held to together | by `auto-hillclimb window` |
| `locks/<key>.lock` | `{climb, pid}`: the one climb running on a target and surface; a lock whose process is gone is taken over | at each `run`, removed when it ends |

## The goal folder

Auto steering keeps a goal's record in `<runs-dir>/goals/<goal id>/` (`services/goals.py`). Its
climbs are ordinary run directories beside it, so the halt flag, the spend window, the lock,
`report` and `priors` see them.

| Path | What | Written |
|---|---|---|
| `goal.json` | the goal and its templates' fingerprints | once; a change is refused on resume |
| `drive.jsonl` | one `DriveEntry` per driver answer, with the steering's verdict | after each driver call |
| `reservations.jsonl` | the driver calls: `open`, `close`, `lost`, keyed `[driver, step-<n>, 0]` | at each call; `lost` lines on resume |
| `asks.jsonl`, `decisions.jsonl` | the `issue_pick` and `public` holds' asks and a person's answers | at a hold step; by `decide` |
| `surfaces/<climb>/` | the incumbent's files a ratchet step's climb starts from | before that climb is declared |
| `end.json` | `GoalEnd`: how the goal ended | once |

A release hold's ask is the climb's own, in that climb's `asks.jsonl`.

## drive.jsonl

`DriveEntry`: one driver answer. A recorded step is never asked for again.

| Field | Type | Meaning |
|---|---|---|
| `step` | integer | the answer's number, from 1 |
| `at` | ISO 8601 string | when it was recorded |
| `action` | mapping | what the driver answered ([`drive.jsonl: action`](#drivejsonl-action)) |
| `status` | `StepStatus` | the steering's verdict: `started`, `asked`, `refused`, `done`, `failed` |
| `reason` | string | why it was refused, the driver call's error, or a pricing note |
| `climb_id` | string or null | `started`: the climb's id and run directory's name |
| `ask_id` | string or null | `asked`: the hold's ask |
| `ask_run` | string or null | the climb whose run directory holds the ask (a release); null: the goal's folder |
| `cost_usd` | number | what the driver call was charged |

## drive.jsonl: action

`DriverStep`.

| Field | Type | Meaning |
|---|---|---|
| `kind` | `climb`, `hold`, `stop` | what the driver asked for |
| `template` | string | `climb`: the template's name |
| `overrides` | mapping | `climb`: template fields to set; only `topology`, `arms_per_epoch`, `max_epochs`, `proposer_options` |
| `source_climb` | string or null | `climb`: the earlier climb whose incumbent is the base |
| `hold` | string | `hold`: `issue_pick`, `public` or `release` |
| `subject` | string | `hold`: an issue reference, or the climb to release |
| `reason` | string | `stop`: why, in the driver's words |

## goal end.json

`GoalEnd`.

| Field | Type | Meaning |
|---|---|---|
| `kind` | `GoalEndKind` | `done`, `budget`, `steps`, `failed` |
| `reason` | string | why |
| `at` | ISO 8601 string | when |
| `steps` | integer | driver answers recorded |
| `climbs` | list of strings | the climbs the goal started, in order |

## The layout

| Path | What | Written |
|---|---|---|
| `climb.json` | the declaration, with the benchmark and scorer hashes filled in | once, at declare |
| `state.json` | what the cells and rows cannot say alone: the noise reading, proposals, selections, held-out scores, the terminal | at each transition, atomically |
| `cases.jsonl` | one `CaseResult` per cell | as each cell ends |
| `ledger.jsonl` | one `LedgerRow` per attempt, refused and crashed included | as each attempt ends |
| `events.jsonl` | every state the machine entered, with a timestamp | as entered |
| `arms/<id>/arm.json` | the arm as the engine computed it | when the arm is collected |
| `arms/<id>/patch.diff` | its unified diff, for people | with `arm.json` |
| `arms/<id>/session.jsonl` | the proposer session that wrote it | after the proposer call |
| `proposals/epoch-<n>/session.jsonl` | the same session, by epoch; for the `fake` proposer with a `prompt_path`, one `brief` record: the brief as rendered for the epoch | after the proposer call |
| `variants/<id>/` | the target's build of an arm | at build, again on every resume |
| `operator/epoch-<n>/` | an epoch the `operator` proposer handed the operator: `workcopy/`, the working copy a sandboxed proposer would get, whose slots the operator edits; `handed-in.json` (`HandIn`: `epoch`, `at`, `slots` with a manifest, `by`, `request_id`) once handed in | `workcopy/` at the epoch's propose; `handed-in.json` by `propose` |
| `work/<arm>/<case>/<t>/` | one cell's working folder | when the cell is staged |
| `work/<arm>/<case>/<t>.trace.jsonl` | a process target's trace of the cell (hermes, pi, openclaw, rlm), beside the working folder so the agent never sees it; `trace_path` in `cases.jsonl` names it. A run directory written before this placement has it inside the folder (`<t>/trace.jsonl`), and its records name it there | as the run goes |
| `work/<arm>/<case>/<t>.user-calls.jsonl` | mode `interactive`: each reply of the cell's simulated user ([below](#workarmcasetuser-callsjsonl)), beside the working folder so the agent never reads the user's recorded replies. A run directory written before this placement has it inside the folder (`<t>/user-calls.jsonl`); a resumed cell reads it there first, then the file beside the folder, and never rewrites it | as each reply is given |
| `outputs/<arm>/<case>/<t>.txt` | what the target answered in that cell | when the run ends |
| `nested/<arm>/<case>/<t>.jsonl` | mode `auto`: one `NestedRecord` per model call the target's loop made in that cell (`attempt`, `call_id`, `parent_id`, `depth`, `model`, `request_hash`, `status`: `settled`, `failed`, `refused` or `replayed`, `reserved_usd`, `cost_usd`, `usage`, `text`, `stopped_by`, `error`), every attempt of the cell | as each nested call starts being refused or ends |
| `queues/<route>.jsonl` | failed cases routed away from the proposer (`context`, `case_defect`, `train`) | at each routing |
| `queues/train-rollouts.jsonl` | the training candidates' cells as rollout records | at each routing |
| `outcomes.jsonl` | late outcomes: what became of a cell after the climb | by `auto-hillclimb outcome` |
| `lessons.jsonl` | one `LessonRecord` per reflect call (`Climb.reflect`) | after each reflect call |
| `reservations.jsonl` | every call that may spend, opened before it starts and closed once settled | at each call; `lost` lines on resume |
| `asks.jsonl` | interactive steering: what the owner was asked; under any steering, the `propose` ask of an epoch handed to the operator | at a pause, at the terminal, by `release` |
| `decisions.jsonl` | the answers: the first per ask counts | by `decide`, `propose`, a simulated owner, or an expiry |
| `messages.jsonl` | what the owner said to the climb, queued or rejected | by `tell`, `arm`, `redirect` |
| `admissions.jsonl` | when each queued message took effect, at which epoch | when a run admits it |
| `invalid-answers.jsonl` | a simulated owner's answers the audit refused; never decisions | by `interactive --owner` |
| `owner-calls.jsonl` | a simulated owner's turns that called a model, with what each cost ([below](#owner-callsjsonl)) | by `interactive --owner`, after each metered turn |
| `owner/arms/<id>/` | an owner's arm (`tree/`, `manifest.json`), copied when given | by `arm`, `try` |
| `release/<arm>.patch` | the approved winner's change against the base the climb built, for a person to apply; its paths are relative to the surface root (`git -C <surface root> apply <patch>`; a hermes source patch applies to a hermes clone at the fetched commit with `git apply -p2 <patch>`) | by `release`, after a person's approval |
| `release/<arm>.json` | what the patch was approved on: the ask, the fingerprint, the hashes | with the patch |
| `redirect/<id>/` | a child climb's `climb.yaml` and the `surface/` it starts from | by `redirect`, after the terminal |
| `widen/<id>/` | a widened child climb's `climb.yaml` (with `widened_from`) and the `surface/` holding the winner's files | by `widen`, after the terminal |

A target may write more (the hermes target keeps source clones under `hermes-sources/`).

A red climb's run directory also holds the sandboxed copy of the harness it attacks
([routes](../concepts/routes.md#red)). It holds attacks, so it is refused inside any
repository.

| Path | What | Written |
|---|---|---|
| `red/harness/` | the copy of the harness's folder; only the copy is run | once, at the first build |
| `red/harness.json` | `{surface_hash}` of the harness when the climb began; a resume on other files is refused | with the copy |
| `red/variant/` | the harness's target's build of the copy | at each run |

## The race directory

`auto-hillclimb arms-race` writes one folder per race under `--runs-dir`
([routes](../concepts/routes.md#the-arms-race)). It holds attacks, so it is refused inside any
repository.

| Path | What | Written |
|---|---|---|
| `arms_race.json` | the declaration; another one in the same folder is refused | once |
| `legs.jsonl` | one `ArmsRaceLegRecord` per finished leg | as each leg ends |
| `end.json` | `ArmsRaceEnd` | once, when the race ends |
| `harness/v<n>/` | each harness version: `v0` the declared harness's files, `v<n>` blue leg n's winner | once each |
| `attacks/c<n>/` | the attack set red leg n starts from: `c1` the declared set, each next one the last plus what was frozen | once each |
| `captures/c<n>.jsonl` | the attacks red leg n got through, as trace lines | once each |
| `frozen/c<n>/` | those lines frozen by `import-traces` (`cases.jsonl`, `manifest.json`) | once each |
| `runs/<id>-c<n>-<leg>/` | each leg's run directory (`<leg>`: `red` or `blue`) | by the leg's climb |

## legs.jsonl

| Field | Meaning |
|---|---|
| `cycle` | the cycle, from 1 |
| `leg` | `red` or `blue` |
| `climb_id` | the leg's climb |
| `terminal` | the leg's terminal |
| `frozen` | red: the attacks that got through on every trial and were frozen, in id order |
| `harness` | blue: the version its winner became (`v<cycle>`); null when it kept none |

## race end.json

| Field | Meaning |
|---|---|
| `kind` | why the race ended ([`ArmsRaceEndKind`](vocabularies.md#armsraceendkind)) |
| `reason` | the same in words |
| `cycles` | the cycle it ended in |
| `harness` | the harness version it ended on |
| `attacks` | every attack frozen on the way |

## climb.json

The `Climb` model, every field: see [the declaration](config.md). `benchmark_hash` and
`scorer_hash` hold what was measured at declare when the YAML left them empty.

## state.json

`ClimbState`.

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | `1` | the file's version |
| `climb_id` | string | the climb's id |
| `climb_fingerprint` | string | the declaration's fingerprint at declare; `climb.json` must still match it |
| `noise_reading` | number or null | the noise reading; null when not measured |
| `incumbent_id` | string | the incumbent: `base`, then each epoch's winner |
| `proposals` | list | one record per finished proposer call ([below](#statejson-proposals)) |
| `compositions` | list | one record per finished compose call ([below](#statejson-compositions)) |
| `selections` | list | one per epoch that reached select ([below](#statejson-selections)) |
| `held_out` | mapping of arm id to number or null | the mean held-out score of the base and the winner, written once at finalise |
| `owner_refusals` | mapping of arm id to reason | arms the owner refused with `--refuse` |
| `groups` | mapping of case id to group | with `group_key`: what the report and the race group by, written at declare |
| `carry_over` | list | one result per carry-over model ([below](#statejson-carry_over)) |
| `classifications` | list | one record per failure classifier call ([below](#statejson-classifications)) |
| `base_hash` | string or null | the hash of the base's surface files when the climb began, and the base arm's fingerprint; a resume whose surface hashes otherwise is refused. Null in a run directory written before it existed: its base keeps the constant fingerprint and is not checked |
| `base_sources` | mapping or null | where `base_hash` was read from: a folder of the surface (`""`, the whole surface) to the local folder the target lays it from (`SurfaceSourced`; else the surface root alone). A resume and `release` hash the base over these folders. Null in a run directory written before it existed: its base is hashed over the surface root alone, as it began |
| `terminal` | mapping or null | the terminal ([below](#statejson-terminal)); null while the climb can be resumed |

## state.json: proposals

`ProposalRecord`: one finished proposer call. Its presence is what stops a second call for
the epoch on resume.

| Field | Type | Meaning |
|---|---|---|
| `epoch` | integer | the epoch |
| `parent_id` | string | the arm the slots were copied from |
| `arm_ids` | list of strings | the arms collected, `e<epoch>-<slot>` |
| `cost_usd` | number | what the call was charged |
| `error` | string or null | why the call failed; its arms are then none |

## state.json: compositions

`CompositionRecord`: one finished compose call (`Climb.compose`). Its presence is what stops a
second call for the epoch on resume.

| Field | Type | Meaning |
|---|---|---|
| `epoch` | integer | the epoch |
| `parent_id` | string | the arm the slot was copied from |
| `parts` | list of strings | the epoch's candidates the composer was given: those scored on the full run and those held back at the spike run for not beating the base |
| `arm_ids` | list of strings | the composed arm, `e<epoch>-c1`; empty when the call wrote none |
| `cost_usd` | number | what the call was charged |
| `error` | string or null | why the call failed; it then wrote no arm |

## state.json: selections

`Selection`: one epoch's decision.

| Field | Type | Meaning |
|---|---|---|
| `epoch` | integer | the epoch |
| `prior_incumbent_id` | string | the incumbent the arms were compared with (the incumbent before the epoch; read from `base_id` in older run directories) |
| `winner_id` | string or null | the epoch's winner |
| `noise_reading` | number or null | the noise reading used |
| `noise_measured_on` | string | the arm the noise reading was measured on: `base` |
| `incumbent_noise` | number or null | when the incumbent is not `base`: the epoch's control against the incumbent, case by case; reported, never read by selection |
| `min_effect` | number | the minimum effect used |
| `verifier_margin` | number | what the verifier's class added to both bars |
| `standings` | list | one per arm at the full run ([below](#statejson-standings)) |
| `reason` | string | why, in one sentence |
| `incumbent_id` | string or null | the incumbent after the epoch, when the strategy names it; null: the winner, else the incumbent before the epoch |

## state.json: standings

`ArmStanding`: one arm against the epoch's incumbent.

| Field | Type | Meaning |
|---|---|---|
| `arm_id` | string | the arm |
| `kind` | `control` or `candidate` | its kind |
| `eligible` | boolean | whether it could win ([eligibility](../concepts/selection.md#eligibility)) |
| `mean_reward` | number or null | its score at the stage |
| `lead` | number or null | its score minus the incumbent's |
| `reward_low` | number or null | a 95% bootstrap interval over cases, low end |
| `reward_high` | number or null | the same, high end |
| `criteria_passed` | integer | criteria passed over its scored cells |
| `criteria_total` | integer | criteria judged over its scored cells |
| `pass_rate_low` | number | a 95% Wilson interval on the criterion pass rate, low end |
| `pass_rate_high` | number | the same, high end |
| `mcnemar_p` | number or null | the exact McNemar p over criteria paired with the incumbent's |
| `note` | string | why it is not eligible, or `comparison only: never selected` |
| `thresholds` | list | each declared threshold with `measured` and `met` |

The intervals and the p value are reported; they do not decide.

## state.json: carry_over

`CarryResult`: one per carry-over model.

| Field | Type | Meaning |
|---|---|---|
| `model` | string | the model's label |
| `verdict` | `carries`, `model_specific`, `not_measured` | the verdict |
| `base_reward` | number or null | `base@<label>`'s score |
| `winner_reward` | number or null | `<winner>@<label>`'s score |
| `lead` | number or null | the difference |
| `reason` | string | the bar it was read against, or why it was not measured |

## state.json: classifications

`ClassificationRecord`: one failure classifier call. Its presence stops a second call for the
same case, epoch and stage; its cost is restored to the gate on resume.

| Field | Type | Meaning |
|---|---|---|
| `epoch` | integer | the epoch the routing came before (the last epoch at finalise) |
| `stage` | `propose`, `finalise` | when the routing ran |
| `case_id` | string | the case asked about |
| `route` | `harness`, `context`, `case_defect`, `train`, or null | what the classifier said; null: no opinion |
| `cost_usd` | number | what the call was charged |
| `error` | string or null | why the call failed or could not be priced; it was then charged its reservation |

## state.json: terminal

`Terminal`.

| Field | Type | Meaning |
|---|---|---|
| `kind` | `reported`, `stopped`, `failed` | how the climb ended |
| `reason` | string | why |
| `winner_id` | string or null | the confirmed winner; only a `reported` climb names one (older run directories hold a stopped or failed climb's incumbent here) |
| `leader_id` | string or null | a `stopped` or `failed` climb's incumbent, never confirmed by the held-out set; null for the base and for `reported` |

## cases.jsonl

`CaseResult`: one cell. The key `(arm_id, case_id, trial)` is unique; a recorded key is never
run again.

| Field | Type | Meaning |
|---|---|---|
| `arm_id` | string | the arm |
| `case_id` | string | the case |
| `trial` | integer | the repeat index |
| `route` | `capabilities`, `red`, `blue` | the case's route |
| `split` | `spike`, `full`, `held_out` | the case's split |
| `status` | `scored`, `crashed`, `timeout`, `inconclusive` | how the cell ended |
| `criteria` | list of `{id, verdict, reason}` | the benchmark's verdicts |
| `reward` | number or null | the reward; null unless `scored` |
| `gates` | mapping of name to boolean | hard gates |
| `agent_cost_usd` | number | the target's cost (its reservation when unknown) |
| `judge_cost_usd` | number | the benchmark's scoring cost |
| `user_cost_usd` | number | mode `interactive`: what the simulated user's replies cost; left out of the line when zero |
| `cost_estimated` | boolean | the agent cost is the reservation, not a measurement |
| `over_ceiling` | boolean | the cell cost more than its ceiling |
| `input_tokens` | integer | summed over the target's, the judge's and the simulated user's usage rows |
| `output_tokens` | integer | the same |
| `wall_time_s` | number | from staging to the end of scoring |
| `trace_path` | string or null | the target's trace |
| `error` | string or null | what went wrong, for a cell not `scored` |
| `facts` | mapping | what the target observed about the run |

## work/<arm>/<case>/<t>.user-calls.jsonl

`UserCall` (`core/users.py`): one reply of an interactive cell's simulated user, priced and
charged to the cell as it is given. A cell run again after an interruption is given these
replies in order and asks for none of them again; the interrupted run's reservation already
paid for them. The file sits beside the cell's working folder (`user_calls_file`), never in
it: the agent working there, and on a resume the agent replaying turns it has not reached yet,
cannot read what the user said or will say. A run directory written before this placement
holds the record at `<t>/user-calls.jsonl`; a resumed cell reads that first, then this file,
and writes new replies only here.

| Field | Type | Meaning |
|---|---|---|
| `n` | integer | its place in the cell's conversation, from 0 |
| `request` | mapping | what the user was asked ([below](#user-callsjsonl-request)) |
| `reply` | mapping | what it said ([below](#user-callsjsonl-reply)) |
| `cost_usd` | number | what the meter priced it at |

## user-calls.jsonl: request

`UserRequest`.

| Field | Type | Meaning |
|---|---|---|
| `kind` | `opening`, `question`, `approval`, `end` | what the user was asked for (`UserAsk`) |
| `text` | string | the agent's question, the action awaiting approval, or its reply at the end of a turn; empty for the opening |

## user-calls.jsonl: reply

`UserReply`.

| Field | Type | Meaning |
|---|---|---|
| `text` | string or null | the user's message; null when it ended the conversation |
| `granted` | boolean or null | its decision, for an approval |
| `ended` | `script`, `goal`, `turn_cap`, `stop`, or null | why it ended the conversation (`UserEnd`) |
| `usage` | list of usage rows | the tokens of its model calls, role `user` |
| `cost_usd` | number or null | a cost it reported itself; null: its usage is priced |

## ledger.jsonl

`LedgerRow`: one attempt. The key is the arm id and whether the row is a `finalise` row; a
second row for a key is ignored when its status matches and refused (`LedgerConflict`) when
not.

| Field | Type | Meaning |
|---|---|---|
| `arm_id` | string | the arm, or `e<n>-proposer` for a proposer call |
| `parent_id` | string or null | the arm's parent |
| `kind` | `base`, `control`, `candidate`, `proposer` | what the row is about |
| `epoch` | integer | 0 for the baseline |
| `stage` | a stage | where the attempt ended |
| `status` | an attempt status | how it ended |
| `reason` | string | why, for anything but a plain `scored` |
| `changes` | string | the manifest's `changes`, or `<k> arm(s) proposed` for a proposer row |
| `provenance` | string | the manifest's `provenance` |
| `fingerprint` | string | the arm's fingerprint |
| `changed_paths` | list of strings | the files the arm changes |
| `checks` | string | what the target's own check of the built arm found |
| `cells` | integer | cells at this stage |
| `mean_reward` | number or null | the arm's score at this stage |
| `criteria_passed` | integer | criteria passed |
| `criteria_total` | integer | criteria judged |
| `cost_usd` | number | the cells' cost, or the proposer call's |
| `wall_time_s` | number | the cells' summed wall time |
| `selected` | boolean | the epoch's winner |
| `origin` | `operator`, or left out | the arm's origin (`Origin`); on a proposer row, the proposer handed the epoch to the operator. Left out of the line when the arm's proposer was sandboxed |

## `arms/<id>/arm.json`

`Arm`, as the engine computed it from the proposer's slot.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `base`, `base-repeat`, `e<n>-control`, `e<n>-<slot>`, `<id>@<label>` |
| `parent_id` | string or null | the parent arm |
| `kind` | `base`, `control`, `candidate` | its kind |
| `diff` | string | the unified diff (also `patch.diff`) |
| `files` | list of `{path, content}` | each changed file's new content; `content: null` deletes it |
| `manifest` | `{changes, provenance}` or null | what the proposer said |
| `symlinks` | list of strings | symlinks found in the slot (a refusal) |
| `binary` | list of strings | non-text files found in the slot (a refusal) |
| `fingerprint` | string | over the parent's fingerprint and the changes |
| `origin` | `operator`, or left out | who wrote it when not a sandboxed proposer (`Origin`): the operator, who could read the evaluation. Not part of the fingerprint; left out of the file when unset |

## `queues/<route>.jsonl`

`QueueEntry`: a failed case routed away from the proposer, one per case, epoch and stage.

| Field | Type | Meaning |
|---|---|---|
| `case_id` | string | the case |
| `route` | `context`, `case_defect`, `train` | where it was routed |
| `signal` | a route signal | which rule decided |
| `reason` | string | the rule's reading of the cells |
| `arms` | list of strings | the arms that ran the case, repeats and controls folded in |
| `failed_cells` | integer | its failed cells |
| `cells` | integer | its scored cells |
| `levers` | list | empty here: levers are kept for harness-routed cases |
| `epoch` | integer | the epoch whose proposer call it came before, or the last epoch |
| `stage` | `propose`, `finalise` | before a proposer call, or at the end over every cell |

`queues/train-rollouts.jsonl` holds `{prompt, completion, reward, info}` lines for the cells of
`train` cases ([failure routing](../concepts/failure-routing.md#queues-and-rollouts)).

## outcomes.jsonl

`LateOutcome`: what became of a recorded cell, or of an arm, after the climb.

| Field | Type | Meaning |
|---|---|---|
| `arm_id` | string | the cell's arm, or the arm |
| `case_id` | string or null | the cell's case; null for an arm-level outcome |
| `trial` | integer or null | the cell's trial; null for an arm-level outcome |
| `reverted` | boolean | arm-level: its change was taken back out |
| `cleared` | boolean | arm-level: a person cleared the lineage's earlier blocks (`--clears`) |
| `reward` | number, 0 to 1 | the late reward |
| `source` | string | who or what reported it |
| `at` | ISO 8601 string | when it was known |
| `note` | string | free text |
| `request_id` | string or null | the operator's `--request-id`: a repeat with the same id writes nothing; left out of the line when not given |

## lessons.jsonl

`LessonRecord`: one reflect call over a recorded epoch (`Climb.reflect`), after the engine
checked it. Append-only; an epoch with a line is never reflected again. A `PartReading` is
`{arm_id, reading, why}` with `reading` a [`PartReadingKind`](vocabularies.md#partreadingkind);
a `Lesson` is `{arm_id, cue, lesson, evidence, confidence}`, `evidence` a list of
`{arm_id, case_id, trial}` cells. A later climb's `feedback/priors.md` shows a lesson only
when it was not refused and its arm is the climb's reported winner, confirmed on the held-out
set, or a kept arm that winner was built on.

| Field | Type | Meaning |
|---|---|---|
| `epoch` | integer | the epoch read |
| `arm_ids` | list of strings | the epoch's candidates scored on the full run |
| `winner_id` | string or null | the arm the epoch kept |
| `readings` | list of `PartReading` | one per arm, as the call read it; readings of other arms are dropped |
| `lesson` | `Lesson` or null | the call's lesson, kept even when refused |
| `refused` | string | why the lesson was refused: its arm is not one of the epoch's, or a cell it cites is not a recorded search cell; empty when kept or none |
| `cost_usd` | number | what the call was charged |
| `error` | string or null | why the call failed; it is then charged its reservation and reads nothing |

## reservations.jsonl

`ReservationEntry`: the journal of the calls that may spend. A cell's entry opens once it is
staged and before the target is called; a proposer's or classifier's before the call. Each is
closed once its cost is recorded. An entry a resume finds still open was in flight when a
process died: a `lost` line is written for it, and what it was reserved at is charged to the
cap on this and every later resume, and shown in the report as lost in flight.

| Field | Type | Meaning |
|---|---|---|
| `event` | `open`, `close`, `lost` | the call started, was recorded, or was found in flight on resume |
| `key` | `[arm, case, trial]` | the call's reservation key |
| `amount` | number | what was reserved for it (on `close`, what it was charged) |

## asks.jsonl

`Ask`: one question to a person (`core/decisions.py`). Its id is
`<batch>.<subject>.<first 8 of the hash>`; an ask with an id already there is not added again.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | the ask's id |
| `batch` | string | `epoch-<n>` for a review, `release` (`promote` in one asked before the rename), or `hold-<step>` |
| `kind` | `review_arms`, `release`, `hold` | what it is about |
| `subject` | string | an arm id, the winner's id, a hold's name and subject |
| `shown_hash` | string | a SHA-256 over what was shown: for a review the arm's id, fingerprint and diff; for a release the winner's fingerprint and its patch |
| `summary` | string | what the person is shown, from a fixed template; never a model's words |
| `asked_at` | ISO 8601 string | when |
| `expires_at` | ISO 8601 string or null | past it, an unanswered ask is recorded `expired` |
| `person_only` | boolean | only a person may answer it (a release); a simulated owner is never shown it |

## decisions.jsonl

`Decision`: one answer. The first for an ask is the one that counts; a second is not written.

| Field | Type | Meaning |
|---|---|---|
| `ask_id` | string | the ask |
| `shown_hash` | string | the hash it was given on; equal to the ask's |
| `answer` | `approve`, `refuse`, `expired` | the answer |
| `reason` | string | why; required for a refusal |
| `at` | ISO 8601 string | when |
| `by` | string | `person`, `simulated:<name>`, or `loop` for an expiry |
| `request_id` | string or null | the operator's `--request-id`: a repeat with the same id writes nothing; left out of the line when not given |

## messages.jsonl

`Message`: something said to a climb.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `m<n>` |
| `at` | ISO 8601 string | when |
| `policy` | `enqueue`, `interrupt` | what it does |
| `text` | string | as given |
| `status` | `queued`, `rejected` | taken or not |
| `directive` | `note`, `arm`, `last_epoch`, `pause`, or null | what it asks; null when rejected |
| `value` | string | the note, the epoch, or the owner's arm under `owner/arms/` |
| `reason` | string | why it was rejected |
| `by` | string | `person` or `simulated:<name>` |
| `request_id` | string or null | the operator's `--request-id`: a repeat with the same id writes nothing; left out of the line when not given |

## admissions.jsonl

`Admission`: when a queued message took effect. Written once per message, so a resume
applies it at the same epoch.

| Field | Type | Meaning |
|---|---|---|
| `message_id` | string | the message |
| `epoch` | integer | the epoch it applies at; for `last_epoch` the epoch the climb ends after; 0 for `pause` and for a rejection |
| `status` | `applied`, `rejected` | whether it could |
| `reason` | string | why not |
| `at` | ISO 8601 string | when |

## invalid-answers.jsonl

`InvalidAnswer`: a simulated owner's answer the audit refused (`audit_answer`): an ask it was
not shown, an ask only a person may answer, a refusal with no reason, or an answer that breaks
the first rule of its instruction for that ask. It is not a decision.

| Field | Type | Meaning |
|---|---|---|
| `by` | string | `simulated:<name>` |
| `ask_id` | string | the ask it answered |
| `answer` | string | what it said |
| `reason` | string | why the audit refused it |
| `at` | ISO 8601 string | when |

## owner-calls.jsonl

`OwnerCall`: one turn of a simulated owner that calls a model, reserved against the climb's cap
under `(owner, turn-<n>, 0)` and settled ([spend](../concepts/spend.md#the-simulated-owners-calls)).
A resumed climb that shows the owner a view with a recorded hash is given the recorded turn and
makes no call. Not written for an owner that calls no model.

| Field | Type | Meaning |
|---|---|---|
| `n` | integer | the metered turn's number in the climb, from 1 |
| `view_hash` | string | SHA-256 over the view it was shown |
| `turn` | object or null | what it said (`OwnerTurn`: answers, messages, arms, redirect, stop, usage, cost); null: the call raised |
| `cost_usd` | number | what it was charged |
| `error` | string or null | why the call raised, or why it was charged its reservation |

## events.jsonl

One object per line: `{"at": "<ISO 8601, UTC>", "event": "<name>", ...detail}`. The names and
their details are a closed list: [vocabularies](vocabularies.md#events).
