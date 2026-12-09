# AGENTS.md

Context for coding agents working in this repository. People read it too.

`auto-hillclimb` is an auto hill-climb loop for agent harnesses: declare a climb, score the
baseline twice, then rounds of propose, check, build, cheap stage, full stage, select and
record, under a hard spend cap, ending in exactly one terminal. Call it a **loop**; the thing
it improves is a **harness**. Documentation starts at [docs/index.md](docs/index.md); terms
are defined in [docs/concepts/vocabulary.md](docs/concepts/vocabulary.md). Before 1.0, names
and config keys may change.

## Commands

The checks CI runs, in order. Run all of them before you push.

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
```

- `uv run pytest tests/docs` checks the documentation against the code (links, runnable
  examples, the config, CLI, run-directory and vocabulary references).
- Tests that need a Docker daemon are marked `docker` and skipped without one. No test needs
  a network, a key or a target harness.
- `uv run auto-hillclimb run examples/fake_climb.yaml --runs-dir /tmp/runs` runs a whole climb
  offline in under a second.
- Live runs need `uv run --extra anthropic ...` and `ANTHROPIC_API_KEY`; never start one unless
  asked ([running live safely](docs/guides/running-live.md)).

## Layering

Imports point down only:

```
api  →  modes  →  engine · strategies · services · adapters  →  core
```

| Layer | May import |
|---|---|
| `core` | nothing internal |
| `engine` | `core` |
| `strategies` | `core` |
| `services` | `core`, and other services |
| `adapters` | `core` and `adapters/common`; an adapter never imports another adapter |
| `modes` | `core`, `engine`, `strategies`, `services` |
| `api` | everything (the composition root) |

`tests/test_layering.py` enforces this with `ast`. Nothing below `modes` knows which mode is
running. The composition root (`api/compose.py`) names no adapter: each is found by name in an
entry-point group ([entry points](docs/reference/entry-points.md)). After changing entry points,
run `uv sync`.

## Invariants you must never break

Each is held in code and by a test. A change that weakens one is wrong even if the tests are
edited to pass.

1. **The evaluation is frozen.** The proposer's working copy holds only the surface and
   read-only evidence; the engine computes every diff; the benchmark and scorer hashes are
   re-verified before each stage. Never let an arm, a proposer or an adapter change a
   benchmark's cases, its scorer or the reward after declare
   ([frozen evaluation](docs/concepts/frozen-evaluation.md)).
2. **The proposer never sees the held-out set.** Held-out cells, `finalise` rows and cases
   routed away from the harness stay out of the working copy
   ([protocol](docs/concepts/protocol.md#the-proposers-isolation-boundary)).
3. **The spend cap holds.** Every cell, every proposer call and every classifier call reserves
   through the one choke point (`engine/runner.py`) before it starts and settles after. Nothing else touches the gate,
   and nothing can raise the cap ([spend](docs/concepts/spend.md)). A model price is never
   guessed: `services/metering.py` cites the page and date.
4. **A baseline and a noise reading come first**, and a winner must clear both bars and the
   held-out check ([selection](docs/concepts/selection.md)). A change to selection, noise or
   routing is proved by replaying saved ledgers before it is merged
   ([replay](docs/guides/replay.md)).
5. **Every attempt is one ledger row; a climb has exactly one terminal.** Refused, crashed,
   gated, timed-out, stopped and abandoned attempts are recorded too.
6. **A run is a replay.** A recorded cell is never run twice, a recorded proposal is never
   asked for again, an append-only file is never rewritten. An interrupted climb and an
   uninterrupted one write the same ledger ([resume](docs/concepts/state-machine.md#resume)).
7. **No credential is written** to a run directory, a variant, a trace or the ledger; the
   proposer never holds the key the agent and judge are billed to.

## Where things are

| Path | Holds |
|---|---|
| `src/auto_hillclimb/core/` | the declared types (`types.py`), the ports (`ports.py`), errors, rewards, aggregation, thresholds, routing, splits, carry-over arithmetic |
| `src/auto_hillclimb/engine/` | the state machine (`machine.py`), the arm check and freeze (`checks.py`), the choke point (`runner.py`) |
| `src/auto_hillclimb/strategies/` | the race and its statistics |
| `src/auto_hillclimb/services/` | budget, metering, ledger, sandbox, report, priors, traces |
| `src/auto_hillclimb/adapters/` | targets (`fake`, `hermes`), benchmarks (`fake`, `episodes`, `lab`, `terminal_bench`), proposers (`fake`, `claude_code`, `replay`), classifiers (`fake`), `common` |
| `src/auto_hillclimb/modes/` | workflow mode; replay and routing of recorded climbs |
| `src/auto_hillclimb/api/` | the CLI (`cli.py`), the composition root (`compose.py`), the `bench` commands |
| `tests/` | mirrors `src/`; `tests/docs/` holds the documentation tests |
| `examples/` | declarations: the fake climb and the live ones that were run |
| `docs/concepts/`, `docs/guides/`, `docs/reference/` | the documentation |
| `docs/notes/` | dated records of what live runs and self-improvement sessions found |
| `docs/architecture.html` | the historical design record (out of date in parts) |

Every package folder has a `CLAUDE.md` with Purpose, What lives here, Does not own, Allowed
imports and Status. Read the one for the folder you change.

## Conventions

- Python 3.12 or later, `from __future__ import annotations`, pydantic v2 models at every
  boundary (frozen where sensible), ports as `typing.Protocol`. Ruff line length 100; mypy
  strict.
- Comments only for a non-obvious invariant. No history in comments.
- Tests: one class per subject, methods named `test_given_<state>_when_<action>_then_<outcome>`,
  asserting full values.
- A file adapted from another project says so in one line. Nothing is imported from it.
- Optional extras: `[anthropic]` is the LAB judge's client; the core package installs and
  tests without it.
- A new config key, CLI flag, closed-vocabulary value or event must be added to the reference
  in the same change: `tests/docs` fails until it is. A new term is defined in the vocabulary
  page where it is first used.
- Plain, short sentences in docs and messages. No marketing.
