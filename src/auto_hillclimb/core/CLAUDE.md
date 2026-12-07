# core/

## Purpose

The vocabulary of a climb: every value that crosses a port or lands in the run directory, and the ports themselves.

## What lives here

- `types.py`: `Climb`, `Surface`, `Budget`, `Arm`, `CaseResult`, `CriterionResult`, `Attempt`, `LedgerRow`, `Pool`, `ClimbState`, `Terminal` and the small types the ports pass.
- `ports.py`: `TargetAdapter`, `BenchmarkAdapter`, `Proposer`, `SearchStrategy`, `LedgerStore`, `Sandbox`, `Meter`, `SpendGate`; and the factory shapes an entry point resolves to (`TargetFactory`, `BenchmarkFactory`, `ProposerFactory`).
- `task.py`: `Case`, one benchmark case with its route and split.
- `reward.py`: `Reward`, a pure function over a case result with an id and a content hash; `CriterionPassRate`.
- `errors.py`: the errors the engine turns into a refusal or a terminal.

## Does not own

- Any behaviour: no file access, no clock, no model call.
- Anything specific to one target, benchmark or proposer.

## Allowed imports

Nothing internal. Standard library and pydantic only.

## Status

M1: built. `Climb.scenario` is carried and not yet read. Routes other than `capabilities` are typed and untested.
