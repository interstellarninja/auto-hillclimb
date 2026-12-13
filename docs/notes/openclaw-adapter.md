# The openclaw target: what was read, what was built, what is still to prove

What the openclaw target rests on, at openclaw 2026.12.1, and what a first live run must
confirm before a race is declared on it. The adapter was first built against a stand-in
launcher; on 10 Dec 2026 the real 2026.12.1 package was installed under the cache and run
through the adapter with a key that cannot work. What that changed is in
[what the real program showed](#what-the-real-program-showed).

## The entry point

`openclaw agent exec` runs one embedded agent turn with no gateway (`docs/cli/agent.md` in the
package). The adapter calls it as:

```
node openclaw.mjs agent exec --isolated --json --message-file <task> --cwd <case folder>
    --state-dir <root>/state --model anthropic/<model> --code-mode direct --timeout <s>
    --config-override <openclaw.json>
```

| Flag | What openclaw does with it |
|---|---|
| `--isolated` | reads no ambient config and loads no installed plugin; starts from exec's defaults (`coding` profile, workspace-only file tools, openclaw's sandbox off, no login-shell environment). openclaw's bundled plugins are still enabled by their own defaults: see `plugins.allow` below |
| `--config-override` | a JSON object deep-merged over that, then validated against openclaw's schema; an invalid one ends the run before any model call |
| `--cwd` | the agent's workspace and its tools' working folder at once |
| `--state-dir` | an existing folder used as is and not deleted; the agent store is written under it |
| `--code-mode direct` | the tools are exposed to the model as tools, not through a code-mode bridge |
| `--timeout` | the turn's own deadline |
| `--json` | one JSON envelope on stdout when the turn ends (printed indented, over several lines) |

The flags were checked against `agent exec --help` of the real program: all of them exist with
these meanings. The exit status is 0 for `ok`, 1 for `error` and 2 for `timeout`. The envelope
holds `ok`, `status`, `final` (the reply), `payloads`, `usage`, `costUsd`, `assistantTurns`,
`bridgeCalls`, `toolSummary` (`calls`, `tools`, `failures`, `totalToolTimeMs`),
`codeModeEngaged`, `model`, `provider`, `sessionId`, and `error` (`message`, `kind`) when it
failed; `usage` is left out when no call reported any, and `model` and `provider` are `null`
when the run failed before a model was settled.

Exec also sets `agents.defaults.skipBootstrap`. That skips writing openclaw's starter
bootstrap files, not reading the ones present: the workspace's bootstrap files reach the
system prompt (seen in the real program's stored prompt, below).

## What keeps the run to itself

| Concern | Where openclaw does it | What the adapter does |
|---|---|---|
| a different Node found or downloaded, and a re-run under it | `node-runtime-recovery.mjs`, skipped when `OPENCLAW_NODE_UPDATE_RESPAWNED=1` | sets it |
| a re-run to add certificate settings | the respawn in the entry, skipped when `OPENCLAW_NO_RESPAWN` is true | sets it |
| a re-run to set up a compile cache | `node-compile-cache.mjs`, skipped when `NODE_DISABLE_COMPILE_CACHE` is set | sets it |
| the update check and installation statistics | the gateway's start, never on `agent exec`; off under `update.checkOnStart: false`, `OPENCLAW_NO_AUTO_UPDATE=1`, `DO_NOT_TRACK=1` | pins the config key and sets both variables |
| another program's login borrowed | stored and external credential discovery, unless `--auth-env-only` | sets the key in the environment, keeps such programs off `PATH` and their files out of reach (`--auth-env-only` cannot be used: openclaw refuses it beside `--config-override`) |
| tools that start a process or reach the network | the tool policy: a deny wins over any allow | denies them in the pinned config; a variant may allow file tools only |
| bundled plugins (79 in 2026.12.1, most enabled by default: browser, canvas, github, device pairing, deep research, computer use and more) | `plugins.allow`: a non-empty list restricts which plugins load | pins it to the providers' plugins, `anthropic` and `openai` (a provider is itself a plugin: `plugins.enabled: false` ends the run with "Unknown model") |
| tool search (`tool_search`, `tool_describe`, `dispatch_action` beside the allowed tools) | `tools.toolSearch` | pinned `false`: the allowed tools' schemas go to the model as they are |
| a memory plugin's embedding calls | `plugins.slots.memory` | pinned to `none` |

The cache trace (`diagnostics.cacheTrace`) and the Anthropic payload log were read as trace
sources and not used: both bound their payloads and write under the state folder. The agent
store's transcript holds every message whole.

## Usage

Two readings, cross-checked in the trace's `outcome` (`usage_agrees`):

- **per call**: each assistant message in `transcript_events` of
  `<state>/agents/<id>/agent/openclaw-agent.sqlite` carries the `usage` of its model call
  (`input`, `output`, `cacheRead`, `cacheWrite`, `totalTokens`, `cost`). These are the cell's
  usage rows, so a model priced by the length of each prompt is priced call by call.
- **per run**: the envelope's `usage` (openclaw's `toNormalizedUsage`: the four counts,
  `total`, and `cacheWrite1h`, `cacheWrite5m`, `reasoningTokens` and `cost` where it has them),
  used when the store cannot be read.

openclaw stores a large transcript event compressed (`event_zstd`, with `event_json` empty).
Python reads that only from 3.14 (`compression.zstd`); this project runs on 3.12. Only message
events are read (the store marks them in `message_role`), so a compressed event that is not a
message, such as the system prompt every run stores, is not counted. A compressed message is
counted (`transcript_unreadable`) and its usage is missing from the per-call rows; then
`usage_agrees` is false and the trace shows it.

Since 13 Dec a compressed event is also read with the `zstandard` package when it is installed,
else with the `zstd` command on `PATH`; with none of the three the trace's `outcome` names the
fix (`transcript_unreadable_fix`). Found by a live base run whose large `read` results were
missing from its traces.

## What the real program showed

openclaw 2026.12.1 (`6a27c35`) under Node 24.22.3, installed by `target fetch openclaw`, run
through the adapter and by hand with the same arguments, a fake Anthropic key, and the state
folder kept for reading.

| What the stand-in had | What the real program does | What changed |
|---|---|---|
| a launcher whose files the sandbox could read | npm installs openclaw's dependencies in the `node_modules` folder beside openclaw's package; under the sandbox Node could not read `node_modules/@openclaw/fs-safe/package.json` ("operation not permitted") and every run ended with status 1 before printing anything | the sandbox reads that `node_modules` folder too (`package_roots`) |
| an error envelope saying `HTTP 401: invalid x-api-key`, with usage | the envelope rewords a refusal (`"Couldn't sign in to the AI service..."`, kind `exception`, no `usage`, `model` and `provider` null); the provider's answer is on the failed call's assistant message (`stopReason: "error"`, `errorCode: "401"`, `errorMessage: "401: {...invalid x-api-key...}"`) | the cell's error appends `; the provider said: <errorMessage>` |
| a store of message events only | a session event, model and thinking events, and the system prompt (about 27 KB) stored compressed with no `message_role`, beside the messages | only message events are read |
| `skills.allowBundled: []` keeping skills out of the prompt | the bundled browser and canvas plugins added their skills (`browser-automation`, `canvas`) and a `skills_read` tool | `plugins.allow` pinned to the providers' plugins |
| tools exactly the allow-list | `tool_search`, `tool_describe` and `dispatch_action` beside them | `tools.toolSearch: false` pinned; the tools are now `apply_patch`, `edit`, `ls`, `read`, `write` |
| `AGENTS.md`, `SOUL.md` and `TOOLS.md` injected | `AGENTS.md`, `SOUL.md`, `IDENTITY.md`, `USER.md`, `BOOTSTRAP.md` and `MEMORY.md` injected; `TOOLS.md` is no longer a bootstrap file, and openclaw's `doctor` merges one into `AGENTS.md` under `## Tools` / `### Local notes (migrated from TOOLS.md)` | `TOOLS.md` is appended to the laid `AGENTS.md` under that heading; a case folder holding any of the six injected names is refused |

`target fetch openclaw` also ran npm under the machine's own Node (23.6.1: `EBADENGINE`
warnings) although the supported one was unpacked under the cache: npm is a script that runs
under the first `node` on `PATH`. It now leads `PATH` with the target's Node.

The fake-key probe, after these changes: 5 of 5 runs reached Anthropic under the sandbox and
were refused with a 401; no file of the run held the key; no launchd job, login agent, crontab
entry, process or throwaway root was left. A `~/.openclaw` folder that predates the install
(empty `agents/main/agent`) was there before and after, untouched.

## Modes auto and interactive

In `auto` the run is the `workflow` turn unchanged, read for the flat loop facts. In
`interactive` the brief was a resumed session per follow-up through `agent exec` on one
retained state folder. `agent exec` cannot do that in 2026.12.1: `agentExecCommand` names
every run's session with a fresh `randomUUID()` and takes no session flag (the session
selectors `--session-id` and `--session-key` belong to `openclaw agent`, whose embedded path
`--local` has none of `--isolated`, `--config-override`, `--cwd` or `--code-mode`). Seen with a
fake key: two `agent exec` runs on one retained state folder stored two sessions, each with its
own session event, system prompt and key `agent:main:explicit:<id>`, the second holding nothing
of the first. So each follow-up is one more `agent exec` turn in a root of its own, given the
conversation so far in its message (`carried`). openclaw puts a `## Temporal Context` block in
each turn's stored events, with the date and the machine's time zone.

Probed: `probe_fake_key.py 2 auto` and `probe_fake_key.py 2 interactive`, each 2 of 2 runs
refused by Anthropic under the sandbox, the fake key in no file, nothing left or registered.
A follow-up turn is not reached by a fake key (the first turn is refused, which ends the
conversation); that a follow-up turn starts and is scored is proved against the stand-in only.

## The subagent axis

Kept declared only on openclaw. A fake-key probe of 2026.12.1 showed the arm keys a subagent
component would need are accepted: a named agent needs `agents.ownership: "explicit"` (else
"multi-agent rosters require agents.ownership") and `agents.defaults.systemAgent.agentId`
(else "agent exec has no explicit owner"); with those, a `helper` entry with its own `model`
and `runtime`, and `sessions_spawn`, `sessions_yield` and `subagents` allowed, the run
validated, the three spawn tools were in the stored events before the model, and the call was
refused (401) with one session in the store. A refused first call means no child starts, so
the probe cannot show any of what confinement needs:

- per-agent files: `agent exec` rewrites every `agents.entries.<id>.workspace` to `--cwd`
  (`buildExecRunConfig` in `agent-exec-input-*.mjs`), so every named agent reads the case
  folder's `AGENTS.md`; a definition file per subagent cannot exist on this entry point;
- the child's lifetime: `sessions_spawn` returns once the child is accepted, and the result is
  announced to the parent later; whether the one-shot turn waits for children, stops them at
  its cleanup (`cleanupCliLiveSessionOnRunEnd`) or ends with their calls unstored is unseen;
- the child's reach: the model passes `cwd`, `worktree`, `projectId` and `runtime` on each
  spawn; the macOS sandbox would still hold the writes, but no arm check can confine them.

What would prove it, at no spend: a stand-in model on the loopback (an `openai`-shaped server
the probe points a provider at) that answers the first call with a `sessions_spawn` call, so the
real openclaw starts a child; then the child's files, its store rows and the turn's wait can be
read. That needs a `models` key the surface refuses, so it would be a probe-only config, and
the sandbox's network rule (port 443 only) would have to admit the loopback port for it.

## What was built

- `adapters/targets/openclaw/`: the surface check, the adapter, the usage reader, the factory.
- `adapters/common/process.py` and `adapters/common/deliverables.py`: the confined child and
  the deliverable finishing, shared with the hermes target.
- `examples/openclaw_smoke/`: a base home, a smoke declaration (fake benchmark, one cell), a
  LAB calibration declaration (one cell), and the fake-key probe.

Proved offline: the adapter's tests against a stand-in launcher that mirrors the shapes above
(the arguments, the environment, the instruction files in and out of the case folder, usage
from the store and from the envelope, the trace, a refused turn, the deadline, a cancelled
run, the cost ceiling, the guard, the key scrubbed from every file, the sandbox's read rule
for an npm install, and the macOS sandbox refusing a write outside the root, a read under
`/Users`, `launchctl` and plain network), and a whole two-round climb on the fake benchmark
in which an arm that allows `exec` is refused at check and never runs. Probed with the real
program: the fake-key probe on `anthropic`.

## What a live run must confirm

Confirmed by the fake-key probe: the probe itself (1); the pinned config validates in
openclaw's schema (2: an invalid override would end the run before the call that was made);
`AGENTS.md` reaches the system prompt (4: read in the stored prompt); `anthropic/<model>` is
accepted for a model this project prices (5, for `claude-haiku-5-5`). Still open:

3. Under the sandbox, openclaw needs to write nothing in the case folder outside `output/` on
   a turn that uses its tools (its prompt points temporary files at `.openclaw/tmp/` in the
   workspace, which the sandbox refuses).
5. The envelope's `model` on a successful turn matches the declared model.
6. The transcript's per-call usage adds up to the envelope's totals on a real turn, how
   often messages are stored compressed, and whether a long prompt's cache writes are split
   into `cacheWrite1h` and `cacheWrite5m` (this project prices `cacheWrite` at one rate).
7. A run with the tools used loads no plugin that makes a network call of its own (only the
   providers' plugins load now).
8. The fake-key probe on `provider: openai`.
