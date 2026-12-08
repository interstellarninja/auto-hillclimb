# modes/

## Purpose

Who answers at propose, select and promote. A mode composes the engine with the services.

## What lives here

- `workflow.py`: no person in the loop; the climb runs to a terminal and reports. Nothing is promoted.
- `replay.py`: no inference at all. A finished climb's decisions recomputed from its run
  directory, under the rule it was run with and the rule of today, side by side. The recorded
  rule must reproduce the terminal on record; that is the replay's own check.

## Does not own

- Building adapters (api).
- Any rule of the loop: nothing below this layer knows which mode is running.

## Allowed imports

`core`, `engine`, `strategies`, `services`.

## Status

`workflow` and `replay`. Interactive and auto modes are not built.
