# adapters/targets/

## Purpose

Target adapters. Each implements `TargetAdapter`: declare the surface, build a variant from an arm, run one case, clean up.

## What lives here

- `fake.py`: a deterministic target whose harness is a text file; what the file says decides the score. It can be told to crash, hang or omit a line on a given case. It plays thread cases against their case user, its habits read from the harness text. It runs all three modes: `workflow`; `interactive` (`converse`: the same habits against the simulated user the engine hands over); and `auto`, a scripted recursive loop shaped by its `fan out:` and `depth:` lines, every model call through the engine's `NestedCalls`.
- `fake_graph.py`: a fake target whose harness is a data-only workflow graph (`graph.json`), run by a tiny deterministic interpreter, one node kind per topology move. Not a graph engine.
- `hermes/`: the reference adapter: the hermes agent, run one case at a time in a throwaway home; it has its own notes.
- `openclaw/`: the openclaw agent, one `agent exec` turn per case in a throwaway root; it has its own notes.
- `pi/`: the pi coding agent, run one case at a time in a throwaway agent folder; it has its own notes.
- `rlm/`: a minimal recursive language model, run in mode `auto` only: the context in a confined Python REPL, every root and sub-call through the engine's `NestedCalls`; it has its own notes. Not a `ProcessTarget`: its model calls are made in this process.

hermes, pi and openclaw take one shape: each subclasses `ProcessTarget` (`adapters/common/process_target.py`) and supplies the same hooks (`_load`, `_lay_out`, `_argv`, `_child_env`, `_conclude`) in the same modules (`adapter.py`, `factory.py`, `surface.py`, `usage.py`). `docs/guides/target-adapter.md` has the phases and what each supplies.

Each names its components (`components()`, `core.ports.Componented`): the pieces of its harness, each on one axis; `docs/reference/adapters.md#components-of-the-bundled-targets` has the table.

Each has a `create(climb, meter)` factory registered under the `auto_hillclimb.targets` entry-point group. A target in another distribution registers under the same group and needs no change here.

## Does not own

- Scoring (benchmarks).
- Deciding whether an arm is allowed (engine).

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `hermes/`, on the host and in a benchmark's container.
- proved offline: `fake.py` (with its `guard: <word>` lines, and its loop in mode `auto`), `fake_graph.py`; every target's `confinement()`; on `hermes/`, modes `interactive` and `auto` and the `tool_text` component (against the stand-in driver; the real hermes probed with a fake key).
- proved offline (real program probed with a fake key): `pi/` and `openclaw/`, in modes `workflow`, `interactive` and `auto`.
- proved offline (no live run): `rlm/`, with a scripted model, the real REPL and the engine's metering.
- planned: `openclaw` and `pi` in a benchmark's container; a first red run against `hermes`, `openclaw` or `pi` (built, never run).
