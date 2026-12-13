# Entry-point groups

The composition root (`api/compose.py`) names no adapter. A declaration's `target`,
`benchmark`, `proposer` and `failure_routing.classifier` are looked up by name in four
entry-point groups, interactive steering's `--owner` in a fifth, auto steering's `--driver` in a sixth and an interactive climb's `user` in a seventh, and what an entry names is a factory called with the climb (a driver's: the goal) and the meter
([ports](ports.md#factories)). This package registers its own adapters the same way, in its
`pyproject.toml`; another distribution installed beside it registers its own under the same
groups. `tests/docs/test_docs.py` checks this page against `pyproject.toml`.

| Group | Declaration key | Options key | Factory returns |
|---|---|---|---|
| `auto_hillclimb.targets` | `target` | `target_options` | `TargetAdapter` |
| `auto_hillclimb.benchmarks` | `benchmark` | `benchmark_options` | `BenchmarkAdapter` |
| `auto_hillclimb.proposers` | `proposer` | `proposer_options` | `Proposer` |
| `auto_hillclimb.failure_classifiers` | `failure_routing.classifier` | `failure_routing.classifier_options` | `FailureClassifier` |
| `auto_hillclimb.owners` | none: `interactive --owner NAME:ARG` | the text after the colon | `OwnerSimulator` |
| `auto_hillclimb.drivers` | none: `auto --driver NAME:ARG` | the text after the colon | `Driver` |
| `auto_hillclimb.users` | `user` (mode `interactive` only) | `user_options` | `UserSource` |

An owner factory takes a third argument, the text after `NAME:` (`OwnerFactory`). A driver
factory is called with the goal instead of a climb, the meter, and that text (`DriverFactory`).

## Registered by this package

| Group | Name | Factory |
|---|---|---|
| `auto_hillclimb.targets` | `fake` | `auto_hillclimb.adapters.targets.fake:create` |
| `auto_hillclimb.targets` | `fake_graph` | `auto_hillclimb.adapters.targets.fake_graph:create` |
| `auto_hillclimb.targets` | `hermes` | `auto_hillclimb.adapters.targets.hermes:create` |
| `auto_hillclimb.targets` | `nib` | `auto_hillclimb.adapters.targets.nib:create` |
| `auto_hillclimb.targets` | `openclaw` | `auto_hillclimb.adapters.targets.openclaw:create` |
| `auto_hillclimb.targets` | `pi` | `auto_hillclimb.adapters.targets.pi:create` |
| `auto_hillclimb.targets` | `rlm` | `auto_hillclimb.adapters.targets.rlm:create` |
| `auto_hillclimb.benchmarks` | `attacks` | `auto_hillclimb.adapters.benchmarks.attacks:create` |
| `auto_hillclimb.benchmarks` | `env_spec` | `auto_hillclimb.adapters.benchmarks.env_spec.factory:create` |
| `auto_hillclimb.benchmarks` | `episodes` | `auto_hillclimb.adapters.benchmarks.episodes:create` |
| `auto_hillclimb.benchmarks` | `fake` | `auto_hillclimb.adapters.benchmarks.fake:create` |
| `auto_hillclimb.benchmarks` | `lab` | `auto_hillclimb.adapters.benchmarks.lab.factory:create` |
| `auto_hillclimb.benchmarks` | `terminal_bench` | `auto_hillclimb.adapters.benchmarks.terminal_bench.factory:create` |
| `auto_hillclimb.benchmarks` | `thread_suite` | `auto_hillclimb.adapters.benchmarks.thread_suite:create` |
| `auto_hillclimb.proposers` | `fake` | `auto_hillclimb.adapters.proposers.fake:create` |
| `auto_hillclimb.proposers` | `claude_code` | `auto_hillclimb.adapters.proposers.claude_code:create` |
| `auto_hillclimb.proposers` | `replay` | `auto_hillclimb.adapters.proposers.replay:create` |
| `auto_hillclimb.proposers` | `operator` | `auto_hillclimb.adapters.proposers.operator:create` |
| `auto_hillclimb.failure_classifiers` | `fake` | `auto_hillclimb.adapters.classifiers.fake:create` |
| `auto_hillclimb.owners` | `agent` | `auto_hillclimb.adapters.owners.agent:create` |
| `auto_hillclimb.owners` | `scripted` | `auto_hillclimb.adapters.owners.scripted:create` |
| `auto_hillclimb.drivers` | `agent` | `auto_hillclimb.adapters.drivers.agent:create` |
| `auto_hillclimb.drivers` | `scripted` | `auto_hillclimb.adapters.drivers.scripted:create` |
| `auto_hillclimb.users` | `agent` | `auto_hillclimb.adapters.users.agent:create` |
| `auto_hillclimb.users` | `golden` | `auto_hillclimb.adapters.users.golden:create` |

What each needs and reads: [bundled adapters](adapters.md).

## Registering your own

```toml
[project.entry-points."auto_hillclimb.targets"]
myharness = "auto_hillclimb_myharness:create"

[project.entry-points."auto_hillclimb.benchmarks"]
mytasks = "auto_hillclimb_mytasks:create"
```

Rules the composition root applies, before anything is built:

- Every name the declaration gives is looked up first, so a wrong name costs nothing.
- A name nobody registered is refused with the list of registered names.
- Two distributions registering one name with different factories are refused: which would
  run is not left to install order.
- An entry that cannot be loaded, or that does not name a callable, is refused with the
  error.
- After a change to entry points, reinstall the distribution (`uv sync`) so they are seen.

## Prices

The composition root builds one `PriceTableMeter` for every factory: the published prices in
`services/metering.py`, plus a play-money row for `fake-model`. A declaration cannot add a
price; an adapter on a model the table does not list reports `cost_usd` itself
([spend](../concepts/spend.md#prices)).
