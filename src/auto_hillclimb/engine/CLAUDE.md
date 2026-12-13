# engine/

## Purpose

The climb state machine and the two things it never delegates: the check on an arm and the choke point every evaluation passes.

## What lives here

- `machine.py`: declare, baseline, the epochs (propose, check, build, spike run, full run, select, record; `compose` after the full run and `reflect` after record when declared), finalise, one terminal.
- `checks.py`: the arm check (surface, symlinks, file count, manifest; the benchmark's grader text, `LeakMarkers`; with components opened, every change in one of them; at most `max_axes_per_arm` axes, counted on the opened components or the target's own (`arm_axes`), a composed arm exempt; a split config file read key by key with `changed_keys`), the engine's control arm, the scorer identity (the benchmark's judge and rubric plus the reward), the frozen-evaluation check and the base hash (`surface_hash`, read where the target lays the surface from, `surface_sources`), and whether an arm may create a surface file the base lacks (`creatable`: every glob of the surface is held by a component the target itself names; else a surface that matches no file is refused at declare).
- `runner.py`: runs (arm, case, trial) cells under a semaphore and a timeout; the only place that reserves and settles spend, for cells, proposer, compose, reflect and classifier calls, auto steering driver calls (`drive_call`, against a goal's budget), and a simulated owner's model calls (`owner_call`, against the climb's cap); in mode `auto`, each model call a target's own loop makes inside a cell (`CellCalls`, the `NestedCalls` a `LoopRunner` is handed: reserved inside the cell's ceiling under `max_depth`, `max_fan_out` and `max_steps`, settled, recorded, replayed on a rerun of the cell), and the loop facts added to the cell's facts; in mode `interactive`, a simulated user's replies (`MeteredUser`: priced, charged to the cell and recorded in the cell's `<t>.user-calls.jsonl`, beside the cell's folder and out of the agent's reach; a resumed cell asks for no recorded reply again, and reads a run directory's older `<t>/user-calls.jsonl` first). It settles what a cell truly cost, flags a cell over its ceiling, tells the scorer what is left of that ceiling, and reports when the spend has passed the cap.

## Does not own

- How arms are chosen or compared (strategies).
- Where the ledger is stored, what a dollar costs, how a working copy is built (services, reached through ports).
- Who steers the climb. One exception, on purpose: `runner.py` imports auto steering's types
  (`core.auto.DriverTurn`, `DriverView`) for `drive_call`, because every driver call must
  reserve and settle at the one choke point (invariant 3) and the choke point is here. The
  engine still never calls a driver of its own accord: a kind of steering hands it the call.

## Allowed imports

`core` only (and PyYAML, to read a config file split by key).

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: the state machine end to end (declare, baseline, epochs, finalise, one terminal), the arm check and the freeze, the choke point for cells and proposer calls, `noise_reading: none`, an over-reserve cell stopping the climb at the cap.
- run on live records: the held-out confirmation and failure routing the engine applies (by replay).
- proved offline: nested calls in mode `auto` (`CellCalls`: caps, the ceiling, replay of a rerun cell), on a fake loop target; an interactive climb's simulated users (`MeteredUser`); the run-mode refusal at declare; the pause hook (`pause`, `ClimbPaused`) the interactive and auto steering pass, classifier calls, `drive_call` and `owner_call` at the choke point, the carry-over stage, route-scoped scores and the floor, the `compose` and `reflect` states and their calls at the choke point (with the fake proposer only), `priors.md` and the procedure and domain slot aims in the working copy.

A climb ends `reported`, `stopped` or `failed`; release is not the engine's.
