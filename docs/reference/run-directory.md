# The run directory and ledger formats

Everything a climb writes, file by file and field by field. The directory is
`<runs-dir>/<climb id>/`; the writer is `services/ledger.py` (`FileLedger`); the record types
are in `src/auto_hillclimb/core/types.py`. `tests/docs/test_docs.py` checks every field here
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
| `HALT` | `{reason, at}`: every new climb here is refused until a person removes it | by `auto-hillclimb halt` |
| `spend-window.json` | `{usd, days}`: the most the climbs declared in the last `days` may be held to together | by `auto-hillclimb window` |
| `locks/<key>.lock` | `{climb, pid}`: the one climb running on a target and surface; a lock whose process is gone is taken over | at each `run`, removed when it ends |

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
| `proposals/round-<n>/session.jsonl` | the same session, by round | after the proposer call |
| `variants/<id>/` | the target's build of an arm | at build, again on every resume |
| `work/<arm>/<case>/<t>/` | one cell's working folder | when the cell is staged |
| `outputs/<arm>/<case>/<t>.txt` | what the target answered in that cell | when the run ends |
| `queues/<route>.jsonl` | failed cases routed away from the proposer (`context`, `case_defect`, `train`) | at each routing |
| `queues/train-rollouts.jsonl` | the training candidates' cells as rollout records | at each routing |
| `outcomes.jsonl` | late outcomes: what became of a cell after the climb | by `auto-hillclimb outcome` |
| `reservations.jsonl` | every call that may spend, opened before it starts and closed once settled | at each call; `lost` lines on resume |

A target may write more (the hermes target keeps source clones under `hermes-sources/`).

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
| `noise_floor` | number or null | the noise reading; null when not measured |
| `base_id` | string | the incumbent: `base`, then each round's winner |
| `proposals` | list | one record per finished proposer call ([below](#statejson-proposals)) |
| `selections` | list | one per round that reached select ([below](#statejson-selections)) |
| `held_out` | mapping of arm id to number or null | the mean held-out score of the base and the winner, written once at finalise |
| `owner_refusals` | mapping of arm id to reason | arms the owner refused with `--refuse` |
| `groups` | mapping of case id to group | with `group_key`: what the report and the race group by, written at declare |
| `carry_over` | list | one result per carry-over model ([below](#statejson-carry_over)) |
| `classifications` | list | one record per failure classifier call ([below](#statejson-classifications)) |
| `base_hash` | string or null | the hash of the base's surface files when the climb began, and the base arm's fingerprint; a resume whose surface hashes otherwise is refused. Null in a run directory written before it existed: its base keeps the constant fingerprint and is not checked |
| `terminal` | mapping or null | the terminal ([below](#statejson-terminal)); null while the climb can be resumed |

## state.json: proposals

`ProposalRecord`: one finished proposer call. Its presence is what stops a second call for
the round on resume.

| Field | Type | Meaning |
|---|---|---|
| `round` | integer | the round |
| `parent_id` | string | the arm the slots were copied from |
| `arm_ids` | list of strings | the arms collected, `r<round>-<slot>` |
| `cost_usd` | number | what the call was charged |
| `error` | string or null | why the call failed; its arms are then none |

## state.json: selections

`Selection`: one round's decision.

| Field | Type | Meaning |
|---|---|---|
| `round` | integer | the round |
| `base_id` | string | the incumbent the arms were compared with |
| `winner_id` | string or null | the round's winner |
| `noise_floor` | number or null | the noise reading used |
| `noise_measured_on` | string | the arm the noise reading was measured on: `base` |
| `incumbent_noise` | number or null | when the incumbent is not `base`: the round's control against the incumbent, case by case; reported, never read by selection |
| `min_effect` | number | the minimum effect used |
| `verifier_margin` | number | what the verifier's class added to both bars |
| `standings` | list | one per arm at the full stage ([below](#statejson-standings)) |
| `reason` | string | why, in one sentence |

## state.json: standings

`ArmStanding`: one arm against the round's incumbent.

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
same case, round and stage; its cost is restored to the gate on resume.

| Field | Type | Meaning |
|---|---|---|
| `round` | integer | the round the routing came before (the last round at finalise) |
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
| `split` | `cheap`, `full`, `held_out` | the case's split |
| `status` | `scored`, `crashed`, `timeout`, `inconclusive` | how the cell ended |
| `criteria` | list of `{id, verdict, reason}` | the benchmark's verdicts |
| `reward` | number or null | the reward; null unless `scored` |
| `gates` | mapping of name to boolean | hard gates |
| `agent_cost_usd` | number | the target's cost (its reservation when unknown) |
| `judge_cost_usd` | number | the benchmark's scoring cost |
| `cost_estimated` | boolean | the agent cost is the reservation, not a measurement |
| `over_ceiling` | boolean | the cell cost more than its ceiling |
| `input_tokens` | integer | summed over the target's and the judge's usage rows |
| `output_tokens` | integer | the same |
| `wall_time_s` | number | from staging to the end of scoring |
| `trace_path` | string or null | the target's trace |
| `error` | string or null | what went wrong, for a cell not `scored` |
| `facts` | mapping | what the target observed about the run |

## ledger.jsonl

`LedgerRow`: one attempt. The key is the arm id and whether the row is a `finalise` row; a
second row for a key is ignored when its status matches and refused (`LedgerConflict`) when
not.

| Field | Type | Meaning |
|---|---|---|
| `arm_id` | string | the arm, or `r<n>-proposer` for a proposer call |
| `parent_id` | string or null | the arm's parent |
| `kind` | `base`, `control`, `candidate`, `proposer` | what the row is about |
| `round` | integer | 0 for the baseline |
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
| `selected` | boolean | the round's winner |

## `arms/<id>/arm.json`

`Arm`, as the engine computed it from the proposer's slot.

| Field | Type | Meaning |
|---|---|---|
| `id` | string | `base`, `base-repeat`, `r<n>-control`, `r<n>-<slot>`, `<id>@<label>` |
| `parent_id` | string or null | the parent arm |
| `kind` | `base`, `control`, `candidate` | its kind |
| `diff` | string | the unified diff (also `patch.diff`) |
| `files` | list of `{path, content}` | each changed file's new content; `content: null` deletes it |
| `manifest` | `{changes, provenance}` or null | what the proposer said |
| `symlinks` | list of strings | symlinks found in the slot (a refusal) |
| `binary` | list of strings | non-text files found in the slot (a refusal) |
| `fingerprint` | string | over the parent's fingerprint and the changes |

## `queues/<route>.jsonl`

`QueueEntry`: a failed case routed away from the proposer, one per case, round and stage.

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
| `round` | integer | the round whose proposer call it came before, or the last round |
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
| `clears` | boolean | arm-level: a person clears the lineage's earlier blocks |
| `reward` | number, 0 to 1 | the late reward |
| `source` | string | who or what reported it |
| `at` | ISO 8601 string | when it was known |
| `note` | string | free text |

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

## events.jsonl

One object per line: `{"at": "<ISO 8601, UTC>", "event": "<name>", ...detail}`. The names and
their details are a closed list: [vocabularies](vocabularies.md#events).
