# The bundled adapters

What ships with the package, what each one needs on the machine, and the options it reads.
Every adapter is registered by name in `pyproject.toml` ([entry points](../reference/entry-points.md))
and refuses an option it does not know, except where this page says otherwise.

| Name | Kind | Needs | Network | Spend |
|---|---|---|---|---|
| `fake` | target | nothing | no | play money |
| `hermes` | target | a hermes environment (and, for source arms, a test environment); macOS for the sandbox, or Docker with `runs_in: container` | the model provider | the agent's tokens |
| `fake` | benchmark | a YAML case file | no | play money |
| `episodes` | benchmark | a case set from `import-traces` | no | none (scored by code) |
| `lab` | benchmark | the LAB tasks fetched, the `anthropic` extra, `ANTHROPIC_API_KEY` | the judge's provider, and GitHub to fetch | the judge's tokens |
| `terminal_bench` | benchmark | Docker, the Terminal-Bench tasks fetched | Docker builds; GitHub to fetch | none (scored by the task's tests) |
| `fake` | proposer | nothing | no | none |
| `claude_code` | proposer | the `claude` command line, logged in | the model provider | Claude Code's own account |
| `replay` | proposer | a folder of arms | no | none |
| `fake` | failure classifier | nothing | no | none |

## `fake` target

Its harness is the text of the surface files; it answers each case by reciting them, then
`Case: <prompt>`, and reports 8,000 input and 1,000 output tokens under `fake-model`. What an
arm writes there really changes the score.

```yaml
target: fake
target_options:
  faults:                       # optional: make it misbehave on purpose
    - {kind: crash, case: c2, arm: r1-a2}           # raise
    - {kind: hang, case: c3, trial: 1}              # never return
    - {kind: omit, case: c1, keyword: cite}         # leave out harness lines holding a keyword
    - {kind: tool_error, case: c2, arm: r1-a1}      # its file reads fail; it answers anyway
  trace: true                   # optional: write trace.jsonl and report trajectory facts
```

A fault may be narrowed to one `arm` and one `trial`. With `trace: true` each run writes a
trace (a `read_file` call and its result per surface file, one model call, the final reply)
and reports the stock [trajectory facts](../concepts/vocabulary.md#cases-cells-and-scores) read back from
it; `tool_error` then shows as `claimed_done_after_error`. A build that leaves the harness with no
non-empty line raises `TargetError`.

## `hermes` target

The hermes agent ([NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent),
MIT). One case is one turn of a hermes agent in a throwaway home, with hermes's file tools over
the case folder.

| Option | Default | Meaning |
|---|---|---|
| `model` | required | the model the agent runs on |
| `max_agent_cost_usd` | none | a ceiling on the agent's own spend per cell, beside the cell ceiling |
| `sandbox` | `auto` | `auto` (the macOS sandbox where it exists), `seatbelt` (required: refuse to run without it), `none` |
| `runs_in` | `host` | `host`, or `container` to run inside a container a benchmark staged |
| `source_tests` | none | hermes test files every source arm must keep passing; required when the surface holds hermes source |
| `source_tests_timeout_s` | 900 | the time those tests get |
| `reference_files` | none | hermes files copied under `hermes-ref/` for the proposer to read |

**The surface.** `SOUL.md` (the persona, the head of the system prompt) and `config.yaml`
(`platform_toolsets.cli`: `file`, optionally `todo`; `agent.max_turns`;
`agent.reasoning_effort`; `agent.budget_*` keys). A surface may also name hermes source files
under `hermes-src/`. The rest of `config.yaml` is pinned: the model and provider, no borrowed
logins, no session-title call, no telemetry, no update check. A variant that changes a pinned
section, adds a section or enables another toolset is refused at build (`ArmRefused`): its row
is `refused` at `check`, with the reason, and it never runs. A base home that says too much
fails the climb.

**Source arms.** An arm that changes a file under `hermes-src/` is built as a copy-on-write
clone of the export with the changed files laid over it. `source_tests` (and any test file the
arm adds) run against the clone with no key and the loopback only; a failure refuses the arm
before any spend, and a pass is the ledger row's `checks`.

**Facts it reports** (read from the agent's own counters and transcript): `iterations`,
`max_turns`, `budget_reached`, `notice_shown`, `final_call`, `final_call_tools`, `first_write`,
`tool_calls`, `time_notice_shown`, `deliverable_written`, and in a container `agent_timed_out`
and `model_calls`; and the stock trajectory facts read from its own trace (`steps`,
`repeated_tool_calls`, `tool_errors_unrecovered`, `claimed_done_after_error`).

**Where it finds hermes.** Under `~/.cache/auto-hillclimb/` unless
`AUTO_HILLCLIMB_HERMES_PYTHON`, `AUTO_HILLCLIMB_HERMES_EXPORT` and
`AUTO_HILLCLIMB_HERMES_TEST_PYTHON` name other places. Where a program is installed is a fact
about the machine, never written in a declaration. Setup:
`src/auto_hillclimb/adapters/targets/hermes/CLAUDE.md`; safety:
[running live safely](running-live.md#6-the-hermes-targets-processes).

## `fake` benchmark

Cases in one YAML file; a criterion or a gate passes when its keyword appears in the answer.
The file is read on every call, so an edit after the declaration shows in its hash. Its judge
reports 1,000 input tokens per cell under `fake-model`.

```yaml
benchmark: fake
benchmark_options: {path: fake_bench/cases.yaml}
```

```yaml
cases:
  - id: c1
    split: cheap              # cheap | full | held_out
    prompt: "Summarise the covenant terms."
    criteria: [{id: cites, keyword: "cite sources"}]
    gates: [{id: answers, keyword: "answer the question"}]
```

## `episodes` benchmark

A frozen case set from `import-traces`, scored by rules with no model call. Options: `path`,
`success`, `gates`, `held_out_share`, `seed`. See
[writing a benchmark adapter](benchmark-adapter.md#the-episodes-benchmark) and
[building a case set](case-set-from-records.md).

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

This factory does not refuse unknown options. A missing deliverable is a scored failure; an
unparseable judge reply, a failed call, an unreadable file and a criterion the ceiling cannot
afford are `ungraded`. The content hash covers the pinned commit, each `task.json` and each
document; the scorer hash covers the judge (model, prompt, schema, effort, caps), the reader,
the scoring rules and every rubric line.

Figures are not comparable with published LAB figures: one judge instead of an averaged pair,
a different `.docx` reader, and no reader for `.xlsx`, `.pptx` or `.pdf` deliverables. Use
`reward_id: criterion_pass_rate` and, with failure routing, a `fail_below` under 1.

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
| `cheap_stage` | `false` | `true`: the search tasks are the cheap stage too |

A case is a container: the task's image is built here from its own Dockerfile for this
machine's architecture, started with the task's processor and memory limits, handed to the
target as `CaseInput.environment`, marked by the task's tests run inside it, and removed. A
run whose tests wrote no readable reward is an error, not a fail. Tasks with several
containers, a graphics processor or no network are refused. Figures are not comparable with
published Terminal-Bench figures: images are rebuilt here, and only a declared subset is run.

The hermes target runs inside these containers with `target_options.runs_in: container` and a
runtime volume; `examples/terminal_bench_hermes/` holds the declarations that were run.

## `claude_code` proposer

Claude Code's command line, headless, file tools only, confined to the working copy, with the
climb's credentials removed. Options: `model`, `max_budget_usd`, `timeout_s`, `prompt_path`.
See [writing or swapping a proposer](proposer.md#claude_code).

## `replay` proposer

The owner's own arms from a folder (`arms_path`), laid into the slots in round 1. See
[writing or swapping a proposer](proposer.md#replay).

## `fake` proposer and classifier

The proposer follows a script per round (`rounds`); the classifier routes the cases its
`routes` option names and has no opinion on the rest, and with `cost_usd` reports that
play-money cost for every call, as a model-backed classifier would. Both call no model.

## Shared pieces for adapter authors

`auto_hillclimb.adapters.common` holds what more than one adapter needs, and any adapter may
import it:

| Module | Holds |
|---|---|
| `options.py` | `resolve_path`, `number_option`, `refuse_unknown`: option readers that refuse a malformed value |
| `trace.py` | a JSON-lines trace writer that replaces credentials' values |
| `docx.py` | a small markdown-to-`.docx` renderer |
| `docker.py` | the Docker command line both a container benchmark and a target need: labels, limits, no host mounts, no credentials |
