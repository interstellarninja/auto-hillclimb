# The pi target adapter: what had to be answered first

The pi coding agent ([earendil-works/pi](https://github.com/earendil-works/pi), MIT) as a
target. These are the questions the hermes adapter had to answer before it was trusted, each
answered from pi's source at commit `833139f75`, with the file and line that shows it. Paths
are relative to the pi repository; `ca/` is `packages/coding-agent/src/`, `ai/` is
`packages/ai/src/`.

Status: **built, not yet run live.** Proofs 1 to 3 below passed; the smoke and calibration
declarations in `examples/pi/` are written and were not run, because they spend.

## Entry path

Every way of running one task, and what each starts:

| Path | What it starts | Used |
|---|---|---|
| `pi --mode json "<task>"` | one Node process; one JSON line per event on stdout; exits when the task's prompts are done (`ca/main.ts:1085`, `ca/modes/print-mode.ts:34`) | yes |
| `pi -p "<task>"` | the same process, but only the last reply's text is printed: no tool calls, no usage | no |
| `pi --mode rpc` | a long-lived process driven over stdin, which also starts a model catalog refresh in the background unless offline (`ca/main.ts:1033`, `ca/modes/rpc/rpc-mode.ts:55`) | no |
| the SDK, `createAgentSession()` (`ca/core/sdk.ts:191`) | in-process, from a Node script of our own | no: it would be a driver to keep in step with pi, and the command line already reports everything needed |
| interactive (no flags, a terminal) | the terminal UI, first-run setup, the version check, the download of ripgrep and fd (`ca/modes/interactive/interactive-mode.ts:1254`) | no |

JSON mode is the narrowest: one process, no daemon, no gateway, nothing registered. What it
would still start on its own, and how each is switched off on every run:

- **Network at startup.** A model catalog refresh from `pi.dev` (`ca/core/model-runtime.ts:248`,
  `ca/core/remote-catalog-provider.ts:14`) and the latest-version check
  (`ca/utils/version-check.ts:55`). Both stop under `--offline`, which also sets `PI_OFFLINE`
  (`ca/main.ts:623`). The adapter passes the flag and sets the variable.
- **Downloads by tools.** The `grep` and `find` tools download ripgrep and fd from GitHub when
  they are not on `PATH` (`ca/core/tools/grep.ts:131`, `ca/core/tools/find.ts:177`), except
  offline (`ca/utils/tools-manager.ts:350`). Neither tool is on the allow-list.
- **Extensions.** Four built-in extensions load by default: MCP, codemode (worker scripts),
  tool search and llama.cpp (`ca/extensions/index.ts`). `--no-extensions` drops them with every
  other extension (`ca/core/resource-loader.ts:618`; the built-ins are added through settings,
  `ca/core/package-manager.ts:1074`). `--no-mcp` as well, for the MCP servers file.
- **Packages.** A `packages` entry in settings is installed from npm or git at startup. Pinned
  empty.
- **Child processes.** Only the `bash` tool starts them, some detached into their own
  session (`ca/utils/shell.ts:301`). It is never allowed on this machine.
- **Startup housekeeping.** `cleanupManagedInstall()` does nothing unless
  `PI_MANAGED_INSTALL_ROOT` is set (`ca/main.ts:636`, `ca/package-manager-cli.ts:59`);
  migrations touch only the agent folder and a `.pi` folder in the working folder, when one
  exists (`ca/migrations.ts:305`).
- **Telemetry.** `packages/telemetry` is an interface with a no-op default; the command line
  installs no exporter. `enableAnalytics` is pinned off.

## State

- **Home.** The agent folder, `~/.pi/agent` by default (`ca/config.ts:651`), moved by
  `--agent-dir` or `PI_CODING_AGENT_DIR` (`ca/cli/agent-dir-arg.ts:19`). It holds
  `settings.json`, `auth.json` (`ca/core/auth-storage.ts:64`), `models.json`,
  `models-store.json`, `SYSTEM.md` and `APPEND_SYSTEM.md` (`ca/core/resource-loader.ts:1259`,
  `:1273`), `AGENTS.md`, skills, prompts, extensions, themes, `trust.json`, `crashes.json` and
  `sessions/`.
- **Sessions.** One JSON-lines file per session, under `--session-dir`.
- **Outside the agent folder.** `AGENTS.md`, `AGENTS.override.md` and `CLAUDE.md` are read from
  the working folder and **every folder above it** (`ca/core/resource-loader.ts:215`, `:283`):
  above a case folder that is the owner's files. `--no-context-files` stops it. A `.pi` folder
  in the working folder is project settings, extensions and prompts behind a trust decision;
  `--no-approve` declines it. Under the real run below, pi wrote `auth.json` (`{}`),
  `models-store.json` and the session file, all inside the throwaway root, and nothing else.

## Surface

| On the surface | Pinned, or outside it |
|---|---|
| `APPEND_SYSTEM.md`: appended to pi's stock system prompt | the stock prompt text, unless `SYSTEM.md` replaces it |
| `SYSTEM.md` (optional): replaces the stock prompt text | every tool's name, description and argument shape; the loop; retries |
| `settings.json`: `defaultThinkingLevel`, `defaultTools` (from `read`, `write`, `edit`, `ls`; `read` and `write` required) | the rest of `settings.json`, exactly: `defaultProvider`, `defaultModel`, `cacheWarming: off`, `compaction.enabled: false`, `enableAnalytics: false`, `defaultProjectTrust: never`, and empty `packages`, `extensions`, `skills`, `prompts`, `themes` |

Why each pin:

- `cacheWarming` defaults to `idle`: extra model calls to keep the prompt cache warm, during a
  run and for up to 30 minutes after it (pi's `docs/settings.md:24`).
- `compaction.enabled` defaults to `true`: a summary model call when the context fills
  (`docs/settings.md:76`). It is a second kind of call with its own usage record; pinned off in
  this build rather than metered.
- `packages`, `extensions`, `skills`, `prompts`, `themes`: code or prompts loaded from
  elsewhere, and npm installs.
- `defaultProjectTrust: never`: never load a case folder's own `.pi`.
- Any other key is refused: `httpProxy`, `shellPath`, `npmCommand`, `sessionDir` and the rest
  reach the network, start processes or move state.

Any other file in a variant is refused too (`models.json` would add a provider at another
address; `extensions/` is code; `AGENTS.md` would be a second instruction file). pi's source is
not on the surface in this build, so there are no source arms and no pi tests to gate them.

## Credentials

For `anthropic`, pi looks for `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_OAUTH_TOKEN` and
`ANTHROPIC_API_KEY`, in that order, and uses the first that is not the bearer token
(`ai/env-api-keys.ts:81`, `:155`): an OAuth token in the environment wins over the key. With
none, it reads `auth.json` in the agent folder (a login made with `pi auth login`). It does not
read another program's login: no keychain, no other tool's credential file (searched in `ai/`
and `ca/`). Workload-identity variables (`ANTHROPIC_FEDERATION_RULE_ID`,
`ANTHROPIC_IDENTITY_TOKEN_FILE`) exist too. The adapter builds the child's environment from
nothing, so the key it passes is the only credential pi can see, and `auth.json` starts empty in
a throwaway folder.

## Usage

- **Per call, from the stream.** Each assistant `message_end` carries `model`, `usage` (`input`,
  `output`, `cacheRead`, `cacheWrite`, and a `cost` from pi's own price table) and
  `stopReason`. For Anthropic, `input` is the fresh input only; cache reads and writes are
  separate (`ai/api/anthropic-messages.ts:855`). These map one to one onto `UsageRow`.
- **Second source.** The session file under `--session-dir` holds the same assistant messages
  and a `usage` entry for any call that has no message (cache warming,
  `docs/session-format.md`, `UsageEntry` at `ca/core/session-manager.ts:80`).
- The adapter prices the session file's rows with this project's meter when they cover at least
  what the stream saw, else the stream's; the trace records both totals and `usage_agrees`.
  pi's own `cost` figure is never read.

## Trace

The stream has every message, tool call and tool result. pi cuts a tool's output before the
model sees it (2,000 lines or 50 KB, `ca/core/tools/truncate.ts:11`), so the trace holds what
the model read. The trace writer cuts any one text at 20,000 characters. The streaming deltas
(`message_update`) are left out: `message_end` has the finished message.

## Stopping

- From outside: the adapter's deadline (the engine's timeout less five seconds) kills the whole
  process session; the cost ceiling and the engine's turn limit are checked against the stream
  every two seconds and stop the run with SIGTERM, on which pi disposes its runtime and exits
  (`ca/modes/print-mode.ts:55`). pi has no turn limit of its own.
- **pi exits 0 in JSON mode even when every call failed** (the exit code is set only in text
  mode, `ca/modes/print-mode.ts:153`). The adapter reads the last reply's `stopReason`: `error`
  or `aborted` fails the cell with pi's error message.
- What is left: nothing outside the throwaway root, which is deleted in a `finally`; a root
  left by a killed process is swept by the next run.

## Modes

- **auto.** pi's own loop is already the run: model call, tool calls, next model call, until a
  reply with no tool call. There is no sub-agent in pi itself (the example extension that adds
  one starts another `pi` process), and every extension is off, so the loop is flat: depth 1,
  no fan-out. Its calls are made inside the child, so the cell is metered as one.
- **interactive: a resumed session per follow-up.** `--continue` opens the most recent session
  for the working folder under `--session-dir` (`ca/cli/args.ts:155`, `ca/main.ts:474`,
  `SessionManager.continueRecent` at `ca/core/session-manager.ts:1830`; with a session folder
  of its own the lookup is filtered by working folder, `:1832`). In JSON mode the given message
  is prompted on that session (`ca/modes/print-mode.ts:138`). So one throwaway root kept for the
  whole conversation, one `pi --mode json` per turn, and `--continue` on every turn after the
  first.
- **No question or approval channel.** pi's only callbacks for a question or an approval are
  an extension's dialogs (`ctx.ui.select`, `confirm`, `input`, `ca/core/extensions/types.ts:172`;
  in RPC mode sent out as `extension_ui_request`, `ca/modes/rpc/rpc-types.ts:253`). Its stock
  tools ask nothing, and `--no-approve` is about a folder's `.pi`, not tool calls. With
  extensions off there is nothing to answer, so the simulated user only follows up. An
  adapter-owned extension that asks over a channel (as hermes's driver does) would open one;
  it is not built.

## Proofs

1. **Offline tests with a stand-in pi** (a Python script that writes pi's events and session
   file): `tests/adapters/test_pi_target.py` and `tests/adapters/test_pi_usage.py`, 61 tests.
   Surface match; repeatable build; every pinned setting changed, refused; an over-broad agent
   folder (a stray file, `bash`, `grep`, a proxy, a shell) refused, and an over-broad base
   folder fails the climb; a deadline that kills the process tree; a cancellation; a cost
   ceiling and a turn limit that stop the run; usage read both ways, agreeing and not;
   trajectory and pi facts; a key printed and written by the agent and found in no file; and,
   under the macOS sandbox, a read of the owner's file, a write outside the root and `output/`,
   `launchctl` and a plain socket, each refused by the kernel. Four mutations of the adapter
   (a context-files flag dropped, the pin check skipped, the session source ignored, the reply
   text dropped) each failed tests.
2. **A whole climb** on the fake benchmark with the stand-in pi and the scripted proposer:
   `TestWholeClimb`. It reached the terminal `reported`; the arm that asked for `bash` was
   recorded `refused` with the reason; no throwaway root was left and the key was in no file
   of the run directory.
3. **The fake-key probe** (`examples/pi/probe_fake_key.py`), real pi through the real adapter,
   in the macOS sandbox, ten runs. pi ran from its source with its production dependencies and
   Node 22.20, from an export under `~/.cache/auto-hillclimb/`. Each run reached the provider
   and was refused (`401 invalid x-api-key`). Before and after: 538 launchd jobs, 3 login
   agents, an empty crontab, no pi process, no throwaway root, the same 72 entries in the home
   folder (no `~/.pi`), the same three shell profiles. The fake key was in no file.
   Re-run on 10 December 2026 with `provider: openai` (`probe_fake_key.py 2 openai`: the agent
   folder pinned to `gpt-6.1-terra`, a fake `OPENAI_API_KEY` and no Anthropic key): both runs,
   in the sandbox, reached OpenAI and were refused (`OpenAI API error (401): ... Incorrect API
   key provided`); every reading the same before and after; the fake key in no file. The
   Anthropic probe, re-run the same day, still read `401 invalid x-api-key` and clean.
   **Modes**, 10 December 2026 (`probe_fake_key.py 2 anthropic auto`, `... 2 anthropic
   interactive`, `... 1 openai interactive`): in `auto` and in `interactive` every run, in the
   sandbox, reached the provider and was refused, every reading the same before and after, the
   fake key in no file. A conversation's refused first turn ends it, so the interactive probe
   also checks the resume path on its own: two runs of the real pi in one throwaway root, laid
   out, started and confined by the adapter's own methods, the second with `--continue`. Both
   were refused; the session folder held one file with both user messages (`first message`,
   `second message`), so the second run resumed the first one's session; nothing was left.

Fetched to run the probe, once: pi's production dependencies from npm (229 packages, 276 MB),
its model catalog data from the public model listings its generator reads (1.1 MB), and Node
22.20.0 for macOS from nodejs.org, checksum checked (106 MB). The machine's Node 23.6 cannot
run pi: its `undici` needs zstd support that Node 23.6 lacks.

## Not built

- **Runs inside a benchmark's container** (Terminal-Bench). It needs a Linux runtime for pi
  (Node and pi's dependencies) in a volume, as hermes has; none was built. A case staged in a
  container is refused at no cost.
- **pi's source on the surface**, with pi's own tests as the arm check.
- **Compaction** as a tunable: pinned off.
- **A live run.** Proof 4 (the smoke and the calibration) needs the owner's go-ahead.
