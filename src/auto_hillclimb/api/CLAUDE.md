# api/

## Purpose

The command line and the composition root: the one place that builds adapters, each found by name through an entry-point group.

## What lives here

- `command.py`: how a command module registers: one `add_commands(commands)` that adds its parsers and sets each one's handler (`set_defaults(handler=...)`, arguments to exit code); `UsageError` for arguments the command cannot run with; `ExitCode`, every exit code the command line uses (one table with `docs/reference/cli.md`); `add_json_flag` and `write_json`, the `--json` flag of a read-only command and its one document (`docs/reference/json-output.md`).
- `cli.py`: `main` (the parser, each module's `add_commands` in turn, the handler, error reporting) and the commands with no module of their own: `run`, `halt`, `window`, `report`, `replay`, `route`, `priors`, `outcome`, `release-check`, `import-traces`, `capture`. Every command and flag is in `docs/reference/cli.md`.
- `status.py`: `status`, the operator's read-only view of where a climb is (`services/status.py`), or of every climb under a runs folder.
- `propose.py`: `propose`, the operator hands in an epoch the `operator` proposer handed it.
- `interactive.py`: the interactive steering's commands (`interactive`, `asks`, `decide`, `tell`, `arm`, `try`, `approve`, `redirect`), registered by its `add_commands`.
- `widen.py`: `widen <run_dir> --id NEW [--case ID ...]`, a child climb that checks a narrowed climb's winner on a wider case set (`steering/widen.py`), registered by its `add_commands`.
- `auto.py`: auto steering's command (`auto <goal.yaml> --driver NAME:ARG`), registered by its `add_commands`; it builds each climb's adapters and holds the lock around it.
- `arms_race.py`: `auto-hillclimb arms-race <race.yaml> --runs-dir DIR` (`--races-dir`, the earlier spelling, still works), registered by its `add_commands`; loads the race declaration and composes each leg.
- `bench.py`: the `bench` commands: fetch a benchmark's tasks (`lab`, `terminal-bench`); check a scorer with no agent (`terminal-bench`, `env_spec`); judge one stored run under a spend cap (`lab`), with an estimate first and no call when the estimate is over the cap. With `doctor.py`, `target.py` and `targets.py`, one of the four modules here that name adapters.
- `targets.py`: what each bundled process target needs on this machine (`PROCESS_TARGETS`): the paths its factory looks for, read from the factory itself, its Node versions, the version it was proved on, its fake-key probe. Read by `doctor` and `target fetch`.
- `doctor.py`: `doctor`, the read-only check of this machine for a target, a benchmark and a proposer (`claude_code`: its program on PATH, never started), each failure with the command that fixes it; it reads a `Machine` a test can replace.
- `target.py`: `target fetch`, a process target exported at a pinned ref into `<cache>/targets/<name>/<ref>/` in the layout its factory looks for, its environment installed, the default paths linked to it; from a URL only that one commit is fetched (`_fetch_one`: one commit deep; a short commit id is first resolved in a history of commits alone, `--filter=tree:0`), and each phase is said on stderr as it starts; the install and build steps go through `RUN`, which a test replaces. pi's and openclaw's npm runs under the target's own Node (`_npm`: the npm beside it, with its folder first on `PATH`), found as `doctor` finds it.
- `issues.py`: `import-issues`, a public repository's issues read with `gh` (`gh issue list`, `gh issue view`) or, without it or when it fails, GitHub's REST API by GET with no token; never a write to GitHub. `_gh_runner` and `_get` are what a test replaces; the lines are `services/issues.py`'s.
- `compose.py`: loads a climb declaration and builds the adapters it names. It imports no adapter: each is looked up by name in one of six entry-point groups (`auto_hillclimb.targets`, `.benchmarks`, `.proposers`, `.failure_classifiers`, `.owners`, `.drivers`; see `docs/reference/entry-points.md`), and the factory found is called with the climb (or goal) and the meter. An unknown name is refused with the registered names.

## Does not own

- Any behaviour of the loop.

## Allowed imports

Everything.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `run`, `report`, `bench fetch`, `bench score lab`.
- run on live records: `replay`, `triage`, `priors`, `report --compare`.
- proved offline: `status`, `doctor` (against a stand-in machine), `target fetch` (from a local repository, its install steps recorded, not run), `interactive` and its commands, `auto`, `arms-race`, `halt`, `window`, `outcome`, `release-check`, `import-traces`, `capture`, `import-issues` (one real read of a public repository by the REST API), `widen`, `bench check` (terminal-bench: real tasks and containers, no agent; environments: against a stub).
