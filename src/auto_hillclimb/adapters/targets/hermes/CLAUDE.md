# adapters/targets/hermes/

## Purpose

The reference target adapter: the hermes agent (the public MIT project `NousResearch/hermes-agent`) as a `TargetAdapter`. One case is one turn of a hermes agent in a throwaway home, with hermes's file tools over the case folder.

## What lives here

- `surface.py`: the two surface files (`SOUL.md`, `config.yaml`) and the check a variant's `config.yaml` must pass.
- `source.py`: hermes source on the surface. The files a climb names under `hermes-src/`, the clone a source arm runs from, and hermes's own tests as the check of it.
- `adapter.py`: `HermesTarget`. Builds a variant, lays out the throwaway home, runs the child, reads usage, renders the deliverable, writes `trace.jsonl`, removes everything.
- `process.py`: the confined child: its own session, a deadline, the macOS sandbox profile, the guard scripts, the kill of the whole process tree.
- `driver.py`: one hermes turn in-process. It is run by the hermes environment's interpreter and is never imported by this package. After the turn it reports what became of the iteration budget and which files the loop's modules were loaded from.

## The surface, and what is outside it

| On the surface | Outside it (hermes's code) |
|---|---|
| `SOUL.md`: the persona, the head of the system prompt | the stock system text that follows it (finishing the job, parallel tool calls, the runtime block) |
| `config.yaml`: `platform_toolsets.cli` (`file`, optionally `todo`) and `agent.max_turns`, `agent.reasoning_effort` | every tool's name, description and argument shape; the loop; compression; the provider adapter |

The `agent` section may also hold keys named `budget_*` with plain values: hermes's own `budget_warning_ratio` and whatever a source arm adds under that name.

The rest of `config.yaml` is pinned (`pinned_config`): the model and provider, no borrowed logins, no session-title model call, no telemetry, no update check. A variant that changes a pinned section, adds a section (MCP servers, hooks, a terminal, another endpoint) or enables another toolset is refused at build. Skills are not on the surface in this build.

## Hermes source on the surface

A climb may put hermes source files on the surface. Its `include` then names them under `hermes-src/` (`hermes-src/agent/turn_iteration_prep.py`), and may hold a wildcard that permits a new file (`hermes-src/tests/agent/test_iteration_*.py`). `target_options.source_tests` names the hermes test files every source arm must keep passing, and `target_options.reference_files` names hermes files the proposer may read (`surface.reference: ["hermes-ref/**"]`).

| Step | What happens |
|---|---|
| Base arm built | each file named outright under `hermes-src/` is copied from the export into the variant root, and each reference file into `hermes-ref/` |
| Arm built | the files under `hermes-src/` that differ from the export are the arm's change. The export is cloned copy-on-write to `<run>/hermes-sources/<arm>/` (`cp -c` on macOS: about four seconds and next to no disk) and the changed files are laid over the clone. The export is never written to |
| Arm checked | `source_tests`, and any test file the arm adds or changes, run against the clone under the test environment's interpreter: no key, the loopback only, writes only to a throwaway folder (the sandbox profile, on macOS). A failure refuses the arm before any spend; a pass is written to the ledger row's `checks` |
| Arm run | the same driver, in the same environment, with the clone first on the import path. The driver says which files the loop's modules were loaded from, and a run whose modules did not come from the clone fails |

A clone is kept for the life of the run directory and reused while its changed files are the same.

## What a run reports

The driver reads these from the agent's own counters and transcript after the turn; none comes from the model's account of itself. They are in the trace's `outcome` record and in the report's `runs` table.

| Fact | Read from |
|---|---|
| `iterations`, `max_turns` | the agent's iteration budget |
| `budget_reached` | the turn's exit reason says the iterations ran out |
| `notice_shown` | a tool result of the turn carries a system notice about the iteration budget |
| `final_call`, `final_call_tools` | the tools the model called after the request hermes adds when the budget runs out |
| `first_write` | the model call, counted from one, that first called a file-writing tool |
| `deliverable_written` | a file exists under `output/` when the run ends |

The driver also reads the tokens of each model call off each response. When those add up to the store's totals, the run is priced call by call (`usage_rows: per_call` in the trace): a model priced by the length of each prompt cannot be priced from totals.

## How one case is run, and why not through `hermes chat`

Every `hermes` command that runs a turn (`chat`, `-q`, `-z`, `--format stream-json`) goes through hermes's gateway owner, and on macOS a client that finds no owner starts one as a launchd job (`hermes_cli/gateway_runtime_start.py`, `gateway_launchd_runtime.py`). The job is unloaded when it ends and is never written to `~/Library/LaunchAgents`, but it is still a process this adapter did not start and cannot be sure to stop. So the adapter does not use the command line. `driver.py` builds the agent the way hermes's own batch runner does (`AIAgent(...).run_conversation(...)`): one process, no gateway, nothing registered. It uses hermes's own config loader, provider resolver, session store and stream records.

## Running it

Hermes needs Python 3.14 and its own environment. The location of a hermes checkout is a fact about the machine and is never written in this repository: it comes from `AUTO_HILLCLIMB_HERMES_SRC`.

```
CACHE=~/.cache/auto-hillclimb
mkdir -p $CACHE/hermes-src
git -C "$AUTO_HILLCLIMB_HERMES_SRC" archive HEAD | tar -x -C $CACHE/hermes-src
cd $CACHE/hermes-src && UV_PROJECT_ENVIRONMENT=$CACHE/hermes-env \
    uv sync --frozen --no-dev --extra anthropic --python 3.14
```

That is an export, not the checkout: nothing is installed into the checkout, on `PATH` or into `~/.hermes`. About 137 MB for the environment and 348 MB for the export. `AUTO_HILLCLIMB_HERMES_PYTHON` and `AUTO_HILLCLIMB_HERMES_EXPORT` name other locations.

A climb that changes hermes source also needs an environment hermes's tests run in. It holds the locked dependencies and pytest, and not hermes itself: the tests import hermes from the clone.

```
cd $CACHE/hermes-src && uv export --frozen --no-emit-project --extra anthropic --group dev \
    --no-hashes -o /tmp/hermes-test-requirements.txt
uv venv $CACHE/hermes-test-env --python 3.14
uv pip install --no-deps -r /tmp/hermes-test-requirements.txt \
    --python $CACHE/hermes-test-env/bin/python
```

About 210 MB. `AUTO_HILLCLIMB_HERMES_TEST_PYTHON` names another location. Never import hermes with your own home as `HOME`: importing it creates `~/.hermes`.

## Rules

- The key is read from this process's environment and handed to the child's environment. No `.env` is written: the home, the variant, the case folder and the trace never hold it. Anything the run wrote that contains a credential's value has it replaced.
- The throwaway root is made outside the run directory, owner-only, and deleted in a `finally`. A root left by a killed process is swept by the next run (`sweep_stale_roots`).
- The child's `HOME` is inside the root too, so `~` never means the person's home.
- On macOS the child runs under `sandbox-exec`: it can write only its root and `output/`, read nothing under `/Users` except what it is given (so not the benchmark's rubric, other runs or the person's files), use the network on port 443 only, and not execute `launchctl`, `crontab`, `osascript`, `security` and their like. The same programs are shadowed on `PATH`; a call is recorded and fails the cell.
- hermes ends its own turn (`run_budget_seconds`) a little before the adapter's deadline; the adapter kills the whole session a little before the engine's timeout.
- Usage is the per-model rows of the home's `state.db`, checked against the totals the driver reports, and priced by this project's meter. hermes's own estimate is kept in the trace only.
- hermes's file tools write text. The agent writes a `.docx` deliverable as markdown (`<name>.docx.md`), and the adapter renders it after the run with the shared renderer (`adapters/common/docx.py`). The trace's `converted_to_docx` lists each one.

## Allowed imports

`core` and this package's own modules. `driver.py` reaches hermes only through `importlib`, inside the hermes environment.

## Status

M5: built; a baseline and one arm run live on one LAB task. Since then: hermes source on the surface, with hermes's own tests as the arm check, and the iteration-budget facts.
