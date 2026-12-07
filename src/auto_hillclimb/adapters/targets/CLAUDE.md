# adapters/targets/

## Purpose

Target adapters. Each implements `TargetAdapter`: declare the surface, build a variant from an arm, run one case, clean up.

## What lives here

- `fake.py`: a deterministic target whose harness is a text file; what the file says decides the score. It can be told to crash, hang or omit a line on a given case.
- `hermes/`: the reference adapter: the hermes agent, run one case at a time in a throwaway home; it has its own notes.

Each has a `create(climb, meter)` factory registered under the `auto_hillclimb.targets` entry-point group. A target in another distribution registers under the same group and needs no change here.

## Does not own

- Scoring (benchmarks).
- Deciding whether an arm is allowed (engine).

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

M1: `fake.py`. M5: `hermes/`.
