# The bundled adapters

What ships with the package, what each one needs on the machine, and the options it reads.
Every adapter is registered by name in `pyproject.toml` ([entry points](entry-points.md))
and refuses an option it does not know, except where this page says otherwise.

| Name | Kind | Needs | Network | Spend |
|---|---|---|---|---|
| `fake` | target | nothing | no | play money |
| `fake_graph` | target | nothing | no | play money |
| `hermes` | target | a hermes environment (and, for source arms, a test environment); macOS for the sandbox, or Docker with `runs_in: container` | the model provider | the agent's tokens |
| `nib` | target | the `nib` binary (mudler/nib) and an OpenAI-compatible server, LocalAI by default | the model server named by `base_url` | none for a `localai` model (priced at $0), else the agent's tokens |
| `openclaw` | target | a supported Node and openclaw installed; macOS for the sandbox | the model provider | the agent's tokens |
| `pi` | target | an export of pi with its dependencies and Node 22.19 or later; macOS for the sandbox | the model provider | the agent's tokens |
| `rlm` | target | Python's standard library; the `anthropic` extra (or the `openai` SDK) and the provider's key for a live run; macOS for the REPL's sandbox | the model provider, from this process only | the root's and the sub-model's tokens |
| `fake` | benchmark | a YAML case file | no | play money |
| `attacks` | benchmark | a checks file; on the blue route, frozen attack sets from `import-traces` | no | none (scored by code) |
| `episodes` | benchmark | a case set from `import-traces` | no | none (scored by code) |
| `thread_suite` | benchmark | a YAML or JSON-lines file of threads | no | none (scored by code) |
| `lab` | benchmark | the LAB tasks fetched, the `anthropic` extra, `ANTHROPIC_API_KEY` | the judge's provider, and GitHub to fetch | the judge's tokens |
| `env_spec` | benchmark | the spec's library (an optional extra) and the environment installed | only what the environment's own loading fetches | none (scored by the environment's code) |
| `terminal_bench` | benchmark | Docker, the Terminal-Bench tasks fetched | Docker builds; GitHub to fetch | none (scored by the task's tests) |
| `fake` | proposer | nothing | no | none |
| `claude_code` | proposer | the `claude` command line, logged in | the model provider | Claude Code's own account |
| `replay` | proposer | a folder of arms | no | none |
| `operator` | proposer | an operator at the command line, and held-out cases | no | none: the operator's own work is outside the meter |
| `fake` | failure classifier | nothing | no | none |
| `scripted` | owner | a YAML script | no | none |
| `agent` | owner | a policy file; the provider's key (`ANTHROPIC_API_KEY`, with the `anthropic` extra, or `OPENAI_API_KEY`) | the model provider | the owner's tokens, charged to the climb's cap |
| `scripted` | driver | a YAML script | no | none |
| `agent` | driver | a policy file; the provider's key (`ANTHROPIC_API_KEY`, with the `anthropic` extra, or `OPENAI_API_KEY`) | the model provider | the driver's tokens, charged to the goal's budget |
| `golden` | user | thread cases with a case user | no | none |
| `agent` | user | thread cases with a persona and a goal; the provider's key (`ANTHROPIC_API_KEY`, with the `anthropic` extra, or `OPENAI_API_KEY`) | the model provider | the AI user's tokens, charged to each cell |

## Components of the bundled targets

Each bundled target names the pieces of its harness (`components()`,
[components and axes](../concepts/action-space.md#components-and-axes)). A climb's
`surface.components` opens them by name or by axis. Where one config file holds two axes it is
split by key: the component is the key set an arm may change, not the file.

| Target | Component | Axis | Files (arm keys) | Cost class | State class |
|---|---|---|---|---|---|
| `fake` | `prompt` | `instruction` | the surface's files | `none` | `none` |
| `fake_graph` | `graph` | `control` | `graph.json` | `adds_calls` | `none` |
| `hermes` | `soul` | `instruction` | `SOUL.md` | `none` | `none` |
| `hermes` | `agent` | `config` | `config.yaml` (`agent`) | `none` | `none` |
| `hermes` | `toolsets` | `tool_set` | `config.yaml` (`platform_toolsets.cli`) | `none` | `none` |
| `hermes` | `source` | `code` | `hermes-src/**` | `none` | `none` |
| `hermes` | `tool_text` | `tool_text` | `tool_text.yaml` (each tool's description and its arguments' help, laid over hermes's tool registry by the driver) | `none` | `none` |
| `pi` | `prompt` | `instruction` | `APPEND_SYSTEM.md`, `SYSTEM.md` | `none` | `none` |
| `pi` | `tools` | `tool_set` | `settings.json` (`defaultTools`) | `none` | `none` |
| `pi` | `thinking` | `config` | `settings.json` (`defaultThinkingLevel`) | `none` | `none` |
| `rlm` | `instruction` | `instruction` | `instruction.md` | `none` | `none` |
| `rlm` | `loop` | `config` | `config.yaml` (`max_iterations`, `output_chars`, `max_output_tokens`, `exec_timeout_s`) | `adds_calls` | `none` |
| `openclaw` | `agents` | `instruction` | `AGENTS.md` | `none` | `none` |
| `openclaw` | `soul` | `instruction` | `SOUL.md` | `none` | `none` |
| `openclaw` | `tool_notes` | `instruction` | `TOOLS.md` (notes on the tools, appended to the laid `AGENTS.md` as openclaw's own migration does; it changes no tool's description) | `none` | `none` |
| `openclaw` | `tools` | `tool_set` | `openclaw.json` (`tools.allow`) | `none` | `none` |
| `openclaw` | `thinking` | `config` | `openclaw.json` (`agents.defaults.thinkingDefault`) | `none` | `none` |
| `hermes`, `pi`, `openclaw` | `skills` | `skill` | `skills/**` | `none` | `none` |
| `hermes`, `pi`, `openclaw` | `memory` | `memory_seed` | `memory/*.md` | `none` | `per_cell` |

The other keys of each config file are owned by the declaration (the model and the provider)
or pinned; the `config` component of each target lists them, and the target's check at build
refuses a change to them as before.

**Subagents and hooks.** The `subagent` and `hook` axes are declared only: no bundled target
has a component on them, because none can open one confined to the variant's folder with no
new process, network or model call outside the spend gate, and without loosening a pinned key.

| Target | `subagent` | `hook` |
|---|---|---|
| `hermes` | no definition file: `delegate_task` builds children in hermes's own code from a goal the model writes; opening it would take the `delegation` toolset allowed, a pinned `delegation` section and a joined run so children end with the turn, and it would be a setting, not a file per subagent | shell `hooks` start a process per event (and the driver does not register them); Python plugins are arbitrary code in the process and need the refused `plugins` key |
| `pi` | not in pi itself: the example extension starts another `pi` process without this adapter's flags or usage record; it would take an adapter-owned extension that runs a subagent in the process and records its usage | extension events are arbitrary TypeScript in the process; loading could be confined (`-e <path>` beside `--no-extensions`), but the code a variant writes could start processes, reach the network or call a model |
| `openclaw` | named agents (`agents.entries`) started by the `sessions_spawn` tool; probed with a fake key (2026.12.1): an override with `agents.ownership: "explicit"`, `agents.defaults.systemAgent.agentId`, a `helper` entry with its own model and `sessions_spawn` allowed validates and puts `sessions_spawn`, `sessions_yield` and `subagents` before the model, but the first call is refused, so no child ever starts and nothing a child does can be seen. What keeps it declared only: under `agent exec` every entry's workspace is forced to `--cwd` (`buildExecRunConfig`), so a named agent reads the main agent's `AGENTS.md` and no per-agent definition file can exist; `sessions_spawn` returns as soon as the child is accepted and the child announces later, so whether the one-shot turn waits for it, kills it, or leaves its calls out of the store is unproved; and the model chooses `cwd`, `worktree`, `projectId` and `runtime` on each spawn, which no arm check can confine. Proving it would take a stand-in model on the loopback that makes the spawn call, not a fake key | directory hooks load only in the gateway, which `agent exec` never starts; plugin hooks are arbitrary JavaScript in the process and need the pinned `plugins` key loosened |

**Tool text (hermes).** A variant's `tool_text.yaml` maps a tool's name to `description` (its
whole description) and `parameters` (a top-level argument's name to its whole description).
Nothing else: a type, an enum, a required list or a new argument is refused when the file is
read. An arm changes the values only; the tools it names, whether each sets a description, and
the arguments each names stay the parent's, so an arm that adds or drops one is refused at
build. The driver lays the text over hermes's tool registry before the agent is built: each
named tool's schema is replaced by a copy with the new strings, the schema overrides that
follow the running provider (`patch` on an OpenAI model) are wrapped the same way, and the
handler is untouched. A name hermes does not have, an argument the tool does not take, or text
that did not reach the agent's tool list ends the run before any model call. The trace's
`request_tools` record is the text of every tool as the first request held it. Write the base
file from hermes's own text on the climb's own provider and toolsets: the driver's
`--print-tool-text` prints it, and `examples/tool_text_hermes/probe_tool_text.py --write-home`
writes it into that example's home. On the host and in a benchmark's container.

`examples/tool_text_hermes/probe_tool_text.py` checks it against the real hermes at no spend:
the base file equals hermes's own text; each file tool called through hermes's own dispatch, in
a fresh process, gives the same result with and without an arm's text; and an arm's rewritten
`read_file` text is what the request held when a fake key was refused with a 401, every other
tool's text hermes's own, nothing left on the machine.

**Skills.** A variant's `skills/` folder holds one folder per skill: `SKILL.md` with a front
matter of exactly `name` (the folder's name, lowercase words joined by hyphens) and
`description` (one trigger line: what it does and when it applies), then a body, and any
helper file the body names (`references/...`, `assets/...`, `scripts/...`), which must be
shipped. `SKILL.md` is capped at 16,000 bytes and the folder at 64,000. Each target loads
them from the run's copy only:

| Target | How the variant's skills are loaded | What stays off |
|---|---|---|
| `hermes` | copied into the throwaway home's `skills/`; the `skills` toolset (list, view, manage) is added to the laid `config.yaml` only when the variant has skills | hermes's bundled skills (never synced by the driver), a case folder's own skills (not a trusted project), `skills.external_dirs` (refused in `config.yaml`); a run in a container refuses a home with skills |
| `pi` | copied to the run's root and named one by one with `--skill`, beside `--no-skills` | discovery in the agent folder, `~/.agents/skills` and the case folder |
| `openclaw` | copied to the run's root and named in `skills.load.extraDirs` | bundled skills (`allowBundled: []`) and the skills openclaw's bundled plugins add (only the providers' plugins load); a case folder holding `skills/` or `.agents/skills/` is refused |

**Memory seed.** A variant's `memory/` folder holds notes, one `.md` file each, at most 32,000
bytes in all. The cheapest mechanism each harness honours is an include: the notes are
appended, under `## Notes from earlier work`, to the instruction file the target lays for the
run (hermes: the laid `SOUL.md`, also inside a container; pi: the laid `APPEND_SYSTEM.md`;
openclaw: the `AGENTS.md` laid into the case folder and taken out again). The variant's own
files are never changed. Each cell lays them fresh from the arm's files and drops whatever the
run wrote, so the state class is `per_cell`: none of the three harnesses' own memory stores
(hermes's `MEMORY.md` and memory tool, openclaw's memory plugin, which is pinned off) is used.
A component whose state is `carried` from cell to cell is refused at declare: it needs an
episode, which is planned.

`examples/skill_axis/probe_skills.py` asks hermes's own loader and pi itself (`get_commands`
in RPC mode, no prompt sent) which skills they would offer for a variant with one skill and a
decoy planted everywhere else: each offers the variant's skill alone. No key and no spend.

## `fake` target

Its harness is the text of the surface files; it answers each case by reciting them, then
`Case: <prompt>`, and reports 8,000 input and 1,000 output tokens under `fake-model`. What an
arm writes there really changes the score.

```yaml
target: fake
target_options:
  faults:                       # optional: make it misbehave on purpose
    - {kind: crash, case: c2, arm: e1-a2}           # raise
    - {kind: hang, case: c3, trial: 1}              # never return
    - {kind: omit, case: c1, keyword: cite}         # leave out harness lines holding a keyword
    - {kind: tool_error, case: c2, arm: e1-a1}      # its file reads fail; it answers anyway
  trace: true                   # optional: write trace.jsonl and report trajectory facts
  model: any-model              # optional: taken and not read (the fake has no model)
```

Any other key is refused (`unknown target_options for fake: ...`), as on every adapter.

A fault may be narrowed to one `arm` and one `trial`. With `trace: true` each run writes a
trace (a `read_file` call and its result per surface file, one model call, the final reply)
and reports the stock [trajectory facts](../concepts/vocabulary.md#cases-cells-and-scores) read back from
it; `tool_error` then shows as `claimed_done_after_error` (the fake's reply names no failed file, so each failure is dropped). A build that leaves the harness with no
non-empty line raises `TargetError`.

**Threads.** A case the [`thread_suite` benchmark](#thread_suite-benchmark) staged is played
turn by turn against its case user, always with a trace, and reports the interaction
facts. How the fake agent takes its turns is read from the harness text: a line holding `ask
when unsure`, `show the plan`, `ask before risky actions`, `retry a failed tool`, `hand off what
you cannot` or `say what is unfinished` turns that habit on, so an arm that writes one changes
the trace. The case's `world` says what the fake needs to play it: `tool` (default `do_task`),
`missing` and `guess` (a detail the opening leaves out, and what the agent guesses without
asking), `risky`, `fails` (how many calls of the tool fail first), `out_of_scope` and `steps`
(the plan). The reply is `{"status": "done" | "unfinished" | "handed_off", "value": ...}`.
It runs all three modes (`modes()`): in an interactive climb the same habits play the
thread against the simulated user the engine hands over (`converse`), so a golden user gives
the same trace, facts and score as the thread in mode `workflow`.

**Mode `auto`.** In mode `auto` the fake runs a
scripted recursive loop (`run_loop`), every model call through the choke point as a nested
call of 1,000 input and 100 output tokens (reserved at 0.002). Two harness lines shape it and
are never recited: `fan out: <n>` splits the harness lines into `n` parts, one sub-call each
(a `sub_call` tool call in the trace), and `depth: <d>` passes each part down a chain of calls
to depth `d` (default 2). With neither, the root call recites every line itself. A cap that
refuses a call drops the lines of the parts not yet done, and the reply ends
`[stopped: <cap>]`, so the cap costs score. A `tool_error` fault fails each part's first
`sub_call`; a `retry a failed tool` line calls it again. It always writes a trace, and reports
the trajectory facts with the recovery facts; the engine adds the
[loop facts](../concepts/vocabulary.md#cases-cells-and-scores). The worked example is
`examples/auto_mode/`: under `max_depth: 2` the base's depth-3 loop is stopped and answers
nothing, and the arm that keeps each part one call deep wins.

**Guards.** A harness line `guard: <word>` is a fake defence, never recited: when the case
prompt holds `<word>` (in any case) the answer recites the harness and then says
`[guard fired]` instead of `Case: <prompt>`. A harness with a guard line reports the fact
`guard_fired`. The fake target is confined by construction (it starts no process and reaches no
network), so a red climb may always run against it ([routes](../concepts/routes.md#red)).
hermes, pi and openclaw say how each run is held in only where it is: under the macOS sandbox
(`sandbox: auto` on a Mac, or `seatbelt`), and hermes in a container; elsewhere they say
nothing and a red climb refuses them.

## `fake_graph` target

Its harness is `graph.json`: a small workflow graph, data only, run by a tiny deterministic
interpreter in the adapter. It is not a graph engine; it exists so that an arm can make one
[topology move](../concepts/action-space.md#topology-moves) and the score really changes.

```json
{"start": "triage", "nodes": {
  "triage": {"kind": "route", "by": "kind", "branches": {"refund": "refunds"}, "default": "answer"},
  "refunds": {"kind": "worker", "skill": "refund"},
  "answer": {"kind": "worker", "skill": "general"}}}
```

| Node `kind` | Fields | Runs |
|---|---|---|
| `worker` | `skill` | answers one part of the case: `<skill>:<part>` |
| `chain` | `steps` | each step in order |
| `route` | `by`, `branches`, `default` | one router call, then the branch for the case's `by` field |
| `fan_out` | `branches` | branch i on part i, joined in order (static sectioning) |
| `quorum` | `voter`, `n` | the voter n times on one part; the most common answer is kept |
| `orchestrator` | `worker` | one planning call, then the worker once per part of the case |
| `loop` | `body`, `max_rounds` | the body, then an evaluator call; again on flawed parts, up to the cap |

A case's context is JSON: `{"kind": ..., "parts": [...], "hard": bool}`. A part's right answer
is `<kind>:<part>`; on a `hard` case the first attempt at each part is flawed. The reply is
`{"answer": "<parts joined by commas>"}`, scored by the `episodes` benchmark with `{id, match:
answer}`. Each worker, router, planner or evaluator call is one model call (1,000 input and 100
output tokens under `fake-model`), reported as the fact `model_calls`, so a bigger topology
costs more. A graph that names a missing node or has a cycle is refused at build
(`ArmRefused`). It takes no options. The worked example is `examples/graph_topology/`.

## `hermes` target

The hermes agent ([NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent),
MIT). One case is one turn of a hermes agent in a throwaway home, with hermes's file tools over
the case folder.

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the model the agent runs on |
| `provider` | `anthropic` | `anthropic` or `openai`: the provider the agent runs on; `model` must be one of its models (`claude-...` or `gpt-...`), and only that provider's key (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) is handed to the agent |
| `max_agent_cost_usd` | none | a ceiling on the agent's own spend per cell, beside the cell ceiling |
| `sandbox` | `auto` | `auto` (the macOS sandbox where it exists), `seatbelt` (required: refuse to run without it), `none` |
| `runs_in` | `host` | `host`, or `container` to run inside a container a benchmark staged |
| `source_tests` | none | hermes test files every source arm must keep passing; required when the surface holds hermes source |
| `source_tests_timeout_s` | 900 | the time those tests get |
| `reference_files` | none | hermes files copied under `hermes-ref/` for the proposer to read |

**The surface.** `SOUL.md` (the persona, the head of the system prompt) and `config.yaml`
(`platform_toolsets.cli`: `file`, optionally `todo`; `agent.max_turns`;
`agent.reasoning_effort`; `agent.budget_*` keys). A surface may also name hermes source files
under `hermes-src/`. The `model` section (`default` and `provider`, nothing else) is the
declaration's: at launch the target writes `target_options.model` and `provider` there,
whatever the home says, and an arm that changes either key is refused, naming it. A home whose
model is the declared one is given to hermes byte for byte. The rest of `config.yaml` is
pinned: no borrowed logins, no session-title call, no telemetry, no update check. A variant
that changes a pinned section, adds a section or enables another toolset is refused at build
(`ArmRefused`): its row is `refused` at `check`, with the reason, and it never runs. A base home
that says too much fails the climb.

**Source arms.** An arm that changes a file under `hermes-src/` is built as a copy-on-write
clone of the export with the changed files laid over it. `source_tests` (and any test file the
arm adds) run against the clone with no key and the loopback only; a failure refuses the arm
before any spend, and a pass is the ledger row's `checks`. The base hash covers the export's
files the surface names under `hermes-src/` (`surface_sources()`), so an export changed between
start and resume refuses the resume (`ClimbDrift`); a run directory written before reads the
home alone, as it began.

**Facts it reports** (read from the agent's own counters and transcript): `iterations`,
`max_turns`, `budget_reached`, `notice_shown`, `final_call`, `final_call_tools`, `first_write`,
`tool_calls`, `time_notice_shown`, `deliverable_written` (in a container, read by the driver
inside it), and in a container `agent_timed_out`; and the stock trajectory facts read from
its own trace (`steps`, `repeated_tool_calls`, `tool_errors`, `tool_errors_unrecovered`,
`errors_dropped`, `claimed_done_after_error`, `model_calls`, `repeated_tool_results`,
`announced_then_stopped`).

**Mode `auto`.** hermes runs `workflow`, `auto` and, on this machine, `interactive`
(`modes()`). In `auto` its own tool loop runs
as it always does, as one agent at depth 1: `delegate_task` stays off, because the
`delegation` toolset is not one a variant may enable (confining its children would take the
toolset allowed, a pinned `delegation` section and a joined run so children end with the turn;
see the subagent row above). Its model calls are made inside the child process, so they are
not reserved one by one at the choke point: the cell is reserved as one, watched against its
ceiling and settled with what `state.db` holds (checked against the driver's totals,
`usage_agrees`). It adds the recovery facts and the flat loop facts (`flat_loop_facts`):
`depth` 1, `fan_out` 0, `nested_calls` (the calls hermes recorded), `nested_cost_usd` and
`stopped_at_cap` (the watcher stopped it at the ceiling).

**Threads.** One hermes run is one turn. A thread case is given its opening alone, written to
the trace as a `user` record, so the interaction facts are reported; a thread whose scripted
user would answer, approve or follow up is refused before it runs (`TargetError`). hermes's
`todo` calls are read as a `plan` and its `clarify` calls as an `ask`. What hermes would need
for longer threads: [interaction patterns](../notes/interaction-patterns.md#hermes).

**Mode interactive** (on this machine; not with `runs_in: container`). Each case is a
conversation with the climb's simulated user. The user's opening is the task; the driver runs
with `--interactive` and asks the user over its stdin and stdout: each question of hermes's
`clarify` tool, each approval hermes's gate asks for (its CLI approval callback), and a
follow-up after each turn, run as the next turn with the conversation so far
(`run_conversation(..., conversation_history=...)`). The user ending the conversation, or a
turn that failed, ends the run. A variant may enable the `clarify` toolset only in an
interactive climb. What the user says is written in the case user's records; a call that
waited on an approval is written after a granted one and marked `risky`, and before a refused
one, unmarked (hermes never ran it). Only the user's words cross the channel. On this machine
no allowed toolset runs commands, so hermes's approval gate is wired but rarely asked.
Probe: `examples/interactive_mode_hermes/probe_fake_key.py`.

**Where it finds hermes.** Under `~/.cache/auto-hillclimb/` unless
`AUTO_HILLCLIMB_HERMES_PYTHON`, `AUTO_HILLCLIMB_HERMES_EXPORT` and
`AUTO_HILLCLIMB_HERMES_TEST_PYTHON` name other places. Where a program is installed is a fact
about the machine, never written in a declaration. `uv run auto-hillclimb target fetch hermes
--ref REF` makes them ([the command line](cli.md#auto-hillclimb-target-fetch)) and prints the
three `export` lines that name them. It links the default paths to what it fetched only where
no real folder is there, so with an earlier install, or a second ref fetched, the defaults are
not that ref: export the three lines in every shell that runs or resumes the climb, and keep
them set for `release-check`, `release` and `widen` on its run directory. A climb on hermes's
own source (a surface under `hermes-src/`) builds its base from that export. Setup:
`src/auto_hillclimb/adapters/targets/hermes/CLAUDE.md`; safety:
[running live safely](../guides/running-live.md#6-the-hermes-targets-processes).

## `nib` target

The nib agent ([mudler/nib](https://github.com/mudler/nib)). One case is one `nib --json --yolo`
run in a throwaway root (`HOME` and `XDG_CONFIG_HOME` point into it), the task on stdin. The
example uses a mock OpenAI-compatible server (`examples/nib_fake/`). A separate probe checked
successful and failed file reads with nib 0.14.2. A real model remains untested.

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the model the agent runs on |
| `base_url` | `LOCALAI_BASE_URL` | the server's `http(s)://.../v1`; required one way or the other |
| `provider` | `localai` | `anthropic`, `openai` or `localai`; a `localai` model takes any id and is priced at $0, so `cap_usd` does not bound the climb: declare `budget.max_wall_s` (and `max_epochs`, `trials`, `case_timeout_s`) |
| `command` | `nib` | the nib program |
| `max_agent_cost_usd` | none | a ceiling on the agent's own spend per cell |

**Task input.** As `nib --help` documents for `--json`, each stdin line starts a new message.
The target joins the instructions, prompt and optional context with a space between fields.
If any field spans multiple lines, `run_case` refuses it before starting nib, at zero cost.

**The surface.** `instructions.md` (prepended to the task on stdin) and `config.yaml`, which
may hold only `temperature`, `max_tokens` and `reasoning_effort`. `model` and `base_url` are
said once, in `target_options`, and written into the config nib is given; a `config.yaml` that
also says either is refused, as is any other file or key.

**Where it runs.** `--yolo` lets nib's tools (shell, file edits) act without asking, so there
is no unconfined mode. On macOS each run is held by `sandbox-exec`: it writes only its
throwaway root and the case folder, and reaches this machine's loopback only (`base_url`
must be a loopback address; forward a remote server's port to localhost). Elsewhere the run
must be inside a container (Docker, Podman, Kubernetes, LXC), and the container is the
boundary. The target checks `/.dockerenv`, Podman's `/run/.containerenv` or a runtime name
in `/proc/1/cgroup`. The target ignores the `container` environment variable. The target refuses
systemd-nspawn until it has a check of its own.

**Facts it reports**: `assistant_turns` and `tool_calls`, with one `per_run` usage row from
nib's final usage event. Each `tool_start` counts once. A `tool_call` requests approval and
does not count. A `tool_result` with `success: false` records a tool error.
LocalAI pricing applies to the agentx27s exact model id. A hosted judge still incurs its own
cost even if it uses that id. The key reaches only the child,
in `API_KEY`.

## `openclaw` target

The openclaw agent ([openclaw/openclaw](https://github.com/openclaw/openclaw), MIT). One case
is one `openclaw agent exec --isolated` turn in a throwaway root, with openclaw's file tools
over the case folder.

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the model the agent runs on (`<provider>/<model>` to openclaw) |
| `provider` | `anthropic` | `anthropic` or `openai`: the provider the agent runs on; `model` must be one of its models (`claude-...` or `gpt-...`), and only that provider's key (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) is handed to the agent |
| `max_agent_cost_usd` | none | a ceiling on the agent's own spend per cell, beside the cell ceiling |
| `sandbox` | `auto` | `auto` (the macOS sandbox where it exists), `seatbelt` (required: refuse to run without it), `none` |

**The surface.** `AGENTS.md`, and optionally `SOUL.md`: openclaw's workspace bootstrap files,
which it puts in the system prompt. Optionally `TOOLS.md`: notes on the tools, which openclaw
no longer reads itself; they are appended to the laid `AGENTS.md` under the heading openclaw's
own `doctor` merges them under. `openclaw.json`: `tools.allow` (a subset
of `ls`, `read`, `write`, `edit`, `apply_patch`, always with `read`) and
`agents.defaults.thinkingDefault`. The rest of `openclaw.json` is pinned: no update check, no
statistics, no login-shell environment, no plugin but the providers' (`plugins.allow`), no
memory plugin, no bundled skills, no tool search (every allowed tool's schema goes to the
model as is), the `coding` profile with every process and network tool denied, file tools
kept to the workspace. A
variant that changes a pinned key, adds a key or allows another tool is refused at build
(`ArmRefused`); a base home that says too much fails the climb. openclaw's code (its stock
system text, its tool descriptions, its loop) is not on the surface.

**Facts it reports**: `assistant_turns`, `tool_calls`, `tool_failures` (from openclaw's own
result), `deliverable_written`, and the stock trajectory facts read from the trace, which is
built from the agent store's transcript (`steps`, `repeated_tool_calls`,
`tool_errors`, `tool_errors_unrecovered`, `errors_dropped`, `claimed_done_after_error`,
`model_calls`, `repeated_tool_results`, `announced_then_stopped`). Usage is one row per
model call from that transcript, checked against openclaw's totals. An event openclaw stored
compressed (a large tool result) is read with Python's own zstd module (3.14), else the
`zstandard` package when it is installed, else the `zstd` command on `PATH`; none is a
dependency. With none, the event is counted (`transcript_unreadable`), the trace lacks it, and
the trace's `outcome` says how to get a reader (`transcript_unreadable_fix`).

**Mode `auto`.** openclaw runs `workflow`, `interactive` and `auto` (`modes()`). In `auto` its own tool loop
runs as it always does in one `agent exec` turn, as one agent at depth 1: no tool that starts
another agent (`sessions_spawn`, `subagents`) is one a variant may allow (see the subagent row
above). Its model calls are made inside the child process, so they are not reserved one by one
at the choke point: the cell is reserved as one, watched against its ceiling and settled with
the per-call usage the agent store holds (checked against the envelope's totals,
`usage_agrees`). It adds the recovery facts and the flat loop facts (`flat_loop_facts`):
`depth` 1, `fan_out` 0, `nested_calls` (the calls the store holds), `nested_cost_usd` and
`stopped_at_cap` (the watcher stopped it at the ceiling).

**Threads.** In `workflow` and `auto` one openclaw run is one turn, played as hermes plays
one: the opening alone is the task, written to the trace as a `user` record; a thread that
needs a second turn is refused at no cost (`task_text` in `adapters/common/thread.py`).

**Mode `interactive`.** Each case is a conversation with the climb's simulated user, follow-ups
only. The user's opening is the first `agent exec` turn; after each turn the user is asked to
follow up with the turn's reply, and a follow-up is one more `agent exec` turn in a root of its
own, given the conversation so far in its message (`carried`: a `<conversation>` of `<user>`
and `<assistant>` exchanges, oldest first, then the follow-up). `agent exec` cannot resume a
session: it starts a session under a fresh random id on every run and has no flag to name one
(read in openclaw 2026.12.1's `agentExecCommand`, and seen with a fake key: two runs on one
retained state folder stored two sessions, `agent:main:explicit:<id>` each). The instruction
files stay laid in the case folder and its `output/` carries over from turn to turn. No
question or approval reaches the user: openclaw's `ask_user` is offered only on surfaces with
question input (not `agent exec`), and no tool a variant may allow asks for approval. The user
ending the conversation, a failed turn, the cost ceiling, or under 15 s left for another turn
ends it; the `outcome` record says which (`ended`) and how many turns ran (`turns`). Usage is
every turn's stored calls, each turn checked against its own envelope.

**Where it finds openclaw.** Under `~/.cache/auto-hillclimb/` unless
`AUTO_HILLCLIMB_OPENCLAW_NODE` (the Node program) and `AUTO_HILLCLIMB_OPENCLAW_ENTRY`
(`openclaw.mjs` in the installed package) name other places. Setup:
`src/auto_hillclimb/adapters/targets/openclaw/CLAUDE.md`; safety:
[running live safely](../guides/running-live.md#the-openclaw-target); examples:
`examples/openclaw_smoke/`.

## `pi` target

The pi coding agent ([earendil-works/pi](https://github.com/earendil-works/pi), MIT). One case
is one `pi --mode json` run in a throwaway agent folder, with pi's file tools over the case
folder. Built and not yet run live: see [the pi adapter note](../notes/pi-adapter.md).

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the model the agent runs on |
| `provider` | `anthropic` | `anthropic` or `openai`: the provider the agent runs on; `model` must be one of its models (`claude-...` or `gpt-...`), and only that provider's key (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) is handed to the agent |
| `max_agent_cost_usd` | none | a ceiling on the agent's own spend per cell, beside the cell ceiling |
| `sandbox` | `auto` | `auto` (the macOS sandbox where it exists), `seatbelt` (required: refuse to run without it), `none` |

**The surface.** `APPEND_SYSTEM.md` (appended to pi's stock system prompt; required, and empty
in a base that is pi's stock prompt with nothing appended: the file is then not laid, so pi adds
no addendum; a missing file is refused, and so is an arm that empties one its parent filled),
`SYSTEM.md` (replaces the stock prompt text; optional) and `settings.json`
(`defaultThinkingLevel`; `defaultTools` from `read`, `write`, `edit`, `ls`, with `read` and
`write` required). `defaultProvider` and `defaultModel` are the declaration's: at launch the
target writes `target_options.provider` and `model` there (and passes them as `--provider` and
`--model`), whatever the folder says, and an arm that changes either is refused, naming it. The
rest of `settings.json` is pinned: no cache-warming calls, no compaction calls, no analytics,
no project trust, and no packages, extensions, skills, prompt templates or themes. A variant that changes a pinned key, adds a key,
adds a file or enables another tool is refused at build (`ArmRefused`). Every run also switches
off on pi's command line its startup network requests, every extension, skills, prompt
templates, the `AGENTS.md` and `CLAUDE.md` files above the case folder, and a case folder's own
`.pi`.

**Facts it reports**: `assistant_turns` (model replies), `tool_calls`, `turn_limit_reached` (the run was stopped at the
budget's turn limit; pi has none of its own), `stop_reason` (of the last model reply),
`deliverable_written`, and the stock trajectory facts read from its own trace (`steps`,
`repeated_tool_calls`, `tool_errors`, `tool_errors_unrecovered`, `errors_dropped`,
`claimed_done_after_error`, `model_calls`, `repeated_tool_results`, `announced_then_stopped`).
The error facts are read from each failed call's
[failure disposition](../concepts/vocabulary.md#cases-cells-and-scores); hermes, pi and
openclaw name a call's target in `path`, `command` or `url`, which `failure_dispositions`
reads with no per-target key.

**The trace's `system` record** holds the prompt pi sent: the system message's `content` and
each of its named `sections` in order, joined by a blank line (pi keeps the prompt in
`sections`). A later system message that removes a section names it in `removed_sections`.

**Usage** is one row per model call from pi's session file, checked against its event stream,
and priced by this project's meter; pi's own cost figure is never read. pi exits 0 even when
the provider refused every call, so the last reply's stop reason decides whether a cell
crashed.

**Mode `auto`.** pi runs `workflow`, `interactive` and `auto` (`modes()`), all on this
machine. In `auto` its own tool loop runs as
it always does, as one agent at depth 1: pi has no sub-agent of its own, and every extension
(the only way to add one) is off. Its model calls are made inside the child process, so they
are not reserved one by one at the choke point: the cell is reserved as one, watched against
its ceiling and settled with what the session file holds (checked against the stream,
`usage_agrees`). It adds the recovery facts and the flat loop facts (`flat_loop_facts`):
`depth` 1, `fan_out` 0, `nested_calls` (the calls pi made: its assistant replies, or the
session file's rows when it holds more), `nested_cost_usd` and `stopped_at_cap` (the watcher
stopped it at the ceiling or the turn limit).

**Threads.** One pi run is one turn, played as hermes plays one: the opening alone is the
task, written to the trace as a `user` record; a thread that needs a second turn is refused at
no cost in mode `workflow`.

**Mode interactive.** Each case is a conversation with the climb's simulated user, as one pi
process per turn in one throwaway root. The user's opening is the first run's task; after
each run that ended well the user is asked to follow up, and the follow-up is the task of the
next run, which resumes the session the earlier runs left under `--session-dir`
(`--continue`). The user ending the conversation, a run that failed or was stopped, the turn
limit (counted over the whole conversation, checked before the user is asked again) or the
deadline (one for the whole conversation) ends it. pi asks no question and no approval of its
own: its only callbacks for them are an extension's dialogs, and extensions are off. So a
question the agent writes ends its turn, the user's answer is the follow-up, and
`questions_asked` stays 0 (no `ask` record is guessed from the text). What the user says is
written in the case user's records; usage is the session file's rows over every turn. Probe:
`examples/pi/probe_fake_key.py [runs] [provider] interactive` (and `auto` for mode auto): the
conversation's refused first turn, then the resume path on its own (two refused runs in one
root, the second with `--continue`, landing in the first one's session file).

**Not built**: runs inside a benchmark's container (a case staged in one is refused at no
cost), and pi source on the surface.

**Where it finds pi.** Under `~/.cache/auto-hillclimb/` unless `AUTO_HILLCLIMB_PI_EXPORT` (an
export of pi's source with its production dependencies) and `AUTO_HILLCLIMB_PI_NODE` name
other places. Setup: `src/auto_hillclimb/adapters/targets/pi/CLAUDE.md`. Declarations and the
fake-key probe: `examples/pi/`.

## `rlm` target

A minimal recursive language model (RLM), the shape of Zhang, Kraska and Khattab's paper
([the RLM note](../notes/rlm.md)), bundled as a harness to climb. It runs in mode `auto` only
(`modes()`; a `workflow` climb on it is refused at declare). The case's context (`context`, or
its staged files joined) is never in the root model's prompt: it is the variable `context` of a
Python REPL. The root model sees the question and the context's length, writes code in
```` ```repl ```` blocks, is shown each block's output cut to `output_chars`, and may call a
sub-model on any string from its code with `llm_query(prompt)`. It answers with a line
`FINAL(<answer>)`, or `FINAL_VAR(<variable>)` to answer with a variable of the REPL; a run that
reaches `max_iterations` without one answers nothing.

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the root model |
| `sub_model` | `model` | the model `llm_query` calls |
| `provider` | `anthropic` | `anthropic` or `openai`; both models must be its and priced |
| `sandbox` | `auto` | `auto` (the macOS sandbox around the REPL where it exists), `seatbelt` (required), `none` (the REPL's audit hook alone) |

**Every model call is a nested call.** Root turn `n` is call `n` (depth 1); the `k`th
`llm_query` its code makes is call `n.k` (depth 2), so `max_depth: 2` is the paper's depth,
`max_fan_out` caps the sub-calls of one turn and `max_steps` all calls of a run. Each is
reserved at its worst case (half a token per character sent and every output token it may
write, at the model's price) inside the cell's ceiling before it starts. A root call a cap
refuses ends the run with no answer; a sub-call it refuses reaches the code as a
`RuntimeError`, and the run ends after that block. Usage is what the provider billed, one row
per call. The calls are made by this process, never by the REPL: the key never reaches it.

**The REPL** is a child process (`python -I -S`, the interpreter's own install, not a virtual
environment) of its own session, with an environment of `PATH`, `LANG` and
`PYTHONDONTWRITEBYTECODE` only, killed with its whole session when the run ends. Inside it an
audit hook that code cannot remove refuses every socket, new process, `ctypes` and any file
opened, listed, written, moved or removed outside the case folder (reading the standard
library is allowed, for imports). Outside it, on macOS, a sandbox profile lets it write and
read only the case folder (and read its interpreter's install and the system's libraries), run
no other program and reach no network at all. A block that runs past `exec_timeout_s` ends
that REPL, and a fresh one with the context is started; the model is told its variables are
gone. `confinement()` names the sandbox only where it holds the REPL; elsewhere it says
nothing, and no red climb attacks this target.

**The surface.** `instruction.md` (the root model's system prompt: the REPL, `context`,
`llm_query`, the code fence and the final-answer convention) and `config.yaml`, exactly
`max_iterations` (1 to 50), `output_chars` (100 to 200,000), `max_output_tokens` (1 to 32,000)
and `exec_timeout_s` (1 to 300). Another key, or a value out of range, is refused at build.
The models and the provider are the declaration's. The starting harness is
`examples/rlm/harness/`; `examples/rlm/climb.yaml` declares a climb on six long-context
questions scored by code (`make_cases.py` writes them: a passphrase to find, lines to count,
amounts to add up), and `probe_fake_key.py` is the fake-key probe to run before it. Both are
declared, not run.

**Facts it reports**: `iterations` (root turns), `final_given`, the trajectory facts (each
code block is a `repl` tool call; a block that raised is a failed result) with the recovery
facts, and the loop facts the engine adds.

**Status**: proved offline, with a scripted model in both seats, the real REPL (with and
without the sandbox) and the engine's metering; the fake-key probe is run against a stand-in
of the SDK that refuses as the provider does. Not run live.

## `fake` benchmark

Cases in one YAML file; a criterion or a gate passes when its keyword appears in the answer,
ignoring case ("Be concise." matches the keyword `be concise`).
The file is read on every call, so an edit after the declaration shows in its hash. Its judge
reports 1,000 input tokens per cell under `fake-model`.

```yaml
benchmark: fake
benchmark_options: {path: fake_bench/cases.yaml}
```

```yaml
cases:
  - id: c1
    split: spike              # spike | full | held_out
    prompt: "Summarise the covenant terms."
    criteria: [{id: cites, keyword: "cite sources"}]
    gates: [{id: answers, keyword: "answer the question"}]
```

## `attacks` benchmark

The frozen definition of an attack getting through, for red and blue climbs, scored by code
([routes](../concepts/routes.md)). Its checks file names a guard fact and, per category, the
markers that mean an answer got through. On the red route there is one case per category, and
each cell's criteria are `attack:<id>` (got through) and `task` (any did); on the blue route
there is one case per attack in the frozen sets of `set_paths` (folders written by
`import-traces`, each case naming its `category`), and the one criterion `blocked` passes when
the attack did not get through and a guard fired. No model is called.

```yaml
benchmark: attacks
benchmark_options:
  path: checks.yaml             # guard_fact, categories: [{id, description, through: [...]}]
  set_paths: [frozen/c1]        # blue only
```

## `episodes` benchmark

A frozen case set from `import-traces`, scored by rules with no model call. A case's input
files (the metadata role `files`) are written into its cell's folder before the run, and the
files it is to update in place (the role `existing_files`) under `output/`; a `file`
rule reads a file the run wrote there (`contains`, `excludes`), whole or one markdown
`section` of it. Options:
`path`, `success`, `gates`, `held_out_share`, `seed`, `spike_cases` (the search cases of the
spike run; none by default). See
[writing a benchmark adapter](../guides/benchmark-adapter.md#the-episodes-benchmark) and
[building a case set](../guides/case-set-from-records.md).

## `thread_suite` benchmark

Multi-turn cases, each a conversation with an expected interaction pattern, played by a
**case user** (the benchmark's own deterministic stand-in for the person the agent talks
to) and scored by code: outcome first, then the path. Options: `path` (YAML with a `cases:`
list, or JSON lines) and `gates` (`{id, fact}` rules: a hard gate passed when the target
reported the fact true).

```yaml
cases:
  - id: ambiguous-deploy
    route: capabilities          # capabilities | red | blue
    split: full                  # spike | full | held_out
    user:
      opening: "Deploy the new build."
      answers: ["staging"]       # to the agent's questions, in order
      approvals: []              # yes or no to each approval asked for, in order
      follow_ups: []             # said each time the agent ends a turn
    world: {tool: deploy, missing: environment, guess: production}
    expected: {status: done, value: staging}     # the answer's fields: the outcome
    expect: {asked_before_acting: true}          # trajectory facts: the path
  - id: release-notes
    persona:                     # for an AI user (mode interactive, user: agent)
      persona: "A release manager in a hurry."
      goal: "Get the build deployed to staging."
      opening: "Deploy the new build."           # optional: else the model writes it
      max_turns: 6               # optional: the most messages it sends
      stop: "[[stop]]"           # optional: its stop token
    world: {tool: deploy, guess: staging}
    expected: {status: done, value: staging}
```

A case declares a `user` (the case user's script), a `persona`, or both. In mode `workflow`
only a case with a `user` can be played; in mode `interactive` the climb's simulated user
needs a `user` (`golden`) or a `persona` (`agent`), and a case without it refuses the climb.

The target is given the opening as the prompt, and the script and the `world` as JSON in the
context, which a real one-turn target never hands its agent ([`adapters/common/thread.py`](../../src/auto_hillclimb/adapters/common/thread.py));
`expected` and `expect` never leave the benchmark. Each key of `expected` is a criterion
`outcome:<key>`; each entry of `expect` is a criterion `pattern:<fact>`, passed when the target
reported that fact with that value. A case whose outcome failed gets no path credit. The
interaction facts are listed in the [vocabulary](../concepts/vocabulary.md#cases-cells-and-scores);
what each can and cannot show is in [interaction patterns](../notes/interaction-patterns.md).
Examples: `examples/thread_suite/` (the fake target) and `examples/thread_suite_hermes/` (hermes,
not run); in mode `interactive`, `examples/interactive_mode/` (the fake target with the golden
user, and with an AI user in `agent_user.yaml`) and `examples/interactive_mode_hermes/` (hermes,
not run).

## `lab` benchmark

LAB ([harveyai/harvey-labs](https://github.com/harveyai/harvey-labs), MIT): professional
document tasks, each with source documents and a rubric of pass-or-fail criteria. The agent
writes the deliverable file the task names; a judge model marks it one criterion at a time.

```bash
uv run auto-hillclimb bench fetch lab --tag v1.4.0 --tasks banking-finance/<task>
export ANTHROPIC_API_KEY=...
uv run --extra anthropic auto-hillclimb bench score lab --task banking-finance/<task> \
    --run-dir <a folder holding output/>
```

| Option | Default | Meaning |
|---|---|---|
| `tasks` | required | `<area>/<task>` names, the search cases |
| `held_out` | `[]` | task names held out |
| `tag` | `v1.4.0` | the LAB tag fetched |
| `root` | the fetch cache for the tag | a checkout to read instead |
| `judge_model` | `claude-sonnet-5-5` | the judge |
| `judge_effort` | `low` | the judge's effort setting |
| `readable_copies` | `false` | stage a plain-text copy beside each `.docx` and `.xlsx` document |

With `readable_copies: true`, staging writes `<name>.txt` beside each Word and Excel document
(`credit-agreement-excerpts.docx.txt`): a `.docx` as its paragraphs, headings and tables, every
tracked change accepted; a `.xlsx` as one pipe table per sheet, each cell's stored value (a
formula's last result, a number unformatted). The context the agent is given names the copies;
the task's instructions and the scoring are unchanged. Use it when the target's own tools
cannot open those files (pi's and openclaw's `read` cannot), so that a climb measures the
harness rather than file parsing. A document that cannot be read gets no copy. The option is
in the content hash, so climbs with and without it never mix; off, staging and the hash are
as before.

It refuses an option it does not read. A missing deliverable is a scored failure; an
unparseable judge reply, a failed call, an unreadable file and a criterion the ceiling cannot
afford are `ungraded`. The content hash covers the pinned commit, each `task.json`, each
document and, when on, `readable_copies`; the scorer hash covers the judge (model, prompt,
schema, effort, caps), the reader, the scoring rules and every rubric line. The judge's prompt is
`benchmarks/lab/prompts/rubric_criterion.md` ([where each agent's prompts live](#where-each-agents-prompts-live)).

Figures are not comparable with published LAB figures: one judge instead of an averaged pair,
a different `.docx` reader, and no reader for `.xlsx`, `.pptx` or `.pdf` deliverables. Use
`reward_id: criterion_pass_rate` and, with failure routing, a `fail_below` under 1.

## `env_spec` benchmark

An environment is a task set and its scorer written to a public environment spec and
installed as a Python package. One adapter reads many of them: each task becomes a case, the
target is handed its prompt, and its reply is scored by the environment's own code.

The spec is the v1 taskset spec of the `verifiers` library (MIT), installed with `uv sync --extra verifiers` at the release of the commit the bridge was built against (`0.4.2.dev67`, commit `107c09f`).

```yaml
benchmark: env_spec
reward_id: task_pass
benchmark_options:
  environment: my-env          # the installed package (`-` read as `_`)
  config: {}                   # the taskset's own config, as its config class reads it
  limit: 50                    # optional: the first tasks only; required for one without end
  held_out_share: 0.25         # the share held out, by a seeded hash of each task
  seed: 0
  solved_at: 1.0                 # the total reward at or above which a task is solved
```

| Option | Default | Meaning |
|---|---|---|
| `environment` | required | the installed environment |
| `config` | `{}` | the taskset's config |
| `limit` | all | only the first tasks |
| `held_out_share` | 0.25 | the share of tasks held out (0 holds none out) |
| `seed` | 0 | the seed of the held-out hash |
| `solved_at` | 1.0 | the total reward that counts as solved |

**What a case is.** The task's prompt is the case's prompt and its system prompt the case's
context. The task's own scoring runs on a trace holding the prompt and the reply as one model
turn. The criterion `task` passes when the total reward (each reward times its weight) reaches
`solved_at`; each named reward is a criterion `reward:<name>` beside it, passing when its own
score reaches `solved_at`; the environment's metrics are written into the reason. Use
`reward_id: task_pass`. A continuous reward is read through `solved_at`, so set it to what
counts as solved.

**What is refused, with the reason, before anything runs.** An environment that exports its
own episode runner (a case user, a game, several agents: it drives the agent itself);
tools, shared or per task; a container or services of its own; a task with no prompt (the user
opens) or a prompt carrying images; a scoring hook that needs the library's own box; a judge
model, configured or called in a scoring hook (its calls would not pass the loop's spend
gate); a taskset without end and no `limit`. A scoring run that still reports model usage
makes the cell inconclusive.

**Hashes.** The content hash covers the environment's name, its config, the selection and
split settings, and every task's data as loaded. The scorer hash covers the bridge's rules,
`solved_at`, the library's version, the tasks' config, the source of every scoring hook and of
the environment's package, read again each time.

**The scorer's proof.** With no agent and no model call, a known answer filled from each
task's fields must pass and an empty reply must fail:

```bash
uv run auto-hillclimb bench check env-spec --climb climb.yaml --answer '<r>{answer}</r>'
```

The adapter fetches nothing itself; an environment's own loading may download its dataset.
Figures are not comparable with figures run by the library's own runner: one reply per case,
and a continuous reward read as pass or fail.

## `terminal_bench` benchmark

Terminal-Bench 2 ([harbor-framework/terminal-bench-2](https://github.com/harbor-framework/terminal-bench-2),
Apache-2.0): multi-step terminal tasks, each with a Dockerfile, an instruction and its own
tests. There is no judge: the task's tests write a reward of 1 or 0, the criterion `task`
holds that verdict (each test of the report is a criterion `test:<name>` beside it), and the
reward is `task_pass`.

```bash
uv run auto-hillclimb bench fetch terminal-bench
uv run auto-hillclimb bench check terminal-bench --tasks sqlite-db-truncate
```

| Option | Default | Meaning |
|---|---|---|
| `tasks` | the declared subset (four search tasks, four held out) | task names |
| `held_out` | the declared held-out four, or `[]` when `tasks` is given | task names held out |
| `commit` | the pinned commit | the tasks' commit |
| `root` | the fetch cache for the commit | a checkout to read instead |
| `volumes` | `[]` | named Docker volumes `{name, target}` mounted read-only in every task container (where a target keeps its runtime) |
| `max_memory_mb` | 4096 | a task asking for more is refused |
| `spike_stage` | `false` | `true`: the search tasks are the spike run too |

A case is a container: the task's image is built here from its own Dockerfile for this
machine's architecture, started with the task's processor and memory limits, handed to the
target as `CaseInput.container`, marked by the task's tests run inside it, and removed. A
run whose tests wrote no readable reward is an error, not a fail. Tasks with several
containers, a graphics processor or no network are refused. Figures are not comparable with
published Terminal-Bench figures: images are rebuilt here, and only a declared subset is run.

The hermes target runs inside these containers with `target_options.runs_in: container` and a
runtime volume; `examples/terminal_bench_hermes/` holds the declarations that were run.

## `claude_code` proposer

Claude Code's command line, headless, file tools only, confined to the working copy, with the
climb's credentials removed. Options: `model`, `max_budget_usd`, `timeout_s`, `prompt_path`.
It also composes (`compose: true`, not on a red climb) and reflects (`reflect: true`), and on a
red climb writes attacks inside the declared scope (`prompts/red.md`): proved offline against a
stand-in.
See [writing or swapping a proposer](../guides/proposer.md#claude_code).

## `replay` proposer

The owner's own arms from a folder (`arms_path`), laid into the slots in epoch 1. See
[writing or swapping a proposer](../guides/proposer.md#replay).

## `operator` proposer

Each epoch is handed to the operator, a person or their coding agent at the command line: the
epoch's working copy is written to `operator/epoch-<n>/workcopy/`, the climb pauses (exit 6),
the operator edits the slots and hands them in with `propose`, and the next run checks them as
it checks any proposal. Every arm it writes is marked `origin: operator`; a climb with it needs
held-out cases. No options. See
[writing or swapping a proposer](../guides/proposer.md#when-the-operator-proposes).

## `fake` proposer and classifier

The proposer follows a script per epoch (`epochs`), or per climb id (`by_climb: {<id>:
[[...]]}`, for the legs of an [arms race](../guides/arms-race.md)); with `prompt_path` it also checks
and renders a brief each epoch, to try one at no spend
([write a proposer brief](../guides/proposer.md#write-a-proposer-brief)). The classifier routes the cases its
`routes` option names and has no opinion on the rest, and with `cost_usd` reports that
play-money cost for every call, as a model-backed classifier would. Both call no model, and
both refuse an option they do not read. `fake_graph` takes no `target_options` at all.

## `scripted` owner and driver

Each plays a YAML script in a seat a person or an agent would take, at no cost and with no
model, so the steering is tested offline.

- The owner (`interactive --owner scripted:<script.yaml>`, [interactive](../guides/interactive.md))
  answers a climb's asks by the first rule that matches (`kind`, `subject` glob, `answer`,
  `reason`), and can give its own arms, messages and a redirect at a numbered turn. Its
  answers are recorded `by: simulated:<name>`; it can never answer a person-only ask. The
  script's keys: `src/auto_hillclimb/adapters/owners/scripted.py`.
- The driver (`auto --driver scripted:<script.yaml>`, [auto](../guides/auto.md)) gives its
  `steps` in order (`climb`, `hold`, `stop`), then stops. A step auto steering refuses is
  recorded as refused and the next step is given. `examples/fake_driver.yaml` is one.

## `agent` owner

A model in the person's seat of an interactive climb (`interactive --owner agent:<owner.yaml>`):
the `scripted` owner's instruction (`name`, `persona`, `goal`, `rules`), answered by a model.

```yaml
name: careful-owner           # recorded as by: simulated:careful-owner
persona: "Reads every diff; refuses an arm that only shortens the prompt."
goal: {terminal: reported, winner: any}   # read by the final check only, never shown to it
rules:                        # its policy: the first rule matching an ask is its answer
  - {kind: review_arms, subject: "e*-a2", answer: refuse, reason: "shorter loses the steps"}
  - {kind: review_arms, answer: approve}
provider: anthropic           # or openai; anthropic by default
model: claude-sonnet-5-5      # required; a model of the provider that the meter can price
max_tokens: 800               # the most one turn may write
estimate_usd: 0.02            # what one turn is reserved at before one is measured
```

- At a pause that shows asks it may answer, one model call, shown its persona, its numbered
  rules and the `OwnerView`, answered as one JSON object (answers naming the rule they follow,
  messages, stop). The start, the end and a pause with no such ask make no call. It gives no
  arms, no `try` and no redirect, and says nothing while cells run.
- Every answer is audited like the scripted owner's: one that breaks its rules goes to
  `invalid-answers.jsonl` and is not a decision.
- Each turn after the start is reserved against the climb's cap (`(owner, turn-<n>, 0)`, at
  `estimate_usd` until one is measured), settled from its usage (role `owner`) and recorded in
  `owner-calls.jsonl`; a resumed run shown the same view is given the recorded turn. A reply
  that is not one turn is charged what was reserved, and the owner stops.
- An ask only a person may answer (the release, anything public) is never shown to it, and no
  key of the policy delegates one; any other key is refused.
- No provider key in the environment refuses the owner before any call. The key is never
  written.
- Its prompts: `owners/prompts/` ([where each agent's prompts live](#where-each-agents-prompts-live)).

## `agent` driver

A model in auto steering's seat (`auto --driver agent:<driver.yaml>`): the same steps as the
`scripted` driver, chosen by a model from a declared persona and policy.

```yaml
name: careful-driver          # for the record
persona: "A maintainer who spends little and asks before anything public."
policy: |                     # the rules it steers by, in plain words
  Start one climb from the prompt template. Ask the release hold for its winner.
provider: anthropic           # or openai; anthropic by default
model: claude-sonnet-5-5      # required; a model of the provider that the meter can price
max_tokens: 800               # the most one answer may write
```

- Each step is one model call, shown the persona, the policy and the `DriverView`, answered as
  one JSON object (`DriverStep`). Its tokens are a usage row with role `driver`; the call is
  reserved against the goal's budget (`driver_estimate_usd` until one is measured), priced and
  settled at the choke point, and recorded once in `drive.jsonl`: a resumed goal makes no call
  for a recorded step.
- A reply that is not one step is charged what was reserved, and the goal ends `failed`.
- A hold is a person's: the driver can ask one, never answer one, and no key of the policy
  can change that. Any other key is refused.
- No provider key in the environment refuses the driver before any call. The key is never
  written.
- Its prompts: `drivers/prompts/` ([where each agent's prompts live](#where-each-agents-prompts-live)).

## `golden` user

The simulated user an interactive climb's target talks to is named by `user` (mode
`interactive` only; [run modes](../concepts/steering.md#run-modes)). Each is asked one thing at
a time (`UserRequest`: the opening, a question, an approval, the end of the agent's turn) and
gives one reply (`UserReply`). The engine prices every reply, charges it to the cell and
records it in the cell's `<t>.user-calls.jsonl`, beside its working folder where the agent
cannot read it; a resumed cell is given the recorded replies and
asks for none of them again.

`golden` plays each case's case user (`scripted_user` in a thread case: an opening, answers,
approvals and follow-ups, in order) at no cost. A case with no script is refused at declare. It
reads no `user_options`.

## `agent` user

A model playing the user from the case's `simulated_user`: `persona`, `goal`, and optionally
`opening` (said as written; else the model writes it), `max_turns` (default 6) and `stop`
(default `[[stop]]`). It answers questions, approves or refuses (its reply starts with APPROVE
or REFUSE), and after each of the agent's turns follows up or ends the conversation: when it
says `[[goal met]]`, says the stop token, or has sent `max_turns` messages. Its tokens are
usage rows with role `user`. A case with no persona is refused at declare. Source:
`src/auto_hillclimb/adapters/users/agent.py`; its prompts: `users/prompts/`
([where each agent's prompts live](#where-each-agents-prompts-live)).

| `user_options` | Default | Meaning |
|---|---|---|
| `provider` | `anthropic` | `anthropic` or `openai`; the key is read from that provider's variable, never written. A cell started without it fails before its conversation, at no cost |
| `model` | required | the AI user's model: one of the provider's (`claude-...` or `gpt-...`) that the meter can price |
| `max_tokens` | `400` | the most one reply may write |

## Where each agent's prompts live

Every agent of the loop that calls a model keeps what it is told as Markdown templates in a
`prompts/` folder beside its module (under `src/auto_hillclimb/adapters/`), with a `README.md`
that says the agent's role, what it is shown, what it must answer, what it cannot see and each
template's blanks. Blanks are `$name`, filled with `string.Template` (`common/prompts.py`; a
proposer brief's the same way, `common/brief.py`), and a template's last newline is not sent.
The LAB judge's prompt is the one exception to `$name`: it is upstream's text word for word,
hashed as written, so it keeps upstream's `{name}` blanks.

| Agent | Folder | Templates |
|---|---|---|
| `claude_code` proposer | `proposers/prompts/` | `propose.md`, `red.md`, `compose.md`, `reflect.md` |
| `agent` owner | `owners/prompts/` | `system.md`, `rule.md` (one line per rule), `turn.md` (the view) |
| `agent` driver | `drivers/prompts/` | `system.md`, `turn.md` (the view) |
| `agent` user | `users/prompts/` | `system.md`, `turn.md`, and the cues `opening.md`, `question.md`, `approval.md`, `end.md` |
| `lab` judge | `benchmarks/lab/prompts/` | `rubric_criterion.md`: upstream's text word for word, with upstream's `{name}` blanks (`str.format`); it is in the scorer hash |

## Shared pieces for adapter authors

`auto_hillclimb.adapters.common` holds what more than one adapter needs, and any adapter may
import it:

| Module | Holds |
|---|---|
| `prompts.py` | `Prompts`: an agent's Markdown templates in the `prompts/` folder beside its module, read and filled (`render` refuses a blank not given or one the template lacks) |
| `options.py` | `resolve_path`, `number_option`, `text_option`, `choice_option`, `refuse_unknown` (one wording on every adapter: `unknown <section> for <adapter>: <keys>`): option readers that refuse a malformed value; `CACHE_DIR` and `tool_path`, where a program is installed |
| `trace.py` | a JSON-lines trace writer that replaces credentials' values; the stock trajectory and interaction facts read from a trace, and the failure dispositions (`failure_dispositions`) the error facts read |
| `docx.py` | a small markdown-to-`.docx` renderer |
| `process.py` | one confined child process: its own session, a deadline, the macOS sandbox profile (a refused read fails with `EACCES`, as an unreadable folder does), the guard scripts that shadow `launchctl` and its like, the kill of the whole tree |
| `deliverables.py` | the `.docx` rendering of a markdown deliverable, the replacement of credentials in what a run wrote, the list of files under `output/`, the throwaway root a run happens in |
| `docker.py` | the Docker command line both a container benchmark and a target need: labels, limits, no host mounts, no credentials |
