# Auto steering: a driver pursues a goal

An agent drives: given a goal and a budget, it chooses a climb, reads the result and chooses
the next one, until it stops or the budget or the steps run out. It is the workflow engine
with an agent in the seat a declaration would fill. Everything here runs offline on the fake
target and benchmark of [your first climb](first-climb.md), with the bundled `scripted`
driver. The rules are in [steering](../concepts/steering.md#auto); the command is in
[the command line](../reference/cli.md#auto-hillclimb-auto).

## Declare a goal

A goal names what the person wants, a budget, the most answers the driver may give, and the
climb declarations (templates) it may start from ([the goal file](../reference/config.md#goalyaml)):

```yaml
# examples/fake_goal.yaml
id: fake-goal
goal: "Raise the fake benchmark's pass rate, then ask to promote the best prompt."
cap_usd: 2.50
max_steps: 6
templates:
  prompt: fake_climb.yaml
```

The budget holds the climbs' declared caps and the driver's own calls together: a climb
whose cap the goal cannot cover is refused before anything runs. Each climb keeps its
template's cap.

## Run it

```bash
uv run auto-hillclimb auto examples/fake_goal.yaml \
    --driver scripted:examples/fake_driver.yaml --runs-dir /tmp/runs
```

The scripted driver answers from `examples/fake_driver.yaml`, one step per answer: a climb
from the template with one epoch, a ratchet step from the first climb's incumbent with its
own two arms, then the release hold on the second climb. The goal pauses there:

```
goal fake-goal
  step 1: climb from prompt: started fake-goal-c1 (reported, winner e1-a1)
  step 2: climb from prompt after fake-goal-c1: started fake-goal-c2 (reported, winner e1-a1)
  step 3: hold release fake-goal-c2: asked ask release.e1-a1.6ebece67
not ended

paused: step 3: the release hold waits for a person (ask release.e1-a1.6ebece67 in ...)
```

Each climb is an ordinary run directory (`/tmp/runs/fake-goal-c1/`): `report`, `replay` and
`priors` read it as any other. The goal's own record is `/tmp/runs/goals/fake-goal/`
([the goal folder](../reference/run-directory.md#the-goal-folder)).

## Answer the hold

A hold is a decision only a person makes. The release hold is the climb's own `release`
ask, so the interactive commands answer it:

```bash
uv run auto-hillclimb decide /tmp/runs/fake-goal-c2 release.e1-a1=approve
uv run auto-hillclimb release /tmp/runs/fake-goal-c2      # writes release/e1-a1.patch
uv run auto-hillclimb auto examples/fake_goal.yaml \
    --driver scripted:examples/fake_driver.yaml --runs-dir /tmp/runs
```

The driver is shown the answer and gives its next step; here it stops, and the goal ends
(`ended: done`). Applying the patch is the person's act. A ratchet step's patch is against
its own base, the earlier climb's incumbent: to bring the whole chain onto the harness, apply
each climb's winner in order.

The other two holds, `issue_pick` and `public`, are asks in the goal's folder:
`asks /tmp/runs/goals/fake-goal`, then `decide /tmp/runs/goals/fake-goal ASK=approve`. The
loop never acts on a `public` approval itself: it never pushes, opens a pull request or
posts.

## What the driver may do

| It may | It may not |
|---|---|
| start a climb from a declared template | name a benchmark, cases, a quarantine, a reward, thresholds, a held-out split, a verifier or a cap: any override outside `topology`, `arms_per_epoch`, `max_epochs`, `proposer_options` is refused |
| choose the topology, the arms an epoch and the epochs | turn the noise reading off, or run a race without its control: a template must declare both, and the steering sets the control from the topology |
| start a climb from an earlier climb's incumbent (`source_climb`) | start a climb past the goal's budget or the runs folder's spend window |
| widen: with `source_climb`, set `case_ids` to every case (`[]`) or more cases than that climb ran, on its winner (else its promoted leader) | narrow the cases, set `case_ids` without `source_climb`, or widen a climb that runs every case |
| ask a person at a hold | pass a hold: every hold is a person-only ask, and a simulated owner's answer to one is refused |
| stop | start anything while the runs folder is halted, or schedule anything for later |

A refused step is recorded in `drive.jsonl` with the reason, and the driver is asked again at
the next step; `max_steps` bounds the asking.

## What the driver sees

Before each answer, a `DriverView`: the goal, the budget, what is committed and left, the
templates, every earlier step with its verdict, and per climb its cases (`case_ids`), status,
winner or leader,
epochs, the lead of the last kept arm on the full run, and what it spent. Never a held-out
score or case, and never a terminal's text, which can quote the held-out check. That a climb
reported a winner is the one thing it learns from the held-out set, as a person would from
the scoreboard. A release hold on a climb with no releasable winner is refused with no
reason beyond that.

## Interrupted goals

Every answer is a line of `drive.jsonl`, written once. Run the same command again after a
crash, a pause or a halt: the climb in flight resumes from its ledger, and the driver is asked
only for steps not yet recorded. A driver call that was in flight when a process died is
charged what was reserved for it (`lost` in the goal's `reservations.jsonl`) and asked again.
An interrupted goal writes the same `drive.jsonl` and ledgers as one run straight through
(`tests/steering/test_auto.py`, `TestReplay`).

## Climbs on a trigger

Auto steering does not schedule. A cron line, a CI schedule or a queue runs `auto` again; the
runs folder's standing guards hold for it ([running live](running-live.md#7-climbs-on-a-trigger)):
`halt` stops the next driver call and the next climb, the spend window refuses a climb that
would pass it, and the lock keeps one climb per target and surface.

## Write a driver

A driver is a `Driver` ([ports](../reference/ports.md#driver)) registered in the
`auto_hillclimb.drivers` entry-point group ([entry points](../reference/entry-points.md)).
It answers one `DriverStep` per `DriverView` and reports what the call cost (`cost_usd`, or
`usage` for the meter to price). The call is reserved and settled against the goal's budget
through the choke point, so a driver past the budget is never called. A driver that calls a
model is designed and not bundled; build and test one on a fake client only.
