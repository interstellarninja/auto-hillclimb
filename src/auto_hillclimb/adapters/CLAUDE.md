# adapters/

## Purpose

The boundary to everything that is not this package: the harness being improved, the task set, the proposer.

## What lives here

- `targets/`: one module or package per harness.
- `benchmarks/`: one per task set. `episodes` is the generic one: a frozen case set as `import-traces` writes it, scored by code against each episode's target (`match`) or a fact the target reports (`fact`), as criteria or hard gates.
- `proposers/`: one per kind of proposer.
- `classifiers/`: failure classifiers, asked where a failed case goes when no deterministic signal says.
- `common/`: what more than one adapter needs (the Word renderer, the trace writer, option readers).

Each adapter has a factory, `create(climb, meter)`, registered under an entry-point group in `pyproject.toml`; that is how the composition root finds it.

## Does not own

- The loop, the budget, the ledger.
- Another adapter: an adapter never imports another adapter.

## Allowed imports

`core` and `adapters/common`, plus the adapter's own third-party library.

## Status

Built: fakes, the LAB benchmark, the hermes target, the Claude Code proposer. Each is registered through an entry-point group.
