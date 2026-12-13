# adapters/benchmarks/

## Purpose

Benchmark adapters. Each implements `BenchmarkAdapter`: list the cases of a split, stage one case, score one outcome under a cost ceiling, give back what staging took, state a content hash for the task set and a scorer hash for the judge and rubric.

## What lives here

- `fake.py`: cases in a YAML file; a criterion passes when its keyword appears in the output.
- `episodes.py`: a frozen case set as `import-traces` writes it, its input files (the metadata role `files`) staged into the cell's folder, the files a run is to update (the role `existing_files`) staged under `output/`, scored by code against each episode's `expected` (`match`), a fact the target reports (`fact`) or a file the run wrote (`file`, with `contains` or `excludes`, on the whole file or one markdown `section`), as criteria or hard gates.
- `attacks.py`: a red climb's attack set (red route) and the attacks frozen as blue cases, scored by code.
- `thread_suite.py`: multi-turn cases played by a case user, scored by code: outcome first, then the path (trajectory facts); `{id, fact}` gates. Cases carry a route.
- `lab/`: Harvey's LAB at a pinned tag, judged per criterion by a model; its grader text (`leak_markers`: the judge prompt's fixed lines, `task.json`) never reaches a proposer. See its own notes.
- `env_spec/`: environments written to a public environment spec, one prompt and one reply each, scored by the environment's own code. See its own notes.
- `terminal_bench/`: Terminal-Bench 2 at a pinned commit, each task in its own container and marked by its own tests; its grader text (`leak_markers`: each reference solution, `solution/solve.sh`, `tests/test.sh`) never reaches a proposer. See its own notes.

## Does not own

- Running the target.
- The reward: a benchmark returns per-criterion results and gates, never one number.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `lab`, `terminal_bench` (calibration only), `episodes` (once).
- proved offline: `fake`, `thread_suite`, `attacks`, `env_spec` (against a stub of the spec).
