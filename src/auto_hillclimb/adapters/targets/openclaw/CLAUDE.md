# adapters/targets/openclaw/

## Purpose

The openclaw agent (the public MIT project `openclaw/openclaw`) as a `TargetAdapter`. One case is one `openclaw agent exec` turn: openclaw's embedded runner, no gateway, its file tools over the case folder, in a throwaway root.

## What lives here

- `surface.py`: the surface files (`AGENTS.md`, optional `SOUL.md` and `TOOLS.md`, `openclaw.json`) and the check a variant's `openclaw.json` must pass.
- `adapter.py`: `OpenclawTarget`, a `ProcessTarget` (`adapters/common/process_target.py`). Builds a variant, lays out the throwaway root, lays the instruction files into the case folder, runs the child, reads usage and the transcript, renders the deliverable, writes the trace beside the case folder (`trace_file`: `<cell>.trace.jsonl`, never inside it), removes everything.
- `usage.py`: the `--json` envelope and the agent store's transcript read into usage rows and trace records.
- `factory.py`: `create`, and where Node and openclaw are found.
- The confined child and the deliverable finishing are shared: `adapters/common/process.py` and `adapters/common/deliverables.py`.

## The surface, and what is outside it

| On the surface | Outside it (openclaw's code) |
|---|---|
| `AGENTS.md`, `SOUL.md`: openclaw's workspace bootstrap files, injected into its system prompt; `TOOLS.md`: notes on the tools, appended to the laid `AGENTS.md` under `## Tools` / `### Local notes (migrated from TOOLS.md)`, as openclaw's own `doctor` merges one (openclaw no longer reads `TOOLS.md`) | openclaw's stock system text, every tool's name, description and argument shape, the loop, compaction, the provider adapter |
| `openclaw.json`: `tools.allow` (a subset of `ls`, `read`, `write`, `edit`, `apply_patch`, always with `read`) and `agents.defaults.thinkingDefault` | everything else in an openclaw config |

The rest of `openclaw.json` is pinned (`pinned_config`): no update check on start, no feature statistics, no import of a login shell's environment, no plugin but the providers' (`plugins.allow`: openclaw enables most of its bundled plugins by default, even under `--isolated`, and they add skills such as `browser-automation` and a `skills_read` tool), no memory plugin, no bundled skills and no skill watcher, no tool search (`tools.toolSearch: false`: without it openclaw puts `tool_search`, `tool_describe` and `dispatch_action` beside the allowed tools), the `coding` tool profile with a deny list (`exec`, `process`, `code_execution`, `secrets`, the web tools, `browser`, `gateway`, `cron`, `bundle-mcp`), file tools confined to the workspace, openclaw's own sandbox off (this adapter's is the boundary). A variant's skills (`skills/<name>/`, checked by `adapters/common/skills.py`) are copied to the run's root and named in the overlay as `skills.load.extraDirs` (`OpenclawHome.overlay_for`); bundled skills stay off (`allowBundled: []`), the state folder and `HOME` are fresh, and a case folder that holds `skills/` or `.agents/skills/` (which openclaw reads above every other source) is refused before the run. A variant that changes a pinned key, adds a top-level key (MCP servers, plugins, hooks, channels, a gateway, models, another endpoint) or allows another tool is refused at build. A base home that says too much fails the climb.

`openclaw.json` is not openclaw's config file here: it is handed to the run as `--config-override` on top of `agent exec --isolated`, which reads no ambient config and loads no installed plugin (bundled plugins are another matter: see `plugins.allow` above).

Components (`COMPONENTS` in `surface.py`, `components()`): `agents`, `soul`, `tool_notes` (instruction: `AGENTS.md`, `SOUL.md`, `TOOLS.md`), `tools` (tool_set: `tools.allow` of `openclaw.json`), `thinking` (config: `agents.defaults.thinkingDefault`), `skills` (skill: `skills/**`), `memory` (memory_seed, `per_cell`: `memory/*.md`, appended to the `AGENTS.md` laid into the case folder for each run). A config file holding two axes is split by key; its declaration-owned and pinned keys are listed on the `config` component.

## How one case is run

```
<root>/home/        HOME and TMPDIR for the child
<root>/state/       --state-dir and OPENCLAW_STATE_DIR: openclaw's agent store
<root>/guard/       the scripts that shadow launchctl and its like
<root>/task.txt     --message-file

node openclaw.mjs agent exec --isolated --json --message-file <root>/task.txt
    --cwd <case folder> --state-dir <root>/state --model <provider>/<model>
    --code-mode direct --timeout <s> --config-override <openclaw.json>
```

`--cwd` is both the agent's workspace and its tools' working folder, and openclaw reads the bootstrap files from the workspace. So the variant's `AGENTS.md` (with `TOOLS.md` and the memory notes appended) and `SOUL.md` are copied into the case folder before the run and removed after it, whatever happened. A case folder that already holds any file openclaw injects (`WORKSPACE_FILES`: `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `USER.md`, `BOOTSTRAP.md`, `MEMORY.md`) is refused: openclaw would read the case's file as the agent's instructions.

`--code-mode direct` keeps the file tools exposed to the model as tools; a run whose envelope says code mode engaged fails.

The child's environment, beside `HOME`, `TMPDIR`, `OPENCLAW_STATE_DIR`, `PATH` (guard, Node's folder, `/usr/bin:/bin`), `LANG` and the key:

| Variable | Why |
|---|---|
| `OPENCLAW_NODE_UPDATE_RESPAWNED=1` | openclaw's launcher otherwise looks for, and may download, another Node and re-runs itself under it |
| `OPENCLAW_NO_RESPAWN=1` | no re-run to add certificate settings |
| `NODE_DISABLE_COMPILE_CACHE=1` | no compile cache written, and no re-run to set one up |
| `OPENCLAW_NO_AUTO_UPDATE=1`, `DO_NOT_TRACK=1` | no update check and no statistics, whatever a later openclaw defaults to (both live on the gateway's path today, which this run never takes) |

openclaw borrows another program's login when its environment holds no key (the `claude` command line's, among others). The key is always set here, the restricted `PATH` holds no such program, and the sandbox's read rule keeps the person's home out of reach. `--auth-env-only` would say the same outright, but openclaw refuses it beside `--config-override`, which the tool allow-list needs.

## What a run reports

| Fact | Read from |
|---|---|
| `steps`, `repeated_tool_calls`, `tool_errors`, `tool_errors_unrecovered`, `errors_dropped`, `claimed_done_after_error`, `model_calls` | the transcript, as trace records (`adapters/common/trace.py`) |
| `assistant_turns`, `tool_calls`, `tool_failures` | the envelope (`assistantTurns`, `toolSummary`) |
| `deliverable_written` | a file exists under `output/` when the run ends |
| `depth`, `fan_out`, `nested_calls`, `nested_cost_usd`, `stopped_at_cap`, `recovered_from_tool_error` | mode `auto` only: the flat loop facts (`core/loop.py`, one agent at depth 1, the calls the store holds) and the recovery facts of the trace |

Modes (`modes()`): `workflow`, `interactive` and `auto`. In `interactive` (`converse`) a case is a conversation, follow-ups only: the opening is the first `agent exec` turn and each follow-up one more turn in a root of its own, given the conversation so far in its message (`carried`), because `agent exec` starts a new session on every run and cannot resume one; the instruction files stay laid and `output/` carries over; no question or approval reaches the user (`ask_user` is not offered under `agent exec`; no allowed tool asks for approval); the `outcome` record adds `turns` and `ended`. In `auto` openclaw's own tool loop is the cell, as in `workflow`: one `agent exec` turn, its calls made inside the child, so the cell is reserved as one and watched against its ceiling. `run_mode` comes from `Climb.mode` (`factory.py`).

A failed turn's error is openclaw's own message (the envelope's `error.message`) followed by what the provider answered (`; the provider said: ...`), read from the failed call's `errorMessage` in the store: openclaw rewords a provider's refusal, so a 401 reads only as "Couldn't sign in to the AI service" in the envelope.

Usage is one row per model call, from the `usage` of each assistant message in the agent store (`<state>/agents/*/agent/openclaw-agent.sqlite`, `transcript_events`). The envelope's totals are the cross-check (`usage_agrees` in the trace's `outcome`) and the fallback when the store cannot be read. openclaw may store a large event compressed (`event_zstd`: a large tool result, for one); it is read with the first zstd reader this machine has (`zstd_reader`): Python's `compression.zstd` (3.14), the `zstandard` package when installed, else the `zstd` command on `PATH` (one short process per event; none of the three is a dependency). A message event it could not read is counted (`transcript_unreadable`), and with no reader the trace's `outcome` says how to get one (`transcript_unreadable_fix`). Only message events are read (`message_role` set): the system prompt is stored compressed on every run and holds no usage. openclaw's own cost estimate (`costUsd`) is kept in the trace only. The cost ceiling is watched from the store while the run goes.

## Running it

openclaw needs Node 24.16 or later (below 25), or 26.1 or later, and is about 300 MB installed. Where they are is a fact about the machine: `AUTO_HILLCLIMB_OPENCLAW_NODE` and `AUTO_HILLCLIMB_OPENCLAW_ENTRY`, else under `~/.cache/auto-hillclimb/`:

```
# a Node of a supported version, unpacked (not installed) to ~/.cache/auto-hillclimb/openclaw-node/
uv run auto-hillclimb target fetch openclaw --ref <version>
```

`target fetch` runs the npm beside that Node with its folder first on `PATH`: npm is a script that runs under whichever `node` `PATH` finds first, so calling `openclaw-node/bin/npm` by its path alone installs under the machine's own Node (a 23.x one warns `EBADENGINE` for openclaw's packages). By hand, with `CACHE=~/.cache/auto-hillclimb`: `PATH=$CACHE/openclaw-node/bin:$PATH npm install --prefix $CACHE/openclaw --ignore-scripts --no-audit --no-fund openclaw@<version>`.

`--ignore-scripts` because nothing of openclaw needs to run at install time for `agent exec`; check that against the version installed. Never run `openclaw onboard`, `openclaw gateway` or `openclaw daemon` for this adapter: they write `~/.openclaw` and can register a launchd job.

Before any real call, run `examples/openclaw_smoke/probe_fake_key.py`: the real launcher through this adapter with a key that cannot work, and a before-and-after reading of launchd, the login agents folder, the crontab, the processes and the temp folder.

## Rules

- The key (`ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with `provider: openai`; never both) is read from this process's environment and handed to the child's environment only. The variant, the root, the case folder and the trace never hold it; anything the run wrote that contains a credential's value has it replaced.
- The throwaway root is made outside the run directory, owner-only, and deleted in a `finally`; a root left by a killed process is swept by the next run (`sweep_roots`).
- On macOS the child runs under `sandbox-exec`: it can write only its root and `output/`, read nothing under `/Users` except the case folder, Node, openclaw's package and the `node_modules` folder npm installed it in (its dependencies sit beside it, not inside it: `package_roots`), use the network on port 443 only, and not execute `launchctl`, `crontab`, `osascript`, `security` and their like. The same programs are shadowed on `PATH`; a call is recorded and fails the cell.
- openclaw ends its own turn (`--timeout`) a little before the adapter's deadline; the adapter kills the whole session a little before the engine's timeout.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- proved offline (real program probed): the whole adapter against a stand-in launcher that mirrors openclaw 2026.12.1's shapes (its tests and a whole climb on the fake benchmark), on either provider (`provider: openai` gives openclaw `openai/<model>` and `OPENAI_API_KEY`); and the fake-key probe with the real openclaw 2026.12.1 on `anthropic`: 5 of 5 runs reached Anthropic under the sandbox and were refused (401), nothing left or registered.
- proved offline (real program probed): modes `auto` and `interactive`, against the stand-in launcher; each turn is the same `agent exec` turn as in `workflow`, probed with a fake key, and two runs on one retained state folder were seen to store two unrelated sessions (no resume).
- planned: the fake-key probe on `openai`; a live smoke climb. What it must still confirm is listed in `docs/notes/openclaw-adapter.md`.
