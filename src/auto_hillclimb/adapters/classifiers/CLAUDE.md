# adapters/classifiers/

## Purpose

Failure classifiers: asked, after the deterministic signals of `core/routing.py`, where a failed case none of them decided should go (`harness`, `context`, `case_defect`, `train`).

## What lives here

- `fake.py`: routes the cases its options name; no model call.

## Does not own

- The deterministic routing signals, the queues, the proposer's working copy.

## Allowed imports

`core` and `adapters/common`.

## Status

Built: the fake. A classifier that calls a model is not built; its calls would have to go through the runner's spend gate first.
