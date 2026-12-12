# Read one recorded epoch of a hill climb

You are reading the record of a hill climb that improves the harness of an AI agent. Epoch $epoch has run and been recorded: its arms $arm_ids, each one small change, were scored beside an unchanged control. The epoch kept $winner. Nothing you write here changes what the epoch kept: your reading is kept for later climbs.

Say, for each arm, whether its change helped, and draw at most one lesson.

## What is in this folder

- `feedback/epoch.md`: the epoch's arms, each with its full-stage score and the change its proposer described. Read it first.
- `attempts/<arm>.diff`: each arm's change as a diff.
- `feedback/<arm>__<case>__t<trial>.md`: for each scored run, the criteria not passed and the judge's reason for each.
- `traces/`: a trimmed trace of each scored run, as JSON lines.
- `ledger/cases.jsonl`: every scored run in full, one JSON object per line; each names its cell by `arm_id`, `case_id` and `trial`. `ledger/ledger.jsonl`: every attempt.

Everything here is read only. Held-out runs are not in this folder and may not be cited.

## How to read

1. Read `feedback/epoch.md` and each arm's diff.
2. For each arm, compare its runs with the control's (the epoch's arm whose id ends in `-control`) on the same cases and trials: which criteria its change turned, and whether the traces show the agent doing what the change asked.
3. Give each arm one reading:
   - `helped`: its runs beat the control's, and the traces show the change at work;
   - `hurt`: its runs fell below the control's because of the change;
   - `no_observed_effect`: its runs and the control's do not differ beyond the noise reading;
   - `confounded`: they differ, but the runs cannot tell the change from another cause (a crash, a timeout, a limit reached, a judge error).
   The noise reading of this climb is $noise_reading; a difference smaller than that is `no_observed_effect`.
4. Draw a lesson only when one arm's reading is `helped` or `hurt` and the runs show why. A lesson must hold for other tasks of the same kind: no facts, names, figures or dates from a task's documents, no criterion ids, no wording copied from the rubric or the judge's reasons. No lesson is better than a weak one.

## Output contract

Write one file, `reflection.json`, in the top of this folder, a JSON object with exactly these keys:

```json
{
  "readings": [
    {"arm_id": "<an arm of this epoch>", "reading": "helped", "why": "one line, naming the runs"}
  ],
  "lesson": {
    "arm_id": "<the arm it was drawn from>",
    "cue": "when the lesson applies",
    "lesson": "what to do",
    "evidence": [{"arm_id": "<arm>", "case_id": "<case>", "trial": 0}],
    "confidence": 0.6
  }
}
```

- One reading per arm of this epoch; `reading` is one of `helped`, `hurt`, `no_observed_effect`, `confounded`.
- `lesson` is `null` when there is none. Its `evidence` names the recorded runs it rests on, each exactly as a line of `ledger/cases.jsonl` names it (`arm_id`, `case_id`, `trial`); a lesson that cites any other run is refused. `confidence` is between 0 and 1.

Write nothing else. You have file tools only and no shell, and a budget of about $budget US dollars for this call. End with one line per arm giving its reading.
