# adapters/targets/pi/

## Purpose

The pi target adapter: the pi coding agent (the public MIT project `earendil-works/pi`) as a `TargetAdapter`. One case is one `pi --mode json` run in a throwaway agent folder, with pi's file tools over the case folder.

## What lives here

- `surface.py`: the surface files (`APPEND_SYSTEM.md`, `SYSTEM.md`, `settings.json`) and the check a variant's `settings.json` must pass (`pinned_settings`).
- `usage.py`: pi's JSON event stream read into trace records, usage rows and counts (`StreamReader`), and the session file read into usage rows (`session_usage`); a `system` record's `text` is the message's `content` and its named `sections` in order (pi keeps the prompt in `sections`), `removed_sections` the ones a later message removed.
- `adapter.py`: `PiTarget`, a `ProcessTarget` (`adapters/common/process_target.py`). Builds a variant, lays out the throwaway agent folder, runs pi, reads usage two ways, renders the deliverable, writes the trace beside the case folder (`trace_file`: `<cell>.trace.jsonl`, never inside it), removes everything.
- `factory.py`: `create`, and where pi and its Node are found.

## Does not own

- The confined child process (`adapters/common/process.py`), the trace writer (`adapters/common/trace.py`), the deliverable rendering and scrubbing (`adapters/common/deliverables.py`).
- Scoring, and whether an arm is allowed (benchmarks, engine).

## The surface, and what is outside it

| On the surface | Outside it |
|---|---|
| `APPEND_SYSTEM.md`: appended to pi's stock system prompt (required; an empty file in the base is the stock prompt with nothing appended and is not laid; missing is refused, and an arm may not empty it: `_check_built`) | the tool names, descriptions and argument shapes; the loop; retries; the provider adapter |
| `SYSTEM.md`: replaces the stock prompt text (optional) | |
| `settings.json`: `defaultThinkingLevel`; `defaultTools` from `read`, `write`, `edit`, `ls` (`read` and `write` required) | the rest of `settings.json`, pinned exactly |

Owned by the declaration (`OWNED_KEYS`): `defaultProvider` and `defaultModel` must be present as names; at launch `_lay_out` writes `target_options.provider` and `model` there (`declared_settings`; also passed as `--provider` and `--model`), whatever the folder says, and lays the file unchanged when it already says them. An arm that changes either is refused at build, naming the key.

Pinned (`pinned_settings`): `cacheWarming: off` (no cache-warming calls); `compaction.enabled: false` (no summary calls); `enableAnalytics: false`; `defaultProjectTrust: never`; empty `packages`, `extensions`, `skills`, `prompts`, `themes`. Any other key, any other file and any other tool is refused at build: `ArmRefused` for an arm, a failed climb for the base.

Switched off on the command line of every run (`PI_FLAGS`), whatever a variant says: `--offline` (no catalog refresh, version check or ripgrep and fd downloads), `--no-extensions` (the built-in MCP, codemode, tool search and llama.cpp extensions too), `--no-mcp`, `--no-skills`, `--no-prompt-templates`, `--no-themes`, `--no-context-files` (pi otherwise reads `AGENTS.md` and `CLAUDE.md` in every folder above the case folder, which are the owner's), `--no-approve` (a case folder's own `.pi` is never loaded). With `--no-skills` on, a variant's skills (`skills/<name>/`, checked by `adapters/common/skills.py`) are copied to the run's root, outside the agent folder, and each is named with `--skill <root>/skills/<name>`: the only skills pi loads.

Components (`COMPONENTS` in `surface.py`, `components()`): `prompt` (instruction: `APPEND_SYSTEM.md`, `SYSTEM.md`), `tools` (tool_set: `defaultTools` of `settings.json`), `thinking` (config: `defaultThinkingLevel`), `skills` (skill: `skills/**`), `memory` (memory_seed, `per_cell`: `memory/*.md`, appended to the laid `APPEND_SYSTEM.md` for each run). A config file holding two axes is split by key; its declaration-owned and pinned keys are listed on the `config` component.

## What a run reports

| Fact | Read from |
|---|---|
| `assistant_turns` | the stream's `turn_end` events: the model's replies |
| `tool_calls` | the stream's tool executions |
| `turn_limit_reached` | the adapter stopped the run at the engine's turn limit (`Limits.max_turns`; pi has none) |
| `stop_reason` | the last model reply's `stopReason` |
| `deliverable_written` | a file exists under `output/` when the run ends |

And the stock trajectory facts, including `model_calls`, read from the trace.

## Modes

`modes()`: `workflow`, `interactive` and `auto` (`factory.py` hands on `Climb.mode`), all on this machine. In `auto` the same run is pi's own tool loop as one agent at depth 1 (no sub-agent: pi has none, and extensions are off). Its calls are made inside the child, so the cell is reserved as one and watched against its ceiling; the recovery facts and the flat loop facts (`core.loop.flat_loop_facts`) are added: `nested_calls` is the larger of the stream's assistant replies and the session file's rows, `stopped_at_cap` is the watcher's stop at the ceiling or the turn limit.

In `interactive` (`converse`) a case is a conversation: one pi process per turn in one root, laid out once and removed at the end (`_conversation`, the conversation's `_launch`). The opening is the first run's task; each follow-up is the next run's task with `--continue`, which resumes the session under `--session-dir`. One deadline and one ceiling cover the whole conversation; the turn limit is checked before the user is asked again. pi has no question or approval channel with extensions off (its only one is an extension's dialog), so follow-ups are the user's only words after the opening, and no `ask` record is guessed from the agent's text.

## Rules

- The key (`ANTHROPIC_API_KEY`, or `OPENAI_API_KEY` with `provider: openai`; never both) is read from this process's environment and handed to the child's environment, which is built from nothing: no other credential is visible to pi, and `auth.json` starts absent in a throwaway folder. Nothing the run wrote keeps a credential's value.
- The throwaway root is made outside the run directory, owner-only, and deleted in a `finally`; a root left by a killed process is swept by the next run. `HOME`, `PI_CODING_AGENT_DIR`, `TMPDIR` and `--session-dir` are all inside it.
- On macOS pi runs under `sandbox-exec` (`target_options.sandbox`): it writes only its root and `output/`, reads nothing under `/Users` but the case folder, its Node and the pi export, uses the network on port 443 only, and cannot execute `launchctl` and its like.
- Usage is one row per model call from pi's session file, checked against the stream, priced by this project's meter. pi's own cost figure is never read.
- pi exits 0 in JSON mode even when the provider refused every call: the last reply's `stopReason` (`error`, `aborted`) decides.
- A case staged in a container is refused at no cost: there is no Linux runtime for pi yet.

## Running it

Where pi and Node are is a fact about the machine, never written in this repository: under `~/.cache/auto-hillclimb/` unless `AUTO_HILLCLIMB_PI_EXPORT` and `AUTO_HILLCLIMB_PI_NODE` say otherwise. pi needs Node 22.19 or later. From an export of a pi checkout (never inside the checkout):

```
CACHE=~/.cache/auto-hillclimb
mkdir -p $CACHE/pi-src
git -C "$AUTO_HILLCLIMB_PI_SRC" archive HEAD | tar -x -C $CACHE/pi-src
cd $CACHE/pi-src && npm_config_cache=$CACHE/pi-npm-cache npm ci --omit=dev --ignore-scripts
npm --prefix packages/ai run hydrate-model-data
```

About 280 MB. With no built bundle in the export, the adapter runs pi from its TypeScript source (`node --import packages/coding-agent/src/experimental/source-resolver.ts packages/coding-agent/src/cli.ts`); with `packages/coding-agent/dist/bundle/cli.js` present it runs that. Nothing is installed on `PATH` or into `~/.pi`.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- proved offline (real program probed): offline tests with a stand-in pi, a whole climb on the fake benchmark, and the fake-key probe with the real pi (`docs/notes/pi-adapter.md`).
- proved offline (real program probed): modes `auto` and `interactive`, against the stand-in pi and with the fake-key probe (`examples/pi/probe_fake_key.py [runs] [provider] auto|interactive`), which in `interactive` also checks the resume path with two refused runs.
- proved offline (real program probed): `provider: openai` (a GPT model, `OPENAI_API_KEY`), against the stand-in pi and with the fake-key probe on openai with the real pi.
- planned: a live run; runs inside a benchmark's container; pi source on the surface.
