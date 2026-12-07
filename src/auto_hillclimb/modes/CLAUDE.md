# modes/

## Purpose

Who answers at propose, select and promote. A mode composes the engine with the services.

## What lives here

- `workflow.py`: no person in the loop; the climb runs to a terminal and reports. Nothing is promoted.

## Does not own

- Building adapters (api).
- Any rule of the loop: nothing below this layer knows which mode is running.

## Allowed imports

`core`, `engine`, `strategies`, `services`.

## Status

M1: `workflow` only. Interactive and auto modes are not built.
