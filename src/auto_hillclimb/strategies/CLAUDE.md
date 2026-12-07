# strategies/

## Purpose

One search topology per module: how many arms a round asks for, from which base, and which arm is kept.

## What lives here

- `race.py`: several arms from one base plus a control; the winner leads the base by more than the noise reading and by at least the climb's declared minimum effect, otherwise there is none. It also writes each arm's standing (intervals, McNemar) into the selection, which is where the report reads them.
- `stats.py`: Wilson interval, clustered bootstrap, exact McNemar.

## Does not own

- Running anything: a strategy reads attempts and returns a decision.
- The check on an arm, the budget.

## Allowed imports

`core` only.

## Status

M1: `race` only. M5: a race can run with no control (`Climb.control`), and selects nothing when the climb did not measure its noise. `line`, `archive`, `frontier` and `arms_race` are not built.
