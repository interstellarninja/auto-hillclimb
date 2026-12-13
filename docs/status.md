# Status

What is built, and how far each part is proved. This page is the one place for it; the
[README](../README.md#status) and the [changelog](../CHANGELOG.md) summarise it.

Each item is in one of five statuses, strongest first ([vocabulary](concepts/vocabulary.md)):

- **run live**: inside a recorded climb on real inference;
- **run on live records**: a rule that reads run directories, run over ones live climbs wrote;
- **proved offline**: code and tests on fakes, stand-ins or stubs;
- **declared only**: in the declaration or the vocabulary, read by nothing yet;
- **planned**.

An item takes its weakest load-bearing part. "(private harness)" marks live evidence recorded
on a harness that is not in this repository, so no outside reader can check it; every other
live row ran on public code (hermes, pi, openclaw, LAB, Terminal-Bench, the finish-the-work
case sets).

| Area | Item | Status | Evidence |
|---|---|---|---|
| Steering | workflow (`run`) | run live | [first build](notes/first-build-findings.md), [Terminal-Bench](notes/terminal-bench-calibration.md) |
| Steering | `run --review`, `--refuse`, `--last-epoch` | proved offline | [the command line](reference/cli.md) |
| Steering | interactive: review batches, the owner's arm, `try`, redirect, approve, messages, a `scripted` owner | proved offline | [interactive](guides/interactive.md) |
| Steering | auto: a driver climbs toward a goal from templates, person-only holds, a `scripted` driver | proved offline | [auto](guides/auto.md) |
| Steering | widen: a narrowed climb's winner (else its promoted leader) checked by a child climb on every case or a wider set (`widen`, and auto steering's widen step), each report naming the other | proved offline | [the command line](reference/cli.md#auto-hillclimb-widen), [auto](guides/auto.md#what-the-driver-may-do) |
| Steering | the model driver (`--driver agent:<driver.yaml>`): a model from a declared persona and policy, metered against the goal's budget, never asked again on resume | proved offline (a fake model client) | [adapters](reference/adapters.md#agent-driver) |
| Steering | the model owner (`--owner agent:<owner.yaml>`): a model answers from a declared persona and rules, every answer audited, each turn metered against the climb's cap and never repeated on resume; never shown a person-only ask | proved offline (a fake model client) | [adapters](reference/adapters.md#agent-owner) |
| Steering | the model owner and driver run live | planned | [steering](concepts/steering.md) |
| Run modes | `Climb.mode` (`workflow`, `interactive`, `auto`), refused at declare when the target does not run it | proved offline | [run modes](concepts/steering.md#run-modes) |
| Run modes | `workflow`: one task per cell, on hermes, pi and openclaw | run live | [first build](notes/first-build-findings.md), [pre-flight 1](notes/preflight-1.md) |
| Run modes | `interactive` with the golden user (a case's script): the fake target; hermes on the host | proved offline (hermes against a stand-in driver; the real hermes probed with a fake key) | [run modes](concepts/steering.md#run-modes) |
| Run modes | `interactive` with the AI user (`user: agent`), metered per cell, never repeated on resume | proved offline (a fake model client) | [run modes](concepts/steering.md#run-modes), [spend](concepts/spend.md#the-simulated-users-calls) |
| Run modes | `interactive` on `pi`: one run per turn, each follow-up resuming the session; follow-ups are its only channel | proved offline (against a stand-in pi; the real pi probed with a fake key), and its resume path with two refused runs | [adapters](reference/adapters.md#pi-target) |
| Run modes | `interactive`: the simulated user's record beside the cell's folder, out of the agent's reach | proved offline (hermes and pi probed with a fake key) | [run directory](reference/run-directory.md) |
| Run modes | `interactive` on `openclaw`: follow-ups only, each one more `agent exec` turn given the conversation so far (`agent exec` cannot resume a session) | proved offline (against a stand-in launcher; the real openclaw probed with a fake key) | [adapters](reference/adapters.md#openclaw-target) |
| Run modes | `interactive` on hermes in a container; questions and approvals on pi and openclaw | planned | [run modes](concepts/steering.md#run-modes) |
| Run modes | `auto`: nested calls metered at the choke point, the loop caps, the loop facts; the `fake` target's recursive loop | proved offline | [mode auto](concepts/steering.md#mode-auto-the-tool-loop-and-the-recursive-language-model), [spend](concepts/spend.md#nested-calls-in-a-cell) |
| Run modes | `auto` on `hermes`: its own tool loop as one agent at depth 1 | proved offline (against a stand-in driver) | [adapters](reference/adapters.md#hermes-target) |
| Run modes | `auto` on `pi`: its own tool loop as one agent at depth 1 | proved offline (against a stand-in pi; the real pi probed with a fake key) | [adapters](reference/adapters.md#pi-target) |
| Run modes | `auto` on `openclaw`: its own tool loop in one `agent exec` turn, as one agent at depth 1 | proved offline (against a stand-in launcher; the real openclaw probed with a fake key) | [adapters](reference/adapters.md#openclaw-target) |
| Run modes | `auto` on `hermes` with delegation (`delegate_task`) confined and metered | planned | [adapters](reference/adapters.md#components-of-the-bundled-targets) |
| Topologies | the race (arms plus a control, the keep rule) | run live (private harness) | [first build](notes/first-build-findings.md), [self-improvement session 1](notes/self-improve-1.md) |
| Topologies | two-stage race, combined arms, comparison-only slots | proved offline | [topologies](concepts/topologies.md) |
| Topologies | line, archive, frontier | proved offline | [topologies](concepts/topologies.md) |
| Topologies | the arms race (`arms-race`) | proved offline | [arms race](guides/arms-race.md) |
| Topologies | ratchet by hand: each step a person's command (`capture`, `import-traces`, a child climb by `redirect` or an auto-steering `source_climb` step) | proved offline (by parts) | [topologies](concepts/topologies.md#ratchet-a-sequence-of-climbs) |
| Topologies | the ratchet as one command; watch | planned | [topologies](concepts/topologies.md#ratchet-a-sequence-of-climbs) |
| Routes | capabilities | run live | [first build](notes/first-build-findings.md) |
| Routes | blue; red on the fake target; scores per route, never averaged | proved offline | [routes](concepts/routes.md) |
| Routes | red against hermes, openclaw or pi: built (the red route takes a target that says how each run is confined, and each of the three does); never run, live or on fakes; attacks scripted, replayed, or written by `claude_code` (proved against a stand-in only) | proved offline (by parts) | [routes](concepts/routes.md#what-is-built) |
| Action space | wording and settings (hermes `SOUL.md`, `config.yaml`) | run live | [first build](notes/first-build-findings.md) |
| Action space | hermes source arms, gated by hermes's own tests | run live | [Terminal-Bench](notes/terminal-bench-calibration.md) |
| Action space | tool descriptions, schemas; topology moves on a workflow graph (`fake_graph`) | proved offline | [action space](concepts/action-space.md) |
| Action space | components and axes; one axis per arm (`max_axes_per_arm`), composed arms exempt | proved offline | [action space](concepts/action-space.md#components-and-axes) |
| Action space | `skill` and `memory_seed` on hermes, pi and openclaw, loaded only from the variant | proved offline (hermes's loader and pi probed, no key) | [adapters](reference/adapters.md#components-of-the-bundled-targets) |
| Action space | `tool_text` on hermes: tool descriptions and argument help laid over hermes's registry, text only | proved offline (the real hermes probed with a fake key: the arm's text reached the request; each file tool's result unchanged) | [adapters](reference/adapters.md#components-of-the-bundled-targets) |
| Action space | the `subagent` and `hook` axes | declared only | [adapters](reference/adapters.md#components-of-the-bundled-targets) |
| Action space | episodes that carry state across cells (`carried`) | planned | [action space](concepts/action-space.md#components-and-axes) |
| Selection | case-level noise | run live (private harness); run on live records | [self-improvement session 1](notes/self-improve-1.md), [session 3](notes/self-improve-3.md) |
| Selection | minimum effect, pass^k | run live (private harness) | [self-improvement session 1](notes/self-improve-1.md) |
| Selection | verifier-strength margins | run on live records | [self-improvement session 2](notes/self-improve-2.md) |
| Selection | held-out confirmation, thresholds and goals | run on live records (private harness) | [self-improvement session 1](notes/self-improve-1.md), [session 3](notes/self-improve-3.md) |
| Selection | group no-regression, per-route floors | proved offline | [selection](concepts/selection.md) |
| Selection | a winner no held-out case could confirm ends `reported` with the reason "unconfirmed: no held-out cases", and `release` refuses it | proved offline | [selection](concepts/selection.md#the-held-out-confirmation) |
| Evaluation | frozen hashes | run live | [first build](notes/first-build-findings.md) |
| Evaluation | a grouped held-out split with a leak check, once | run live (private harness) | [self-improvement session 3](notes/self-improve-3.md) |
| Evaluation | grader-content tripwire (`leak_markers`) on `lab` and `terminal_bench` | proved offline | [frozen evaluation](concepts/frozen-evaluation.md#the-grader-content-tripwire) |
| Evaluation | quarantine; trajectory and interaction facts read from traces | proved offline | [self-improvement session 4](notes/self-improve-4.md), [interaction patterns](notes/interaction-patterns.md) |
| Evaluation | the loop facts `repeated_tool_results` and `announced_then_stopped`, read from a trace | proved offline (synthetic traces); `announced_then_stopped` run live as a hard gate | [vocabulary](concepts/vocabulary.md), [pre-flight 1](notes/preflight-1.md) |
| Evaluation | failure dispositions (`recovered`, `acknowledged`, `dropped`), read by code, and the error facts that read them (`errors_dropped`, `claimed_done_after_error`, `tool_errors_unrecovered`) | proved offline (synthetic traces); `claimed_done_after_error` run live as a hard gate | [vocabulary](concepts/vocabulary.md#cases-cells-and-scores), [pre-flight 1](notes/preflight-1.md) |
| Evaluation | interaction patterns that need a judge | planned | [interaction patterns](notes/interaction-patterns.md) |
| Around a climb | replay, priors, failure routing with queues (`triage`) | run on live records | [self-improvement session 2](notes/self-improve-2.md), [replay](guides/replay.md) |
| Around a climb | slices and levers | run on live records (private harness) | [self-improvement session 3](notes/self-improve-3.md) |
| Around a climb | traces as cases (`import-traces`, `episodes`), once | run live (private harness) | [self-improvement session 3](notes/self-improve-3.md) |
| Around a climb | priors in the working copy, `reflect` and `lessons.jsonl`, the compose slot (fake proposer; `claude_code` composes and reflects against a stand-in) | proved offline | [self-improvement session 4](notes/self-improve-4.md) |
| Around a climb | slots per slice or per side (`procedure_domain`) | proved offline | [failure routing](guides/failure-routing.md) |
| Around a climb | carry-over to other models (the fake target; hermes, pi and openclaw against stand-ins) | proved offline | [carry-over](guides/carry-over.md) |
| Around a climb | the finish-the-work case set (18 file tasks, a third with a missing input, staged by the episode's `files` and scored by `file` rules) and its climb on hermes, pi and openclaw | run live on pi, openclaw and hermes's own source ([pre-flight 1](notes/preflight-1.md)) | [the example](../examples/finish_the_work/README.md) |
| Around a climb | the finish-the-work v2 case set (24 file tasks, half a gap that is easy to overlook, each answer read on its own with `section`, two trials) and its `-v2` declarations on hermes, pi, openclaw and hermes's own source | run live on hermes's own source and openclaw's template, no winner on either ([pre-flight 1](notes/preflight-1.md)); its `hermes-v2`, `pi-v2` and `openclaw-v2` declarations proved offline (each accepted at zero cells, no key) | [the example](../examples/finish_the_work/README.md#the-case-set-v2) |
| Around a climb | the finish-the-work climb on hermes's own source (`hermes-upstream.yaml`: one upstream file, hermes pinned by `target fetch --ref`), whose winner is an upstream pull request | run live: a winner confirmed on held-out became the draft pull request NousResearch/hermes-agent#168647 ([pre-flight 1](notes/preflight-1.md)) | [from a climb to a hermes pull request](../examples/finish_the_work/upstream-pr.md) |
| Around a climb | the finish-the-work climb on openclaw's own workspace template (`openclaw-upstream.yaml`: `AGENTS.md` and `SOUL.md` as openclaw 2026.12.1 seeds them), whose winner is an upstream pull request | run live (v2, no winner: the template already scores 93%; [pre-flight 1](notes/preflight-1.md)) | [from a climb to an openclaw pull request](../examples/finish_the_work/openclaw-upstream-pr.md) |
| Around a climb | the keep-existing-files case set (18 file tasks that add to a file staged under `output/` by the episode's `existing_files`: dated notes, shared ledgers and tables, files longer than one read returns, a log beside a new deliverable) and its climb on openclaw's own workspace template | run live (the base and its repeat only: 60 of 60 criteria twice, no headroom, so no arm ran) | [the example](../examples/keep_existing_files/README.md) |
| Around a climb | issues as cases (`import-issues`): a public repository's issues as trace lines, by `gh` or the REST API, read only | proved offline (one real read of a public repository) | [building a case set](guides/case-set-from-records.md#issues-as-cases) |
| Around a climb | late and arm outcomes, `release-check`, capture, halt, spend window, one climb per target | proved offline | [late outcomes](guides/late-outcomes-and-traces.md), [self-improvement session 4](notes/self-improve-4.md) |
| Around a climb | `release` of a source surface: the base read from the base variant the climb built (hermes's `hermes-src/`), not the declaration's root | run live (the release of pre-flight 1's hermes winner) | [pre-flight 1](notes/preflight-1.md), [the command line](reference/cli.md#auto-hillclimb-release) |
| Operator | `target fetch`, `doctor`, `status` of a climb or a runs folder, `status --wait`, resume from a run directory | proved offline | [climb hermes](guides/quickstart-hermes.md) |
| Operator | the operator skills (`.claude/skills/`: `climb`, `author-climb`, `operator-propose`, `fix-the-loop`, `upstream-pr`) and the root `CLAUDE.md`; each command parsed against the command line | proved offline; `upstream-pr`'s path followed by hand in pre-flight 1 | [AGENTS.md](../AGENTS.md#run-a-climb), [pre-flight 1](notes/preflight-1.md) |
| Operator | each model-calling agent's prompts as Markdown templates in a `prompts/` folder with a `README.md` (the AI user, the model owner and driver, the LAB judge, `claude_code`), what each sends unchanged byte for byte | proved offline (golden prompts) | [adapters](reference/adapters.md#where-each-agents-prompts-live) |
| Operator | harness versions (`v0` the base, `v1`, `v2`, … each promoted arm) in `report`, `status` and `report --json` | proved offline | [the command line](reference/cli.md#auto-hillclimb-report) |
| Operator | `--json` on `status`, `report`, `replay`, `asks`, `doctor`; exit 6 when a climb waits on a person | proved offline | [JSON output](reference/json-output.md), [exit codes](reference/cli.md#exit-codes) |
| Operator | `--request-id` on `tell`, `arm`, `outcome`, `decide`; `decide` all or nothing; `halt` holds a paused climb | proved offline | [the command line](reference/cli.md) |
| Targets | `hermes` on the host and in a benchmark's container | run live | [first build](notes/first-build-findings.md), [Terminal-Bench](notes/terminal-bench-calibration.md) |
| Targets | `hermes` threads (one turn in mode workflow; a conversation in mode interactive) | proved offline | [interaction patterns](notes/interaction-patterns.md) |
| Targets | `pi` in mode `workflow` | run live (calibration cells and two climbs) | [pre-flight 1](notes/preflight-1.md), [pi](notes/pi-adapter.md) |
| Targets | `openclaw` in mode `workflow` | run live (calibration cells and two climbs, `anthropic`) | [pre-flight 1](notes/preflight-1.md), [openclaw](notes/openclaw-adapter.md) |
| Targets | the macOS sandbox refuses a read outside the run's reach with `EACCES` ("Permission denied"), as an unreadable folder does, not `EPERM` | run live (pre-flight 1's last hermes climb) | [pre-flight 1](notes/preflight-1.md), [running live](guides/running-live.md) |
| Targets | a process target's trace beside the case folder, out of the agent's reach | run live (the climbs of pre-flight 1) | [run directory](reference/run-directory.md), [pre-flight 1](notes/preflight-1.md) |
| Targets | `provider: openai` on hermes, pi and openclaw, beside the default `anthropic` | proved offline (hermes and pi probed with a fake key) | [adapters](reference/adapters.md) |
| Providers | `provider: localai` (any OpenAI-compatible server, $0) for the owner, driver and AI user agents; `budget.max_wall_s` | proved offline (a stand-in server) | [providers](guides/providers-and-models.md#run-on-a-local-server-localai) |
| Targets | `nib` in mode `workflow`, on the fake benchmark against a mock OpenAI-compatible server, under the macOS sandbox or in a container | proved offline | [adapters](reference/adapters.md#nib-target) |
| Targets | `fake`, `fake_graph` | proved offline | [adapters](reference/adapters.md) |
| Targets | `rlm` (a recursive language model, mode `auto` only; the REPL confined) | proved offline (scripted model, fake-key probe against an SDK stand-in) | [the RLM note](notes/rlm.md) |
| Targets | `rlm` run live; a sub-call that is itself an RLM | planned | [the RLM note](notes/rlm.md) |
| Targets | openclaw and pi in a benchmark's container | planned | [adapters](reference/adapters.md) |
| Benchmarks | `lab` | run live (on hermes; on pi and openclaw, calibration only) | [first build](notes/first-build-findings.md), [pre-flight 1](notes/preflight-1.md) |
| Benchmarks | `lab` `readable_copies`: a text copy staged beside each `.docx` and `.xlsx` document | proved offline (on the fetched v1.4.0 task) | [adapters](reference/adapters.md#lab-benchmark) |
| Benchmarks | `terminal_bench` | run live (calibration only) | [Terminal-Bench](notes/terminal-bench-calibration.md) |
| Benchmarks | `episodes`, once | run live (private harness) | [self-improvement session 3](notes/self-improve-3.md) |
| Benchmarks | `episodes` file tasks: input files staged from `files`, `file` rules (`contains`, `excludes`, `section`), `spike_cases` | run live (the finish-the-work climbs) | [pre-flight 1](notes/preflight-1.md), [the episodes benchmark](guides/benchmark-adapter.md#the-episodes-benchmark) |
| Benchmarks | `fake`, `thread_suite`, `attacks` | proved offline | [adapters](reference/adapters.md) |
| Benchmarks | `env_spec` (single-turn tasks of a common environment spec) | proved offline (against a stub) | [adapters](reference/adapters.md#env_spec-benchmark) |
| Benchmarks | multi-turn and tool environments of that spec | planned | [adapters](reference/adapters.md) |
| Proposers | `claude_code` | run live | [first build](notes/first-build-findings.md), [proposer isolation](notes/m4-proposer-isolation.md) |
| Proposers | `claude_code` writes attacks inside the declared scope on a red climb (`prompts/red.md`) | proved offline (a stand-in `claude`) | [routes](concepts/routes.md#red), [proposer](guides/proposer.md#claude_code) |
| Proposers | `replay` | run live | [Terminal-Bench](notes/terminal-bench-calibration.md) |
| Proposers | `fake` | proved offline | [adapters](reference/adapters.md) |
| Proposers | `operator`: the operator proposes, marked `origin: operator`, held to held-out | proved offline | [proposer](guides/proposer.md#when-the-operator-proposes) |
| Classifiers, owners, drivers | the `fake` classifier; the `scripted` owner and driver | proved offline | [steering](concepts/steering.md) |
| Classifiers, owners, drivers | a failure classifier that calls a model | planned | [failure routing](concepts/failure-routing.md) |
| Declaration | `Climb.scenario` | declared only | [config](reference/config.md) |
