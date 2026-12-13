# JSON output

The read-only commands (`status`, `doctor`, `report`, `replay`, `asks`) print text by default. With `--json` each prints one JSON document on
standard output instead (indented, keys in the order below, then a newline), for a script or a
coding agent to read. The exit code is the same as without it; an error is still one line on
standard error. `tests/docs/test_docs.py` checks every key here against what the commands
print. Before 1.0 the keys may change; a renamed key (`epoch`, `max_epochs`,
`arms_per_epoch`) is written only under its new name; the old ones are in
[renamed names](deprecated-names.md).

The records inside a document (an ask, a ledger row, the declaration) are the run directory's
own, field for field ([the run directory](run-directory.md)).

## status <run_dir>

`ClimbStatus` (`core/status.py`): where one climb is.

| Key | Type | Meaning |
|---|---|---|
| `climb_id` | string | the climb's id |
| `run_dir` | string | the run directory, as given |
| `target` | string | the declared target |
| `benchmark` | string | the declared benchmark |
| `phase` | `ClimbPhase` | `running`, `waiting`, `paused` or `ended` ([vocabularies](vocabularies.md#climbphase)) |
| `terminal` | `TerminalKind` or null | the terminal's kind, once the climb has one |
| `reason` | string | the terminal's reason; empty before it |
| `winner_id` | string or null | the climb's winner |
| `winner_version` | string or null | the winner's harness version (`v<n>`) |
| `epoch` | integer | the last epoch an event named; 0 in the baseline |
| `max_epochs` | integer | the epochs declared |
| `spent_usd` | number | what the climb was charged so far: cells, proposer and classifier calls, calls lost in flight |
| `cap_usd` | number | the climb's cap |
| `asks` | list of asks | the asks no one has answered, each as in `asks.jsonl` |
| `operator_arms` | list of strings | the arms the operator wrote (`origin: operator`); empty when none |
| `last_event` | mapping or null | `{event, at}`: the last line of `events.jsonl` |
| `pid` | integer or null | the process holding the climb's lock while it runs |
| `halted` | string or null | the halt flag's reason when the runs folder is halted |
| `next` | string | the command that moves the climb on, or what is left to do |

## status --runs-dir DIR

Every climb under a runs folder.

| Key | Type | Meaning |
|---|---|---|
| `runs_dir` | string | the runs folder, as given |
| `halted` | string or null | the halt flag's reason |
| `climbs` | list | one `status <run_dir>` document per run directory, by climb id |

## doctor

| Key | Type | Meaning |
|---|---|---|
| `ok` | boolean | every check passed (exit 0; else 8) |
| `checks` | list | one per line, in order ([below](#doctor-checks)) |

## doctor: checks

| Key | Type | Meaning |
|---|---|---|
| `name` | string | what was checked |
| `ok` | boolean | it passed |
| `detail` | string | what was found: a version, a path, set or not set (never a key's value) |
| `fix` | string | the command that fixes it; empty when it passed |
| `note` | boolean | something to know, neither a pass nor a failure |

## report <run_dir>

What the scoreboard is made from. The cells are left out: `cases.jsonl` holds them.

| Key | Type | Meaning |
|---|---|---|
| `run_dir` | string | the run directory, as given |
| `climb` | mapping | `climb.json` |
| `state` | mapping | `state.json` |
| `attempts` | list | `ledger.jsonl`: one row per attempt: every scored arm with its `mean_reward`, criteria and cost, the base included, whatever terminal the climb reached (a climb that failed after the baseline still lists the baseline's rows here) |
| `outcomes` | list | `outcomes.jsonl`: the late outcomes, what became of an arm or a cell after the climb (`outcome`); empty until one is recorded. It is not the climb's scores: those are `attempts` |
| `operator_arms` | list of strings | the arms the operator wrote (`origin: operator`), in the order recorded; empty when none |
| `versions` | list | one `{version, arm_id}` per incumbent, in order: the harness version (`v0` the base, then `v1`, `v2`, … each epoch's promoted arm), derived from the selections |
| `spend` | mapping | the spend by role against the cap ([below](#report-spend)) |

## report: spend

| Key | Type | Meaning |
|---|---|---|
| `agent_usd` | number | the target's calls in every cell |
| `judge_usd` | number | the judge's calls in every cell |
| `proposer_usd` | number | the proposer's calls |
| `classifier_usd` | number | the failure classifier's calls |
| `lost_usd` | number | calls in flight when a process died, charged their reservation |
| `total_usd` | number | the sum of the five |
| `cap_usd` | number | the climb's cap |

## report --compare

| Key | Type | Meaning |
|---|---|---|
| `runs` | list | one `report <run_dir>` document per run directory, in the order given |

## replay

| Key | Type | Meaning |
|---|---|---|
| `reproduces_record` | boolean | every climb's recorded rule reproduced its record (exit 0; else 4) |
| `replays` | list | one per run directory ([below](#replay-replays)) |

## replay: replays

One climb's replay (`Replay`, `steering/replay.py`).

| Key | Type | Meaning |
|---|---|---|
| `run_dir` | string | the run directory, as given |
| `climb_id` | string | the climb's id |
| `recorded` | mapping or null | the recorded terminal |
| `recorded_noise_reading` | number or null | the recorded noise reading |
| `estimated_usd` | number | what the recorded cells were charged without a measured cost |
| `old` | mapping | the decisions under the rule the climb was run with |
| `new` | mapping | the decisions under the current rule |
| `reproduces_record` | boolean | the old rule's terminal is the recorded one |
| `changed` | boolean | the current rule ends the climb differently |

## asks

| Key | Type | Meaning |
|---|---|---|
| `run_dir` | string | the run directory, as given |
| `asks` | list | the asks no one has answered, each as in `asks.jsonl` |
| `decisions` | list | with `--log`: `decisions.jsonl` |
| `messages` | list | with `--log`: `messages.jsonl` |
| `admissions` | list | with `--log`: `admissions.jsonl` |
| `invalid_answers` | list | with `--log`: `invalid-answers.jsonl` |
