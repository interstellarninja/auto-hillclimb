# steering/

## Purpose

Who answers at propose, select and release. Each kind of steering composes the engine with the services.

## What lives here

- `workflow.py`: no person in the loop; the climb runs to a terminal and reports. Nothing is released. An epoch a proposer handed to the operator (`ProposalWaiting`) records its `propose` ask and pauses. `climb_gate` rebuilds a climb's spend gate from its run directory (every cell and call, a simulated owner's metered turns, the calls lost in flight).
- `routes.py`: the red and blue routes around the engine: `RedTarget` (the attack set as the variant, a sandboxed copy of the frozen harness as what runs; scope, confinement, storage outside any repository and a set that only grows are checked here), the declared floor beside the climb's own cases (`services.floor.FloorBenchmark`), `route_adapters` (called by `climb_machine`, so every kind of steering gets them).
- `arms_race.py`: the arms race driver: red and blue climbs alternating, each a normal climb run by `run_workflow`, freezing attacks through capture and import-traces and harness versions from the blue winner's recorded arms; every file of the race directory is written through `services/arms_race.py`.
- `interactive/`: a person drives, with an agent; one module per job, every public name re-exported from the package. `drive.py` runs the climb with one pause hook (review of each epoch's arms, an interrupt, the epoch boundary for enqueued messages); `seat.py` holds the `OwnerProposer` (the owner's notes), the `OwnerSandbox` (the owner's arms in slots `o1`, ...) and `try_climb` (I-1); `messages.py` `tell`, `give_arm` (I-2) and `admit`; `review.py` the review batch and `decide` (I-3); `release.py` `release` (I-5) and `redirect` (I-4); `simulate.py` a simulated owner in the person's seat, answering through the same functions and audited; `record.py` the helpers they share. See `interactive/CLAUDE.md`.
- `auto.py`: an agent drives. `run_auto` asks a `Driver` for one step at a time (reserved at the choke point), judges it (a template with allowed overrides only, the goal's budget, the spend window, a ratchet step's parent, a widen step's wider cases through `widen.py`), runs each climb through an injected `run_climb`, writes a person-only ask at a hold and pauses, and checks the halt flag before every driver call and climb. `drive.jsonl` makes a goal a replay. It never schedules.
- `widen.py`: the task-level to harness-level step: `widen_source` (an ended climb narrowed by `case_ids`, its winner else its promoted leader), `widen` (writes `widen/<id>/climb.yaml` and `surface/`, the child declared with `widened_from`), `widened_body`, shared with auto steering's widen step.
- `strategy.py`: `strategy_for`, the search strategy a climb's `topology` names, built the
  same way by `workflow` and `replay`.
- `replay.py`: no inference at all. A finished climb's decisions recomputed from its run
  directory, under the rule it was run with and the rule of today, side by side. The recorded
  rule must reproduce the terminal on record; that is the replay's own check.

## Does not own

- Building adapters (api).
- Any rule of the loop: nothing below this layer knows who steers the climb.

## Allowed imports

`core`, `engine`, `strategies`, `services`. Between kinds of steering: every kind of steering builds its machine with `workflow.climb_machine`, `auto` asks for a release through `interactive.release` (the release ask is the owner's record in both), and declares a widen step through `widen`.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `workflow`.
- run on live records: `replay`.
- proved offline: `interactive` (with the scripted owner, and the `agent` owner on a fake model client), `widen`, `auto` (with the scripted driver, and the `agent` driver on a fake model client; its widen step), `routes` (red and blue; red only against a confined target: run on the fake target, built and never run against hermes, pi and openclaw), `arms_race`, the `line`, `archive` and `frontier` topologies through `strategy.py`.
- planned: the `agent` owner and driver run live; a first red run against a real target.
