# services/

## Purpose

One concern per module, each behind a port from `core`.

## What lives here

- `budget.py`: the hard spend cap (reserve, settle, release), with an optional cap of its own for the baseline and for the rounds.
- `metering.py`: tokens to dollars from a price table, for a target or judge that reports no cost. Every price cites the published page and the date it was read.
- `ledger.py`: the run directory (`climb.json`, `state.json`, `cases.jsonl`, `ledger.jsonl`, `events.jsonl`, `arms/<id>/`).
- `sandbox.py`: the proposer's working copy, its pristine snapshot, and each arm's diff. Beside the surface it lays out, read-only, the ledger, a feedback file per scored run (criteria not passed and the judge's reasons) and each run's trace with long text cut.
- `report.py`: the scoreboard, generated from the run directory alone.
- `priors.py`: what the climbs under one folder tried, kept and lost (`priors`), read only; a climb hands it to its proposer as reference material.
- `traces.py`: traces with outcomes (or a climb's rollout records) as a frozen case set (`import-traces`).
- `standing.py`: the guards over every climb under one runs folder: the halt flag, the spend window, one climb per target (`halt`, `window`).
- `promotion.py`: the promotion check (`promotion`): the arm-level late outcomes of a winner's lineage, clear or blocked, read only.
- `capture.py`: chosen cells of a recorded climb as trace lines for `import-traces` (`capture`), read only.

## Does not own

- The order of the climb (engine).
- The winner rule (strategies).
- Any target, benchmark or proposer.

## Allowed imports

`core` only. Modules here may import each other.

## Status

M1: built. The ledger is a file store only. Metering prices tokens; no trace reader yet. M6: `report.py` also prints several runs side by side (`compare_runs`).
