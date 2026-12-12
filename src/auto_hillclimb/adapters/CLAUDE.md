# adapters/

## Purpose

The boundary to everything that is not this package: the harness being improved, the task set, the proposer.

## What lives here

- `targets/`: one module or package per harness.
- `benchmarks/`: one per task set. `episodes` is the generic one: a frozen case set as `import-traces` writes it, scored by code against each episode's `expected` (`match`) or a fact the target reports (`fact`), as criteria or hard gates.
- `proposers/`: one per kind of proposer.
- `classifiers/`: failure classifiers, asked where a failed case goes when no deterministic signal says.
- `owners/`: owner simulators for interactive steering (`scripted`), factory `create(climb, meter, argument)`.
- `drivers/`: auto steering drivers (`scripted`), factory `create(goal, meter, argument)`.
- `users/`: simulated users for an interactive climb (`golden`, `agent`), factory `create(climb, meter)`, named by `Climb.user`.
- `common/`: what more than one adapter needs (the Word renderer, the trace writer, option readers).

Each adapter has a factory, `create(climb, meter)`, registered under an entry-point group in `pyproject.toml`; that is how the composition root finds it.

## Does not own

- The loop, the budget, the ledger.
- Another adapter: an adapter never imports another adapter.

## Allowed imports

`core` and `adapters/common`, plus the adapter's own third-party library.

## Status

Each adapter is registered through an entry-point group. In the five status words
(`docs/concepts/vocabulary.md`):

- run live: the `hermes` target (host and container), the `lab` and `terminal_bench` (calibration only) benchmarks, `episodes` (once), the `claude_code` and `replay` proposers.
- proved offline: every fake, `fake_graph`, `thread_suite`, `attacks`, `openclaw` and `pi` (each real program probed with a fake key), `rlm`, `env_spec` (against a stub of the spec), the `operator` proposer, `claude_code`'s compose, reflect and red brief (a stand-in `claude`), the `fake` classifier, the `scripted` owner and driver, the `agent` owner and driver (a fake model client), the `golden` user, the `agent` user (a fake model client).
- planned: a classifier that calls a model; a live run of the `agent` owner, driver and user.
