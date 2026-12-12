# Contributing

Thank you for helping. [AGENTS.md](AGENTS.md) is the contributor's guide, for people and
coding agents alike: the checks, the layering, the seven invariants and the conventions. Read
it first, then the `CLAUDE.md` of the folder you change.

## Before you open a pull request

Run [the checks](AGENTS.md#commands), in order. CI runs the same commands on Linux and macOS
([checks.yml](.github/workflows/checks.yml)).

- One change per pull request, with the test that holds it.
- A new config key, CLI flag, closed-vocabulary value or event goes into the reference in the
  same change: `tests/docs` fails until it does.
- A change to selection, noise or routing is proved by replaying saved run directories before
  it is merged ([replay](docs/guides/replay.md)): say in the pull request what replay showed.
- No live inference in tests, and no key, network or target harness needed by any test
  outside the `docker` marker.

## Adding an extension

Adapters are found by name through entry-point groups, so most extensions need no change to
the loop. What to edit for each kind:

| To add | Found by | Edit |
|---|---|---|
| a target, benchmark, proposer, failure classifier, owner simulator or driver | its entry-point group ([entry points](docs/reference/entry-points.md)) | the adapter module with a `create` factory; one line in `pyproject.toml` (then `uv sync`); its row in `docs/reference/entry-points.md` and `docs/reference/adapters.md`; its folder's `CLAUDE.md`; the adapters row of `AGENTS.md`. Guides: [target](docs/guides/target-adapter.md), [benchmark](docs/guides/benchmark-adapter.md), [proposer](docs/guides/proposer.md) |
| a benchmark with `bench fetch`, `check` or `score` | `api/bench.py` | its `add_commands` and the handler; `docs/reference/cli.md` |
| a topology | the `Topology` literal | `core/climb.py`, `strategies/<name>.py`, `steering/strategy.py`, `docs/reference/vocabularies.md`, `docs/concepts/topologies.md` |
| a route | the `Route` literal | `core/climb.py`, `core/routes.py`, `steering/routes.py`, `docs/reference/vocabularies.md`, `docs/concepts/routes.md` |
| a kind of steering | one command module | `steering/<name>.py`, `api/<name>.py` with `add_commands`, one entry in `api/cli.py`'s registrations, `docs/concepts/steering.md`, `docs/reference/cli.md` |
| a reward | `core/reward.py` | the class and its entry in the `REWARDS` mapping, `docs/reference/vocabularies.md` |
| a CLI command or flag | its command module | `docs/reference/cli.md` (checked against the parser) |
| a climb config key | the model in `core/climb.py` | its default, `_LATER_FIELDS` when it has one (or old run directories stop resuming), `docs/reference/config.md` |
| a closed-vocabulary value or an event | the literal or the `event(...)` call | `docs/reference/vocabularies.md` |

A new adapter keeps to the contract its port states (`core/ports.py`). The shared contract
tests in `tests/contracts/` (`TargetContract`, `ProcessTargetContract`, `BenchmarkContract`,
`ProposerContract`) hold what every adapter of a kind must do: subclass the one for your
adapter's kind with a kit that builds it, as [writing a target adapter](docs/guides/target-adapter.md)
shows, and run it beside your adapter's own tests.

## Credits and licence

A file adapted from another project says so in one line, with that project's licence. By
contributing you agree that your contribution is licensed under the [MIT licence](LICENSE).
