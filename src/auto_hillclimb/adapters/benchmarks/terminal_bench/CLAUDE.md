# adapters/benchmarks/terminal_bench/

## Purpose

Terminal-Bench 2 (the public Apache-2.0 set `harbor-framework/terminal-bench-2`) as a `BenchmarkAdapter`: each task is run in its own container and marked by the task's own tests. There is no judge and no model call here.

## What lives here

- `fetch.py`: one commit's tree fetched into `~/.cache/auto-hillclimb/terminal-bench-2/<commit>/`, the pinned commit, and the declared subset (four search tasks, four held out).
- `task.py`: one task read from its folder (`task.toml`, `instruction.md`, `environment/Dockerfile`, `tests/test.sh`, `solution/solve.sh`). A task this runner cannot run as the benchmark means it is refused when read.
- `runner.py`: the Docker commands and the parsers, as pure functions: build, verify, read the reward, read the per-test report.
- `adapter.py`: `TerminalBenchBenchmark`: `cases`, `stage`, `score`, `release`, the two hashes, and `check` (the scorer's proof).
- `factory.py`: what the entry point names.

## How a task is built, run and marked

This is a thin runner over the Docker command line that follows the benchmark's own runner (the `harbor` framework) step for step. `harbor` itself is not a dependency: it is a large package, it drives containers through Compose with host folders mounted read-write, and it has no place for an agent that is run in-process with a cost ceiling, a trace and a label on everything it starts.

| Step | What happens | As in harbor |
|---|---|---|
| Build | `docker build` of the task's `environment/` folder, tagged by a hash of that folder | `--force-build` (see below) |
| Start | the image started doing nothing, with the task's own processor and memory limits (no swap beyond it), the default bridge network, a label, and a lifetime after which Docker removes it | the `main` service, `sleep infinity` |
| Agent | the staged case carries the container (`CaseInput.environment`): the target runs its agent inside, in the image's working directory, for at most the task's `agent.timeout_sec` | the agent's `exec` |
| Verify | reward files removed; `tests/` copied to `/tests`; `bash -c "(/tests/test.sh) > /logs/verifier/test-stdout.txt 2>&1"` in the image's working directory, for at most `verifier.timeout_sec`; `/logs/verifier` copied out to the cell's `verifier/` | the shared verifier |
| Reward | `reward.json` if written, else `reward.txt`: one number; the task passes at 1 | the same files, the same order |
| Release | the container removed, with its anonymous volumes | `down` |

The criterion `task` is the benchmark's own verdict, and the reward `task_pass` reads it and nothing else. Each test of the task's report (`ctrf.json`) is a criterion beside it (`test:<name>`).

The search tasks are the engine's full stage and the held-out tasks its held-out set. There is no cheap stage unless `benchmark_options.cheap_stage: true`: then the search tasks are the cheap stage too, so an arm's first trial of each task is run, and gated, before its other trials.

A run whose tests wrote no readable reward, or did not end in their time, is an error and not a fail: it was not marked.

## Architecture

The images the benchmark's authors published (`docker_image` in `task.toml`) are for amd64 only. On an arm64 machine they run under emulation, several times slower, against time limits that were set for native speed. So the image is built here from the task's own Dockerfile, for this machine's architecture: every base image in the set is multi-architecture. Two things follow. The packages a Dockerfile installs are today's, not those of the published image. And a task whose Dockerfile fetches something that is no longer there cannot be built (`fix-git` clones a repository that is gone); such a task is left out of the declared subset. On arm64 an Ubuntu image also installs from another mirror than on amd64, which can be slow enough for an image not to build within the task's own build time; the declared subset is Debian-based.

## The scorer's proof

`auto-hillclimb bench check terminal-bench --tasks <task> ...` marks each task twice with no agent and no model call: once after the task's own solution was run in a fresh container (a pass is expected), once untouched (a fail is expected). The solution is copied only into that container. It is never copied into a container an agent runs in.

## Rules

- Nothing here holds or passes a credential: every Docker command is run with an environment that has none, a build takes no build argument, and what is copied out of a container has any credential's value replaced.
- No folder of this machine is mounted into a container, and no socket. `benchmark_options.volumes` names Docker volumes mounted read-only: where a target keeps what its agent needs.
- Every container and image carries the label `auto-hillclimb=1`; a container also carries the process that started it. A container whose process is gone is removed when the next run starts. Nothing without the label is touched.
- A task that asks for more memory than `max_memory_mb` (4096 by default) is refused.

## Does not own

- Running the agent, or anything about hermes.
- The reward: `core/reward.py` (`task_pass`).

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

Built. The declared subset's scorer was proved on each of its eight tasks, and the hermes target was calibrated on the four search tasks (`docs/notes/terminal-bench-calibration.md`). No agent has been run on the held-out tasks. Tasks with several containers, a graphics processor or no network are refused.
