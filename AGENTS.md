# AGENTS.md

Context for coding agents working in this repository. People read it too.

`auto-hillclimb` is an auto hill-climb loop for agent harnesses: declare a climb, score the
baseline twice, then epochs of propose, check, build, spike run, full run, select and
record, under a hard spend cap, ending in exactly one terminal. Call it a **loop**; the thing
it improves is a **harness**. Documentation starts at [docs/index.md](docs/index.md); terms
are defined in [docs/concepts/vocabulary.md](docs/concepts/vocabulary.md). Before 1.0, names
and config keys may change.

## Run a climb

Asked to improve a harness ("improve <target> on <tasks>")? Follow
[climb hermes](docs/guides/quickstart-hermes.md) top to bottom; its offline rehearsal is run
by `tests/docs`. Every step is one command with an exit code
([exit codes](docs/reference/cli.md#exit-codes)):

```bash
uv sync
uv run auto-hillclimb target fetch hermes --ref REF               # fetch the harness
uv run auto-hillclimb doctor --target hermes --benchmark fake     # 8: each FAIL names its fix
# declare: climb.yaml, cases.yaml, brief.md (the guide shows each)
uv run auto-hillclimb interactive climb.yaml --runs-dir runs &    # run: spends, under the cap
uv run auto-hillclimb status runs/<climb id> --wait               # 6: asks wait; 7: wait again
uv run auto-hillclimb asks runs/<climb id> --json                 # show the person each ask
uv run auto-hillclimb decide runs/<climb id> <ask>=<answer>       # record the person's answer
uv run auto-hillclimb interactive runs/<climb id> &               # resume; wait again
uv run auto-hillclimb report runs/<climb id>
```

- Rehearse on the fake target first; it costs nothing.
- Never start a live run unless asked, and keep the cap you were given
  ([running live safely](docs/guides/running-live.md)). A live run needs the provider's key in
  the shell (`ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with `provider: openai`); the LAB
  judge also needs `uv sync --extra anthropic`.
- Never answer a review or a release for the person: show them the asks and the diffs,
  and record their answers with `decide`.

Skills for the coding agent that operates the loop, in `.claude/skills/` (Claude Code loads
them; any agent can read them):

- [climb](.claude/skills/climb/SKILL.md): operate a climb end to end: fetch, doctor, run, wait, asks, decide, resume, report, replay, release.
- [author-climb](.claude/skills/author-climb/SKILL.md): write a climb: benchmark, frozen case set, grouped held-out split, bars, one axis per arm, a priced cap.
- [operator-propose](.claude/skills/operator-propose/SKILL.md): write an epoch's arms by hand when `proposer: operator`, hand them in, resume.
- [fix-the-loop](.claude/skills/fix-the-loop/SKILL.md): fix a loop bug a climb exposed: failing test first, a branch, the four checks, the replay check.
- [upstream-pr](.claude/skills/upstream-pr/SKILL.md): a confirmed winner to a draft pull request on the harness's repository, posted only on a person's yes.

- Fix the loop only between climbs, on a branch, with the four checks ([Commands](#commands))
  and the replay check ([fix-the-loop](.claude/skills/fix-the-loop/SKILL.md)). Never patch the
  loop under a running climb, and never change a climb's inputs mid-climb (`ClimbDrift`).

Asked to change the loop itself? Read on.

## Where things are

| Path | Holds |
|---|---|
| `src/auto_hillclimb/core/` | the declaration (`climb.py`) and the records a climb writes (`records.py`), both re-exported by `types.py`; the ports (`ports.py`), errors, rewards, aggregation, thresholds, failure routing, routes, splits, carry-over arithmetic, attacks, the renamed names (`legacy.py`), the owner's and auto steering's records, the arms race's records |
| `src/auto_hillclimb/engine/` | the state machine (`machine.py`), the arm check and freeze (`checks.py`), the choke point (`runner.py`) |
| `src/auto_hillclimb/strategies/` | the topologies (`race`, `line`, `archive`, `frontier`), the keep rule, the parent draw and the statistics |
| `src/auto_hillclimb/services/` | budget, metering, ledger, sandbox, report, priors, traces, capture, release, failure routing over a recorded climb (`routing.py`), the run directory's lineage (`lineage.py`), the runs folder's guards (`standing.py`), the owner's record (`decisions.py`), a goal's folder (`goals.py`), public issues as trace lines (`issues.py`) |
| `src/auto_hillclimb/adapters/` | targets (`fake`, `fake_graph`, `hermes`, `nib`, `openclaw`, `pi`, `rlm`), benchmarks (`attacks`, `env_spec`, `episodes`, `fake`, `lab`, `terminal_bench`, `thread_suite`), proposers (`claude_code`, `fake`, `operator`, `replay`), failure_classifiers (`fake`), owners (`scripted`, `agent`), drivers (`scripted`, `agent`), users (`golden`, `agent`), and `common`, the code more than one adapter shares; each agent that calls a model keeps its prompts as Markdown templates in a `prompts/` folder beside its module, with a `README.md` |
| `src/auto_hillclimb/steering/` | workflow, interactive and auto steering; `widen` (`widen.py`); the red and blue routes; the arms race; replay of recorded climbs |
| `src/auto_hillclimb/api/` | the CLI (`cli.py`), the composition root (`compose.py`), one module per command group (`interactive.py`, `auto.py`, `arms_race.py`, `bench.py`, `issues.py`, `widen.py`, …) |
| `tests/` | mirrors `src/`; `tests/docs/` holds the documentation tests |
| `examples/` | declarations: the fake climb, the live ones that were run (`finish_the_work/`, the climbs of [pre-flight 1](docs/notes/preflight-1.md)) and ones written to be run |
| `.claude/skills/`, `CLAUDE.md` | the operator skills, and the root `CLAUDE.md` that imports this file and states the operator's non-negotiables |
| `docs/concepts/`, `docs/guides/`, `docs/reference/` | the documentation |
| `docs/notes/` | dated records of what live runs and self-improvement sessions found |
| `docs/architecture.html` | architecture as built, one HTML page (`tests/docs/test_architecture_page.py` holds it to the code); `docs/notes/architecture-draft-2.html` is the pre-code design record |

Every package folder has a `CLAUDE.md` with Purpose, What lives here, Does not own, Allowed
imports and Status (in the five status words of the
[vocabulary](docs/concepts/vocabulary.md)). Read the one for the folder you change.

## Commands

The checks CI runs ([checks.yml](.github/workflows/checks.yml), on Linux and macOS with
Python 3.12), in order. Run all of them before you push.

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest -m "not docker"
```

- `uv run pytest tests/docs` checks the documentation against the code (links, runnable
  examples, the config, CLI, run-directory and vocabulary references).
- Tests that need a Docker daemon are marked `docker`: CI deselects them, and they skip on a
  machine without one. Run them with `uv run pytest -m docker`. No other test needs a network,
  a key or a target harness.
- `uv run auto-hillclimb run examples/fake_climb.yaml --runs-dir /tmp/runs` runs a whole climb
  offline in a few seconds.

## Layering

Imports point down only:

```
api  →  steering  →  engine · strategies · services · adapters  →  core
```

| Layer | May import |
|---|---|
| `core` | nothing internal |
| `engine` | `core` |
| `strategies` | `core` |
| `services` | `core`, and other services |
| `adapters` | `core` and `adapters/common`; an adapter never imports another adapter |
| `steering` | `core`, `engine`, `strategies`, `services` |
| `api` | everything (the composition root) |

`tests/test_layering.py` enforces this with `ast`. Nothing below `steering` knows who steers the
climb. The composition root (`api/compose.py`) names no adapter: each is found by name in an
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
3. **The spend cap holds.** Every cell, every proposer, classifier, driver and simulated owner call reserves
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
- A new `Climb` field with a default is added to `_LATER_FIELDS` in `core/climb.py` (a new
  `Budget` field to the pops in `Climb.fingerprint`), so run directories written before it keep
  their fingerprint and still resume; `tests/core/test_types.py::TestFingerprintStability`
  fails until it is.
- A stored name (a key, a value, a file) or a command is renamed by adding a row to
  `RENAMED` in `core/legacy.py` and the [renamed names](docs/reference/deprecated-names.md)
  page: the old spelling still reads, a hash is taken over the old spelling, and the golden
  files in `tests/integration/golden/old-names/` must still load, hash and replay as recorded.
- A prompt an agent of the loop sends is a template in its `prompts/` folder, not a string in
  code; a change to what it sends updates its golden prompt in `tests/adapters/golden_prompts/`
  (the AI user, the model owner and driver, the LAB judge) in the same change.
- Plain, short sentences in docs and messages. No marketing.
