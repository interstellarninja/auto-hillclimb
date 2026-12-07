# api/

## Purpose

The command line and the composition root: the one place that builds adapters, each found by name through an entry-point group.

## What lives here

- `cli.py`: `auto-hillclimb run <climb.yaml>`, `auto-hillclimb report <run_dir>` (and `report --compare <run_dir> <run_dir>`), `auto-hillclimb bench fetch lab ...` and `auto-hillclimb bench score lab ...`.
- `bench.py`: fetch a benchmark's tasks; judge one stored run under a spend cap, with an estimate first and no call when the estimate is over the cap.
- `compose.py`: loads a climb declaration and builds the adapters it names. It imports no adapter: `target`, `benchmark` and `proposer` are looked up in the entry-point groups `auto_hillclimb.targets`, `auto_hillclimb.benchmarks` and `auto_hillclimb.proposers`, and the factory found is called with the climb and the meter. An unknown name is refused with the registered names.

## Does not own

- Any behaviour of the loop.

## Allowed imports

Everything.

## Status

M2: `run`, `report`, `bench fetch`, `bench score`. M3 and M4: `run --max-cells N` (pause with no terminal after N new cells). M6: `report --compare`. Adapters are found through entry-point groups; the fakes, the LAB benchmark, the hermes target and the `claude_code` proposer are registered in this package's `pyproject.toml`.
