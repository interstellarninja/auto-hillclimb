# adapters/benchmarks/env_spec/

## Purpose

Environments written to a public environment spec (a taskset of tasks, each with its own scoring code), as one `BenchmarkAdapter`: many installed environments arrive through one bridge. The target is handed one prompt; its one reply is scored by the environment's own code. No judge and no model call here.

## What lives here

- `library.py`: the only module that reaches the spec's library. It imports it lazily (`import_spec`; the library is an optional extra), resolves an installed environment by name, and holds the readers the adapter needs: the taskset's config class, whether a scoring hook needs the library's box or calls a judge, the source hash of the environment's package. Its docstring lists the exact surface read; the test stub copies only that.
- `adapter.py`: `EnvSpecBenchmark`: `cases`, `stage`, `score`, `release`, the two hashes, `reference` and `check` (the scorer's proof).
- `factory.py`: what the entry point names; reads `benchmark_options`.

## How a task is run and marked

| Step | What happens |
|---|---|
| Load | the taskset built from `benchmark_options.config`, iterated once (the first `limit` tasks), every task checked; refused when the bridge cannot run it faithfully |
| Split | a seeded hash of the task's key: held out under `held_out_share`, else searched; a task keeps its split when others come or go. No spike run |
| Stage | the task's prompt as the case's prompt, its system prompt as the context |
| Score | a trace built as system prompt, prompt, then the reply as the one sampled assistant turn; the task's own `score` run on it; `task` passes at a total reward of `solved_at`; each reward is a criterion `reward:<name>` |

## Refused (the agent loop is not handed over)

An exported episode runner (`Env`: a simulated user, a game, several agents), tools from the taskset or the task, `NEEDS_CONTAINER`, a deployment spec, a task with no prompt or with non-text content, a scoring hook asking for `runtime` or `deployment`, a judge in the task config or named in a hook's source, an endless taskset with no `limit`, duplicate ids. A scoring run that reports model usage anyway raises `BenchmarkError` (the cell is inconclusive).

## Rules

- Never import the library at module level, and never from outside `library.py` except through the module object it returns.
- Nothing here fetches anything. An environment's own `load()` may download its dataset; that is the environment's doing and is said so in the guide.
- Reference answers (`reference`) are for `bench check` only and are never put in a case or its metadata.

## Does not own

- Running the target. The reward (`core/reward.py`, `task_pass`).

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

Built against a stub of the spec (`tests/adapters/env_spec_stub.py`), pinned to the spec at commit `107c09f` (release `0.4.2.dev67`). The proof against the real library (install it in a throwaway environment and check one small code-scored environment) is pending the owner's go.
