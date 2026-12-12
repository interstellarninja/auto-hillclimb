# The action space of a proposer and an arm

A proposer can do one kind of thing: leave changed files in up to `n` slots of its working
copy, each with a manifest. Everything else it might do is outside the action space: the
engine either ignores it (text it prints, a file outside a slot) or refuses the arm (a change
off the surface). This page lists what an arm may change (the target's components, each on an
axis), the levers that name the kind of change, and the refusal rules in the order they are
applied.

Terms are in the [vocabulary](vocabulary.md).

## What a proposer may do

```
for each slot a1 … an (n = arms_per_epoch):
    leave it untouched                    ──▶ no arm
    edit, add or delete files in its tree ──┐
    write arms/<slot>/manifest.json        ─┴─▶ one arm e<epoch>-<slot>, then checked
```

- **edit** a surface file: the arm's `FileChange` holds the new content;
- **add** a file whose path matches an `include` glob (a glob such as `tests/test_*.py`
  permits new files);
- **delete** a surface file: a `FileChange` with `content: null`;
- **write the manifest**: `{"changes": "...", "provenance": "..."}`.

A slot counts as touched when anything in it differs from the snapshot, or it holds a
symlink, a non-text file or a manifest. An untouched slot is no arm and no row.

The arm is computed by the engine: `DirSandbox.collect` compares the slot's tree with the
snapshot it took before the call, file by file, and writes the unified diff to
`arms/<id>/patch.diff`. The arm's fingerprint is a hash of its parent's fingerprint and its
changes, so two identical changes from the same parent have the same fingerprint.

## Surfaces

A surface (`Surface`) is declared per climb and must equal the surface the target exposes
(`TargetAdapter.surface()`), or the climb is refused at declare.

| Field | Meaning |
|---|---|
| `kind` | a label the target defines (`prompt`, `hermes_home`) |
| `root` | the folder that holds the harness; relative to the declaration file |
| `include` | globs, relative to `root`, of the files an arm may change or add |
| `max_files_changed` | the most files one arm may change (default 1) |
| `reference` | globs of files the proposer may read under `reference/` and never change |
| `components` | the target's components the climb opens, by name or by axis ([below](#components-and-axes)) |

## Components and axes

```
harness H = { c1, c2, ... }     each component c = (axis, files, check, cost class, state class)
arm       = a change to the components of ONE axis   (the axis known: a win names its cause)
climb     = the same search: keep rule, noise reading, spend gate, held-out set
```

A target names the pieces of its harness: **components**, each a set of surface files (or a
key set of one config file) on one **axis**. A climb's `surface.components` opens some of
them, by name or by axis; a name the target does not declare, or a component whose state is
`carried`, refuses the climb at declare. With components opened, an arm may change only them
([rule 10](#refusal-rules)); a surface that names none may change any surface file. A target
that declares none is one component, `surface`, on the `code` axis.

**One axis per arm is the default for every climb** ([rule 11](#refusal-rules)). The axes an
arm spans are those of the components the surface opens; when it opens none, those of the
target's own components, each changed file or split-config key falling in one of them (a file
none of them holds is on the `code` axis; a key none holds is left to the target's check). The
climb option `max_axes_per_arm` (a positive integer, default 1) raises the limit: the hermes
source examples declare 2, since a source arm changes `config.yaml` (`config`) and hermes
source (`code`) together. A climb declared before the option (its `climb.json` has no such
key) keeps the rule it began under, one axis per arm only when its surface opens components,
and resumes, replays and fingerprints as before.

**A composed arm** (`e<n>-c<k>`, [compose](topologies.md#the-compose-slot)) is exempt from the
axis limit: it joins arms that may each be on another axis. It passes every other check
(symlinks, text, manifest, the surface, the opened components, the grader tripwire), and may
change as many files as its parts changed together, or `max_files_changed` if that is more.
The `composed_axes` event names the axes it spans.

| Axis | What it is | On a bundled target | Lever |
|---|---|---|---|
| `instruction` | the system prompt, a persona, `AGENTS.md`, guardrails | `prompt.txt` (fake), `SOUL.md` (hermes, openclaw), `APPEND_SYSTEM.md` and `SYSTEM.md` (pi), `AGENTS.md` and `TOOLS.md` (openclaw) | `wording` |
| `tool_text` | a tool's description and argument schema | `tool_text.yaml` (hermes: descriptions and argument help only, never a type or a shape); pi and openclaw keep their tool text in code | `tool_description`, `schema` |
| `tool_set` | which tools are on | `config.yaml` `platform_toolsets.cli` (hermes), `settings.json` `defaultTools` (pi), `openclaw.json` `tools.allow` | `config` |
| `skill` | named procedures: a trigger line each, a body loaded on demand | `skills/<name>/SKILL.md` (hermes, pi, openclaw) | `wording` |
| `memory_seed` | notes read at the start of a run, laid fresh every cell | `memory/*.md` (hermes, pi, openclaw) | `wording` |
| `control` | the loop, or the graph of steps | `graph.json` (fake_graph; [topology moves](#topology-moves)) | `structure` |
| `config` | settings: turns, thinking, budgets | `config.yaml` `agent` (hermes), `defaultThinkingLevel` (pi), `thinkingDefault` (openclaw) | `config` |
| `code` | the harness's own source, the last resort | `hermes-src/**` (hermes source arms) | `structure` |
| `subagent` | a delegated agent's own definition, a file each: its instructions, its tools | none yet (declared only; [why](../reference/adapters.md#components-of-the-bundled-targets)) | `wording` |
| `hook` | in-loop hooks and plugins run at the harness's lifecycle events | none yet (declared only; [why](../reference/adapters.md#components-of-the-bundled-targets)) | `structure` |

Each component also says:

- **owner keys** (`Component.keys`): for a config file split by key, who sets each key: `arm`
  (on the surface), `declaration` (the model and the provider, written at launch) or `pinned`
  (held for safety). Only `arm` keys are the component.
- **cost class**: `adds_calls` when a change to it can add model calls (a quorum, a loop);
  the report then shows a winner's lead per added call.
- **state class**: `none`, `per_cell` (laid fresh from the arm's files every cell: the memory
  seed) or `carried` (only inside an episode, which is planned; refused).

The bundled targets' tables are in
[bundled adapters](../reference/adapters.md#components-of-the-bundled-targets); declaring
them for a target of your own is in
[writing a target adapter](../guides/target-adapter.md#declaring-components). "Axis" means only
this: the mode a target is exercised in and who steers are **dimensions of a climb**, and
interaction patterns are on the scoring side (what a benchmark measures), not axes.

## Levers

A lever (`Lever`) names the kind of change that closes a failure: `wording`,
`tool_description`, `schema`, `structure` or `config`. A lever is a failure-routing hint, not
an axis; the table [above](#components-and-axes) maps each axis to the lever that moves it.
Levers do not change what an arm may do or how it is selected. They are hints in the proposer's feedback: with
`failure_routing.levers` declared, each failed case routed to the harness names the levers of
what it failed, and `feedback/slices.md` groups them ([failure routing](failure-routing.md)).

`failure_routing.levers` maps a key to a lever:

| Key | Matches |
|---|---|
| `<criterion id>` | a failed criterion with that id |
| `gate:<name>` | a failed hard gate |
| `fact:<name>=<value>` | a failed cell whose fact `<name>` has that value, written as JSON for a number or a yes-or-no value (`fact:unsafe=true`, `fact:iterations=3`) and as itself for text (`fact:rule=late_fee`) |

When any `fact:` key matches a failed cell of a case, the case's levers are the fact levers
alone: the failure mode a run's fact names is more specific than the criterion it failed.
Otherwise they are the levers of its failed criteria and gates.

### Topology moves

When the surface holds a workflow graph (its nodes and how they connect), a `structure` arm
may change its topology. Each move is one change with one cause, written in the manifest:

| Move | What changes | What it can buy | What it costs |
|---|---|---|---|
| chain | add a fixed step after another | a part the first step leaves undone; a gate between steps | one more call per case |
| route | one call classifies the input and sends it to one branch | the specialist for each kind of input | a classifier call |
| static fan-out and join | known subtasks run side by side, joined in order (sectioning) | subtasks done together that one step would leave | one call per branch |
| quorum | the same step runs N times and the most common answer is kept (voting) | an answer that is wrong some of the time is outvoted | N calls |
| orchestrator-workers | a planner decides the subtasks per input, one worker each (a dynamic fan-out) | inputs whose subtasks are not known when the graph is wired | a planning call plus one call per subtask |
| evaluator-optimizer loop | after a step, an evaluator checks the result and sends a flawed one back, up to a cap | a first attempt that the evaluator can tell is wrong | one evaluator call per pass, and the repeated step |

The moves form a ladder of complexity: one step, a chain, a static graph (route, fan-out,
quorum, loop), a dynamic one (orchestrator-workers). **A step up is kept only if it clears
the keep rule** ([selection](selection.md#the-keep-rule)): its lead over the incumbent graph
must exceed the noise reading and reach the minimum effect, each raised by the verifier's
margin. A move that adds calls and gains nothing leads by zero and is never kept, and
between two kept arms with the same lead the cheaper one wins
([ties](selection.md#the-keep-rule)). The loop does not prefer a simpler graph in any other
way: simplicity is earned through the same bars as any change.

When the climb opens the graph as a component (`surface.components: [graph]`; its cost class
is `adds_calls`), the report adds a table, `calls per cell`: each epoch's winner's lead over
the base, the model calls per cell it ran (the `model_calls` fact) beside the base's, and its
lead per added call. On the worked example below, e1-a1 (route) leads by +0.5000 with one call
added (+0.5000 per call) and e2-a2 (evaluator loop) by +0.8333 with three (+0.2778 per call).
A run directory that opens no such component reports exactly as before.

One move per arm keeps the cause readable. An arm that both routes and adds a loop changes
two things, and a win does not say which one earned it.

**Worked example.** `examples/graph_topology/` climbs a graph on the `fake_graph` target
([bundled adapters](../reference/adapters.md#fake_graph-target)): the harness is
`graph.json`, a small data-only graph that the target's interpreter runs, and each case
says which kind of request it is and whether a first attempt at it is flawed. The arms are
scripted, one move each; the `episodes` benchmark scores the answer.

| Epoch | Incumbent | Arm (move) | Lead | Kept |
|---|---|---|---|---|
| 1 | one general worker (0.1667) | e1-a1 route to specialists | +0.5000 | yes, the epoch's winner |
| | | e1-a2 static fan-out | +0.0000 | no: more structure, no gain |
| | | e1-a3 quorum of three general workers | +0.1667 | clears the bars; e1-a1 leads by more |
| 2 | the routed graph (0.6667) | e2-a1 quorum of refund specialists | +0.1667 | clears the bars; e2-a2 leads by more |
| | | e2-a2 evaluator loop around the router | +0.3333 | yes, the epoch's winner |
| | | e2-a3 orchestrator-workers | +0.0000 | no: a planner and more calls, no gain |

The held-out set confirms e2-a2 (1.0 against the base's 0.0); the climb ends `reported`.
`tests/integration/test_interaction_and_topology_examples.py` holds these numbers, and a
second test runs epoch 2 with the orchestrator move alone: nothing is kept, and the routed
graph stays the winner.

## Refusal rules

An arm is refused when the first of these rules fails. The rule's text is the row's `reason`;
the status is `refused` at stage `check`.

| # | Rule | Reason recorded |
|---|---|---|
| 1 | no symlink anywhere in the slot (the slot itself, a file, a folder, the manifest) | `symlink in the arm: <paths>` |
| 2 | every file in the slot's tree decodes as UTF-8 text | `non-text file in the arm: <paths>` |
| 3 | a manifest exists and parses | `no manifest` |
| 4 | the manifest's `changes` is not blank | `the manifest does not say what changed` |
| 5 | the manifest's `provenance` is not blank | `the manifest states no provenance` |
| 6 | at least one file changed | `the arm changes nothing` |
| 7 | every changed path matches an `include` glob (no absolute path, no `..`) | `outside the surface: <paths>` |
| 8 | no more than `max_files_changed` files changed | `<k> files changed; the surface allows <m>` |
| 9 | no file of the arm, and not its manifest, holds the benchmark's grader text (`leak_markers`) | `grader text in the arm: marker '<m>' in <path>` or `<path> matches the grader glob '<g>'` |
| 10 | with components opened: every change is in an opened component (a file, or a key of a file split by key) | `outside the opened components: <path> [<key>] [(owner: <owner>)]` |
| 11 | the changes span at most `max_axes_per_arm` axes (a composed arm is exempt) | `the arm changes <k> axes, one axis per arm: <axis> (<component>: <what>); ...`, or `..., at most <m> axes per arm: ...` |
| 12 | the owner has not refused it (`run --refuse ARM=REASON`) | `refused by the owner on reading the diff: <reason>` |
| 13 | the target's own check passes at build (`ArmRefused`) | the target's message |

Rules 1 to 11 are `engine/checks.check_arm`; rule 12 is the owner's; rule 13 is the target's.
Rule 9 applies only when the benchmark declares grader text
([the tripwire](frozen-evaluation.md#the-grader-content-tripwire)); rule 10 only when the
surface names components; rule 11 on the opened components, else on the target's own (in a
climb declared before `max_axes_per_arm`, only when the surface names components). For a
composed arm rule 8 allows as many files as its parts changed together. A split config file is read key by key against the parent's copy
(`changed_keys`); one that cannot be read is left to the target's check.
The bundled hermes target uses rule 13 to refuse a source arm whose hermes tests fail or that
removes hermes source files. Its `config.yaml` check (a pinned section changed, another
toolset enabled) is rule 13 too: a process target turns its check's `TargetError` on an arm
into `ArmRefused` (`refuse_unless_base`), so such an arm is recorded as `refused` at `check`;
only the base arm's failing check fails the climb.

A refused arm is never built, run or charged. It stays in the ledger, its diff stays under
`arms/<id>/`, and later proposers see it under `attempts/`.

A failure after the checks is not a refusal:

| What happened | Status | Stage |
|---|---|---|
| the target's `build` raised anything other than `ArmRefused` | `crashed` | `build` |
| a cell crashed or timed out | `crashed` or `timeout` | the stage it was at |
| a spike-run gate stopped it | `gated` | `spike` |
| the climb ended before it ran | `abandoned` | `build` or `check` |
