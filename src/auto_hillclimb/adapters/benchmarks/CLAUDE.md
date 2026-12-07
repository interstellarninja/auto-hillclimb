# adapters/benchmarks/

## Purpose

Benchmark adapters. Each implements `BenchmarkAdapter`: list the cases of a split, stage one case, score one outcome under a cost ceiling, give back what staging took, state a content hash for the task set and a scorer hash for the judge and rubric.

## What lives here

- `fake.py`: cases in a YAML file; a criterion passes when its keyword appears in the output.
- `lab/`: Harvey's LAB at a pinned tag, judged per criterion by a model. See its own notes.
- `terminal_bench/`: Terminal-Bench 2 at a pinned commit, each task in its own container and marked by its own tests. See its own notes.

## Does not own

- Running the target.
- The reward: a benchmark returns per-criterion results and gates, never one number.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

M2: `fake.py` and `lab/`. Since then: `terminal_bench/`.
