# engine/

## Purpose

The climb state machine and the two things it never delegates: the check on an arm and the choke point every evaluation passes.

## What lives here

- `machine.py`: declare, baseline, the rounds (propose, check, build, cheap stage, full stage, select, record), finalise, one terminal.
- `checks.py`: the arm check (surface, symlinks, file count, manifest), the engine's control arm, the scorer identity (the benchmark's judge and rubric plus the reward) and the frozen-evaluation check.
- `runner.py`: runs (arm, case, trial) cells under a semaphore and a timeout; the only place that reserves and settles spend, for cells and for proposer calls. It settles what a cell truly cost, flags a cell over its ceiling, tells the scorer what is left of that ceiling, and reports when the spend has passed the cap.

## Does not own

- How arms are chosen or compared (strategies).
- Where the ledger is stored, what a dollar costs, how a working copy is built (services, reached through ports).
- Which mode is running.

## Allowed imports

`core` only.

## Status

M2: built and tested on fakes. A cell that costs more than was reserved stops the climb once the cap is passed; an arm the climb ended on before staging is recorded as `abandoned`. `promote` is out of scope: a climb ends `reported`, `stopped` or `failed`. A stop request from outside is not built; the cap is the only stop. M5: with `noise_reading: none` the base arm is scored once and the noise reading stays unmeasured.
