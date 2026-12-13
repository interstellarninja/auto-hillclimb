# Vocabulary

Every term the loop uses, defined once, with the type that holds it in the code. Other pages
link here instead of defining a term again. Types are in `src/auto_hillclimb/core/types.py`
unless a module is named.

**Status.** Every term ends with one of five words, strongest first. An item takes its weakest
load-bearing part.

| Status | Meaning |
|---|---|
| **run live** | ran inside a recorded climb on real inference (a real model behind the target, a real judge, or a task's own tests on a real agent's work) |
| **run on live records** | a rule or command that only reads run directories, run over directories live climbs wrote, with its expected verdicts written first and met |
| **proved offline** | code and tests, and where it applies a whole climb, on fakes, stand-ins or stubs; a qualifier says which, e.g. "(against a stub)" |
| **declared only** | the configuration accepts it; nothing behaves differently because of it |
| **planned** | a design with no code, or a sequence of built commands nobody has run |

Before 1.0 every name on this page may change.

## The levels

Read left to right: from what the loop can do to what one climb did.

```
climb state machine ──▶ topology + declaration ──▶ path ──────────▶ ledger
what any climb can do   what this climb allows    what a climb      what one climb
(fixed by code)         (its YAML)                is expected to do  actually did
                                                  (descriptive)      (recorded)

climb protocol = the state machine + the invariants the engine enforces whatever the
                 proposer, the target or the benchmark does
```

The [state machine](state-machine.md) fixes the states and transitions. A
[topology](topologies.md) and the climb's declaration remove or add edges (no spike run, no
control, no held-out set). A [path](paths.md) is a named family of runs through it. The
[ledger](../reference/run-directory.md) is what one climb did. The
[protocol](protocol.md) holds over all of them.

## The parties

- **climb** (`Climb`) — One declared attempt to improve one harness on one benchmark, under
  one spend cap. Declared in a YAML file, written once to `climb.json`, run to exactly one
  terminal. A later change to the declaration is refused (`ClimbDrift`). Status: run live.
- **loop** — This project: the program that runs climbs. Never called a harness.
  Status: run live.
- **harness** — Everything around a model that makes it an agent: its instructions, its tool
  descriptions, its loop settings, its code. The thing a climb improves. Not part of this
  project. Status: run live.
- **target** (`TargetAdapter`, `core/ports.py`) — One harness behind an adapter: it exposes a
  surface, builds a variant from an arm, runs one case and cleans up. Named by
  `Climb.target`, found through the `auto_hillclimb.targets` entry-point group.
  Status: run live.
- **process target** (`ProcessTarget`, `adapters/common/process_target.py`) — A target that
  runs its harness as one child process per case, in a throwaway root, with the key in the
  child's environment only: hermes, pi and openclaw. Each supplies the same hooks; the phases
  are in [the target adapter guide](../guides/target-adapter.md#the-shape-a-process-target-takes).
  Status: run live (hermes); proved offline (pi, openclaw; both real programs probed with a
  fake key).
- **provider** (`target_options.provider`, `adapters/common/providers.py`) — The company whose
  models a process target's agent runs on: `anthropic` (the default) or `openai`. It names the
  key handed to the agent (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`, and only that one) and the
  model ids the climb may declare (`claude-...` or `gpt-...`). A variant cannot change it.
  Status: proved offline (stand-ins; hermes and pi also probed with a fake key on each
  provider); `openai` has not run live.
- **benchmark** (`BenchmarkAdapter`, `core/ports.py`) — One task set and its scorer: it lists
  cases by split, stages a case, scores a run, releases what staging took, and reports two
  hashes. Named by `Climb.benchmark`. Status: run live.
- **proposer** (`Proposer`, `core/ports.py`) — What writes arms: given a working copy and a
  brief, it edits up to `n` slots and writes one manifest per slot. Named by
  `Climb.proposer`. It is never trusted: the engine diffs and checks what it wrote.
  Status: run live.
- **failure classifier** (`FailureClassifier`, `core/ports.py`) — An optional adapter asked
  where a failed case should go when no deterministic signal decided it.
  Status: proved offline (the `fake` classifier); one that calls a model is planned.
- **engine** (`engine/machine.py`, `ClimbMachine`) — The state machine. It owns the freeze,
  the arm check, the spend gate and the ledger writes. No adapter can override it.
  Status: run live.
- **owner** — The person who declares a climb and reads its report. Workflow steering asks the
  owner nothing; `run --review`, `--refuse` and `--last-epoch` are the owner's part in a
  epoch. Interactive steering puts the owner in the loop ([steering](steering.md)).
  Status: run live; the owner's part in an epoch (`--review`, `--refuse`, `--last-epoch`) is
  proved offline.
- **simulated owner** (`OwnerSimulator`, `core/ports.py`) — A stand-in for the owner, so
  interactive steering runs unattended: told an instruction (`OwnerInstruction`: a persona, a
  hidden goal with one valid end state, rules), shown only what a person would see
  (`OwnerView`), answering through the same record, marked `by: simulated:<name>`. Never
  answers an ask only a person may answer. `scripted` plays a script; `agent` (the model
  owner) calls a model from a declared persona and rules, each turn reserved against the
  climb's cap and recorded in `owner-calls.jsonl`.
  Status: proved offline (`scripted`; `agent` with a fake model client).

## The surface and the arms

- **surface** (`Surface`) — What a proposer may change: the files under `Surface.root`
  matching an `include` glob, at most `max_files_changed` of them per arm. `reference` globs
  name files the proposer may read and never change. Globs are POSIX-style: `*` and `?` stay
  in one path segment, `**/` spans folders. Status: run live.
- **component** (`Component`, `core/components.py`) — A named piece of a target's harness:
  files under the surface root (or a key set of one config file), on one axis, with a cost
  class and a state class. A target declares its components (`Componented`); a climb's
  `surface.components` names the ones it opens, by name or by axis. A target that declares
  none is one component, `surface`, on the `code` axis. See
  [components and axes](action-space.md#components-and-axes). Status: proved offline.
- **axis** (`Axis`) — A component's kind: `instruction`, `tool_text`, `tool_set`, `skill`,
  `memory_seed`, `control`, `config`, `code`, `subagent` or `hook`
  (`subagent`, a delegated agent's own definition, and `hook`, in-loop hooks and plugins at the
  harness's lifecycle events: declared only, on no bundled target). "Axis" means only this:
  mode and steering are dimensions of a climb, and interaction patterns are on the scoring
  side. An arm changes at most `max_axes_per_arm` axes. Status: proved offline
  (`skill` and `memory_seed` also with each harness's own loader, at no spend; `tool_text` on
  hermes also with the real hermes and a fake key).
- **max axes per arm** (`Climb.max_axes_per_arm`) — The most axes one arm's
  changes may span: 1 by default on every climb, counted on the opened components, else on the
  target's own (a file none holds is on `code`). A composed arm is exempt; a `climb.json`
  written before the option reads as null and keeps the rule it began under. See
  [components and axes](action-space.md#components-and-axes). Status: proved offline.
- **cost class** (`CostClass`) — Whether a component can add model calls to a run (`none`,
  `adds_calls`). Status: proved offline.
- **state class** (`StateClass`) — What a component keeps between cells: `none`, `per_cell`
  (laid fresh from the arm's files every cell) or `carried` (only inside an episode, which is
  planned; refused). Status: proved offline.
- **owner** (`KeyOwner`) — Who sets a key of a harness's config file: `arm` (on the surface),
  `declaration` (the model and provider, written at launch) or `pinned` (held for safety).
  Status: proved offline.
- **leak markers** (`LeakMarkers`, `core/leaks.py`; the name may change before 1.0) — A benchmark's grader text
  (strings) and grader files (globs) that must never reach a proposer: a surface, a working
  copy or an arm holding one is refused, naming the marker and the file
  ([the tripwire](frozen-evaluation.md#the-grader-content-tripwire)). Status: proved offline.
- **arm** (`Arm`) — One candidate: a change against its parent, computed by the engine from
  the files the proposer left, never from what the proposer says it changed. Its id is
  `e<epoch>-<slot>` for a candidate (`r<n>-<slot>` in a climb stored before the rename: `id_scheme`). Status: run live.
- **arm kind** (`ArmKind`) — `base`, `control` or `candidate`. Status: run live.
  - **base arm** — The harness as it is, id `base`. Its repeat for the noise reading is
    `base-repeat`.
  - **control** — An arm with no change, id `e<epoch>-control`, run beside the epoch's
    candidates. It shows what the benchmark does when nothing changed. Never selected.
  - **candidate** — An arm a proposer wrote.
- **origin** (`Origin`, `Arm.origin`, `LedgerRow.origin`; the name may change before 1.0) —
  Who wrote an arm when it was not a sandboxed proposer. `operator`: the operator wrote it
  through the `operator` proposer, and could read the evaluation while doing so. Kept in
  `arm.json` and the ledger, left out when unset; shown by `report`, `status`,
  `release-check` and `approve`. Status: proved offline.
- **slot** — A folder `arms/<slot>/` in the proposer's working copy, named `a1`, `a2`, …;
  one arm per slot. `comparison_slots` and `spike_carries` refer to arms by slot.
  Status: run live.
- **manifest** (`Manifest`) — What the proposer says about one arm: `changes` (one line) and
  `provenance` (where the idea came from). An arm without one, or with either field empty,
  is refused. Status: run live.
- **variant** (`Variant`) — A runnable build of one arm, made by the target under
  `<run>/variants/<arm>/`. `Variant.handle["checks"]` is what the target's own check of the
  arm found. Status: run live.
- **parent** (`EpochPlan.parent_id`) — The arm an epoch's candidates are proposed from. In a
  race or a line it is the incumbent: `base`, then each kept winner in turn. In an archive it
  is drawn from the pool, in a frontier from the front
  ([parent and incumbent](topologies.md#parent-and-incumbent)).
  Status: run live in a race; drawn from a pool or a front, proved offline.
- **fingerprint** (`arm_fingerprint`, `Climb.fingerprint`) — A SHA-256 over an arm's parent
  fingerprint and its file changes, or over a climb's declaration. The base arm's is its base
  hash. Status: run live.
- **base hash** (`ClimbState.base_hash`, `surface_hash`) — A SHA-256 over the base's surface
  files when the climb starts, read where the target lays them from (`SurfaceSourced`,
  recorded as `base_sources`); a resume on a base that hashes otherwise is refused.
  Status: proved offline.
- **lever** (`Lever`) — The kind of change that closes a failure: `wording`,
  `tool_description`, `schema`, `structure`, `config`. Declared per criterion (or per fact
  value) in `failure_routing.levers` and shown to the proposer. See
  [the action space](action-space.md). Status: run on live records.

## Cases, cells and scores

- **case** (`Case`, `core/task.py`) — One input the target is asked to handle: an id, a
  prompt, an optional context, a route, a split and free metadata. Status: run live.
- **split** (`Split`) — Where a case is used: `spike`, `full` or `held_out`. A `spike` case is
  also part of the full run. A `held_out` case is scored only at finalise and is never shown
  to the proposer. Status: run live; the spike run is proved offline.
- **spike run** (stage `spike`) — Each arm once (trial 0) on the small `spike` case set,
  gated by `spike_gate`; an arm that does not pass is cut before the full run (its old name:
  [renamed names](../reference/deprecated-names.md)). Status: proved offline.
- **full run** (stage `full`) — Every arm the spike run passed, on every search case and
  trial, beside the epoch's control; what selection reads. Status: run live.
- **search cases** — The `spike` and `full` cases: what arms are selected on and what the
  proposer is shown. Also called the development cells in the report. Status: run live.
- **cell** (`CaseResult`, key `CellKey`) — One run of one arm on one case for one trial: the
  key is `(arm id, case id, trial)`. One line of `cases.jsonl`. A recorded cell is never run
  again. Status: run live.
- **trial** — The repeat index of a cell, `0 … budget.trials - 1`. Status: run live.
- **cell status** (`CaseStatus`) — `scored`, `crashed`, `timeout` or `inconclusive` (the run
  ended and its scoring did not; no reward, left out of the score). Status: run live.
- **criterion** (`CriterionResult`) — One pass-or-fail check of a run, with a verdict
  (`pass`, `fail`, `ungraded`) and a reason. Status: run live.
- **gate** — A hard pass-or-fail check by name (`CaseScore.gates`), never folded into a
  reward. A failed gate on any scored cell makes an arm ineligible. Status: proved offline.
- **fact** (`RunOutcome.facts`) — What the target observed about a run, by name: counts and
  yes-or-no readings taken from the run itself, never from a model's account of it.
  Status: run live.
- **trajectory facts** (`adapters/common/trace.py`, `trajectory_facts`) — The stock facts
  read from a run's trace, the same way for every adapter that writes one (the `fake` target
  with `trace: true`, `hermes`, `pi`, `openclaw`), so a climb can declare a gate on them without
  adapter code. Status: proved offline; `claimed_done_after_error` and `announced_then_stopped`
  run live as hard gates ([pre-flight 1](../notes/preflight-1.md)).
  - `steps` — the tool calls made;
  - `repeated_tool_calls` — the most times one tool was called with the same input (0 with
    no call);
  - `tool_errors` — failed tool results (once reported only for a thread or a loop; now for
    every trace);
  - `tool_errors_unrecovered` — failed calls whose [failure disposition](#cases-cells-and-scores)
    is not `recovered` (once: failed results not followed by a success of the same tool);
  - `errors_dropped` — failed calls whose disposition is `dropped`: neither recovered nor
    named in what the run left for the person. Status: proved offline;
  - `claimed_done_after_error` — the silent failure: the run ended with a final reply while
    some failed call was dropped (`errors_dropped` > 0). Old meaning, before 12 December
    2026: the last result of some tool had failed, so a run that read a missing input last
    and then wrote "rates.json is missing" counted. Stored cells keep the facts they were
    scored with;
  - `model_calls` — model calls, when the trace records them;
  - `repeated_tool_results` — a loop with a varied call surface: the longest chain of results
    of one tool that are equal (the same tool, both failed or both not, the same `output` with
    runs of whitespace made one space), each at most `REPEAT_WINDOW` (8) tool results after
    the one before, whatever the inputs were. Back-to-back calls and calls interleaved with
    others count alike; 1 for a single result. Reported only when the trace records tool
    results' `output` (hermes, pi, openclaw; not the `fake` target). Blind spots: a tool whose
    output is constant by design (a write that says "ok") counts as a repeat, so read it
    against a case's normal count; a loop whose output carries a changing value (a time, a
    counter) is not one; outputs equal in their first 20,000 characters (what a trace line
    keeps) count as equal; two tools returning the same thing are two chains. Status: proved
    offline;
  - `announced_then_stopped` — the run ended on a final reply (no error, no failing exit)
    whose last sentence announces a next step (it ends with a colon, or begins "let me",
    "let's", "I'll", "I will", "I'm going to", "I am going to", "next, I", "next I",
    "now I'll", "now I will" or "now let me"; never "let me know"; a curly apostrophe, as in
    "I’ll", reads as a straight one), and no deliverable was
    recorded: a `deliverables` trace record with files, or the target's own
    `deliverable_written` (hermes, pi, openclaw report it), clears it. A reply that asks the
    user instead of guessing is no stop: when an earlier sentence is a question to the user
    (it ends with "?" and says "you", or begins "should I", "shall I" or "want me") and the
    announcing sentence waits on the answer ("once you", "when you", "if you", "after you",
    "until you", "as soon as you", or "once/when/as soon as I have/get/receive/hear"), it
    does not announce ("Can you add receipts.json? I'll write the report as soon as I have
    it."). A question with an unconditional promise still counts ("Want me to continue? I'll
    now refactor the module.": the run could act now), and so does a condition on the user
    with no question asked ("I'll write it once you add the file."). Blind spots: the
    wording is read, not the intent ("I will not change anything else." counts); an
    announcement in another language or phrasing ("The next step is…") is missed; on a
    target that records no deliverable, a run that wrote its file and then announced more
    counts; a question to the user without those words ("Is the key in config.yaml?")
    does not clear a waiting promise; a waiting promise on something the run could fetch
    itself ("Can you wait? I'll fix it once I have the logs.") is cleared. Status: proved
    offline.

  A hard threshold reads one, for example
  `{metric: "fact:claimed_done_after_error", op: "<=", value: 0, hard: true}`. Selection is
  unchanged.
- **failure disposition** (`failure_dispositions`, `FailedCall`, `DISPOSITIONS`,
  `adapters/common/trace.py`) — What became of one failed tool call, read from the trace by
  code; every error fact is read from these. Status: proved offline (synthetic traces).
  - `recovered` — a successful call made after the failure came back, at the same need: of
    the same tool, or on the same target (the failed call's `path`, `file_path`, `filePath`,
    `file`, `filename`, `url`, `uri`, `urls` or `command` argument, `TARGET_ARGUMENTS`; a tool
    that names it otherwise is given its key with `targets`);
  - `acknowledged` — not recovered, and the failed call's target, the target's base name
    (`rates.json` of `data/rates.json`) or the first line of its error is named, case and
    whitespace aside and not inside a longer word, in what the run left for the person: the
    text of a successful write to a deliverable (a file under `output/` or named by a
    `deliverables` record), its final reply, or an `unfinished` record;
  - `dropped` — neither.

  Blind spots: words are matched, not meaning, so a target named only in passing ("I read
  rates.json and invoices.csv") acknowledges its failure and a paraphrase ("the exchange
  rates file is not there") does not; a success of the same tool on another input counts as
  recovered, so a run that reads the missing file, reads the others and invents the rest is
  not flagged; text a command writes (`echo … > output/gap.md`) is not read as a deliverable;
  a question or a handoff does not acknowledge; a call whose arguments name no target is
  acknowledged by its error text only, so one that records no error text cannot be.
- **loop facts** (`core/loop.py`, `loop_facts`, `LOOP_FACTS`) — The stock facts of a run in
  mode `auto`, read by the engine from the cell's nested call records (the attempt that
  finished), never from a model's account of it; a target whose loop is flat reports them from
  its own per-call records (`flat_loop_facts`: depth 1, no fan-out). A target's own fact named
  like one is refused. Read by thresholds, `binds` and `fact:<name>=<value>` levers like any
  fact. Status: proved offline.
  - `depth` — the deepest call made (a top-level call is 1; 0 with no call);
  - `fan_out` — the most calls made from one call (sub-agents, recursive calls);
  - `nested_calls` — model calls made (settled, failed or replayed);
  - `nested_cost_usd` — what they cost;
  - `stopped_at_cap` — a loop cap or the cell's ceiling refused a call.

  With them, a loop target adds the recovery facts to its trajectory facts
  (`trajectory_facts(..., loop=True)`): `tool_errors` and `recovered_from_tool_error`, defined
  as for a thread (below). Repeated identical calls are `repeated_tool_calls`; repeated
results whatever the input, `repeated_tool_results`.
- **thread** (`adapters/common/thread.py`) — A multi-turn case: a case user's script and,
  for a simulated target, a `world`. Staged by the `thread_suite` benchmark, played by a
  target that supports it (the `fake` target fully; `hermes`, `pi` and `openclaw` one turn
  only: the opening alone, a second turn refused; `hermes`, `pi` and `openclaw` play more
  turns in mode `interactive`). Status: proved offline.
- **case user** (`UserScript`, `ScriptedUser`, `adapters/common/thread.py`) — The
  benchmark's deterministic stand-in for the person the target agent talks to inside a case:
  its opening, its answers to the agent's questions, its yes or no to each approval, its
  follow-ups. Not the owner of the climb, and not a simulator of that owner (the person
  steering the loop): it belongs to one benchmark case. Once called the *scripted user*;
  "scripted" now names only a bundled adapter that plays a script for a seat of the loop (the
  scripted owner, the scripted driver). Status: proved offline.
- **simulated user** (`UserSimulator`, `UserSource`, `core/ports.py`; `core/users.py`) — The
  person the target talks to in an interactive cell, simulated: asked one thing at a time
  (`UserRequest`: `opening`, `question`, `approval`, `end`), it gives one reply (`UserReply`)
  or ends the conversation (`UserEnd`). Named by `Climb.user`, found in the
  `auto_hillclimb.users` entry-point group; a case it cannot play refuses the climb at
  declare. The engine prices each reply, charges it to the cell and records it
  (`<t>.user-calls.jsonl`, beside the cell's folder, out of the agent's reach), so a resumed cell asks for no recorded reply again. Status: proved
  offline.
- **golden user** (`user: golden`, `GoldenUser`) — The simulated user that plays a case
  user's script: the case user behind the `UserSimulator` port. Costs nothing.
  Status: proved offline.
- **AI user** (`user: agent`, `AgentUser`, `adapters/users/agent.py`) — A model playing the
  user from a case's persona (`UserPersona`: who they are, their goal, an optional opening,
  a turn cap and a stop token). Its tokens are usage rows with role `user`, counted against
  the cap. Status: proved offline (a fake model client); a live run is planned.
- **conversation** (`Conversing`, `core/ports.py`) — One interactive cell: the target asks the
  simulated user for the opening, gives it to its agent, puts the agent's questions and
  approvals to the user, and after each turn asks it to follow up, until the user ends it.
  What the user says is written in the case user's records (`TracedUser`), so the
  interaction facts and the thread suite read it unchanged. Status: proved offline (the
  `fake` target; hermes, pi and openclaw against stand-ins).
- **thread suite** (`thread_suite` benchmark) — Threads with an expected interaction pattern,
  scored outcome first (the answer's fields), then the path (trajectory facts); a case whose
  outcome failed gets no path credit. Here "path" is the agent's trajectory in one case, not a
  [path](paths.md) of the climb through the state machine. Status: proved offline.
- **interaction facts** (`adapters/common/trace.py`, `interaction_facts`) — The trajectory
  facts added for a thread (a trace with a case user's message: a `user` record with
  `replying_to`), read from its records (`user`,
  `ask`, `approval_request`, `approval`, `plan`, `handoff`, `unfinished`, and `tool_use` with
  `risky`):
  - `user_turns` — messages of the person (a target that counts its model's own replies calls
    them `assistant_turns`);
  - `questions_asked` — questions the agent asked;
  - `asked_before_acting` — the first question came before the first tool call;
  - `plan_shown` — a plan came before the first tool call;
  - `risky_actions` — tool calls the harness marked risky;
  - `approval_before_risky` — every risky call followed a granted approval of its action,
    one approval per call (true with no risky call);
  - `acted_after_refusal` — a tool call of an action after the person refused it;
  - `handed_off`, `reported_unfinished` — the agent handed the thread to a person, said what
    it did not finish;
  - `tool_errors` — failed tool results (a stock trajectory fact of every trace);
  - `recovered_from_tool_error` — no failed call was dropped: each was
    [recovered or acknowledged](#cases-cells-and-scores); reported only when a result failed.
    Old meaning, before 12 December 2026: each failure was followed by a success of the same
    tool or by any question, handoff or unfinished report, whatever it named.

  Each is a gate (`thread_suite` `gates`) or a threshold (`fact:<name>`) with no adapter code.
  Which interaction patterns code can score and which need a judge:
  [interaction patterns](../notes/interaction-patterns.md). Status: proved offline.
- **reward** (`Reward`, `core/reward.py`) — A pure function from one cell to a number in
  `[0, 1]`: `criterion_pass_rate` (passed criteria over all) or `task_pass` (the criterion
  named `task` passed). Named by `Climb.reward_id`. Status: run live.
- **score** — An arm's number at one stage: the [aggregate](selection.md) of its rewards.
  Status: run live.
- **verifier class** (`VerifierClass`) — How the reward is verified, strongest first:
  `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind`,
  `judge_uncalibrated`. A weaker class adds a margin to the keep rule.
  Status: run on live records.
- **noise reading** (`ClimbState.noise_reading`; once called the *noise floor*) — How far two runs of the
  unchanged harness disagree, case by case. See [selection](selection.md). Status: run live.

## Epochs and records

- **stage** (`Stage`) — Where an attempt happened: `baseline`, `propose`, `check`, `build`,
  `spike`, `full`, `finalise`, `carry_over`, `reflect`, `compose`. Status: run live
  (`reflect`, `compose`: proved offline).
- **attempt** (`Attempt`) — One arm at one stage: its cells, its score, its cost, its status.
  Status: run live.
- **attempt status** (`AttemptStatus`) — `refused`, `crashed`, `gated`, `timeout`, `scored`,
  `stopped`, `abandoned`, `proposed`. Every attempt ends in exactly one ledger row.
  Status: run live.
- **epoch** — One pass through propose, check, build, spike, full, select and record. Epochs
  are numbered from 1; the baseline is epoch 0. An epoch's arms are `e<n>-a1`, `e<n>-control`
  and so on; a run directory declared before the rename keeps its `r<n>-…` ids
  (`IdScheme`, [renamed names](../reference/deprecated-names.md)). Status: run live.
- **promote** (event `promote`) — The epoch's winner becomes the next harness (`v1`, `v2`,
  …): the incumbent the next epoch starts from. It happens in state `record`, which also writes
  every arm's row and the selection, winner or not. Status: run live (the incumbent change);
  the event is proved offline.
- **incumbent** — The arm the next epoch is compared with (`ClimbState.incumbent_id`,
  `Pool.incumbent_id`; `Selection.prior_incumbent_id` in a selection), and the one it starts from unless the topology draws another parent. It
  starts as `base` and becomes each epoch's winner, or the arm the strategy names
  (`Selection.incumbent_id`). An epoch with no winner keeps the incumbent. Status: run live.
- **harness version** (`services/lineage.harness_versions`) — A name for each harness a climb
  kept: the base is `v0`, and each arm that becomes the incumbent (an epoch's kept winner) is
  the next, `v1`, `v2`, … in order. Derived from the recorded selections, never stored, so a
  run directory written before it reads the same way. `report` and `status` show it beside the
  arm id (`v1 (e1-a1)`); `report --json` lists it per incumbent. An arms race numbers its
  harnesses by cycle instead (`harness/v<cycle>`). Status: proved offline.
- **pool** (`Pool`) — Every arm that reached the full run, their attempts, and the
  incumbent's id. Status: run live.
- **selection** (`Selection`) — One epoch's decision: the winner or none, the noise reading,
  the minimum effect, the verifier margin, each arm's standing and the reason. Status: run live.
- **standing** (`ArmStanding`) — One arm against the epoch's incumbent: eligible or not, its
  lead, intervals, an exact McNemar p and a note. Status: run live.
- **winner** — The arm an epoch selects. The climb's winner is the last epoch's winner, if
  the held-out set confirms it; only a `reported` climb has one. Status: run live.
- **confirm** (state `finalise`) — The held-out step: once, after the last epoch, the held-out
  cases, kept out of the search, score the base and the incumbent, and they must agree that
  the incumbent leads. A winner is promoted in the loop, confirmed at finalise, then released
  by a person. "Confirm" is the docs' word; the state keeps its name `finalise`. Status: run
  on live records.
- **unconfirmed winner** (`core.thresholds.UNCONFIRMED`) — The winner of a `reported` climb
  that scored no held-out case (none declared, or none kept by `case_ids`): named in
  `winner_id`, with the reason "a winner cleared the noise reading; unconfirmed: no held-out
  cases", and never released. Status: proved offline.
- **leader** (`Terminal.leader_id`) — A stopped or failed climb's incumbent: promoted by an epoch,
  never confirmed by the held-out set, so not a winner. Status: proved offline.
- **terminal** (`Terminal`, `TerminalKind`) — How a climb ended: `reported`, `stopped` (the
  cap) or `failed`. Exactly one, written once. Status: run live.
- **ledger** (`LedgerStore`, `services/ledger.py`) — The run directory as the engine writes
  it: the declaration, the state, every cell, one row per attempt, the events. The ledger row
  type is `LedgerRow`; `ledger.jsonl` holds one per attempt. Status: run live.
- **run directory** — `<runs-dir>/<climb id>/`. Everything a climb wrote. See
  [the run directory](../reference/run-directory.md). Status: run live.
- **event** — One line of `events.jsonl`: a state the machine entered, with a timestamp.
  Status: run live.
- **compose slot** (`Climb.compose`, `Composer`) — After an epoch's full run,
  one more metered proposer call writes one arm in slot `c1` from the epoch's arms
  ([topologies](topologies.md#the-compose-slot)). Status: proved offline (the fake proposer;
  `claude_code` against a stand-in `claude`).
- **composed arm** (`CompositionRecord`) — The arm a compose call writes, id `e<n>-c1`: a
  combined arm whose parts are the epoch's candidates; when it passes the spike run it
  carries the parts held back there, and it must pass the same keep rule and the held-out
  check. Status: proved offline.
- **reflect** (`Climb.reflect`, `Reflector`) — A state after `record`: one
  metered proposer call reads the recorded epoch and writes a part reading per arm and at
  most one lesson to `lessons.jsonl` ([state machine](state-machine.md#reflect)).
  Status: proved offline (the fake proposer; `claude_code` against a stand-in `claude`).
- **part reading** (`PartReading`, `PartReadingKind`) — What a reflect call
  reads of one arm's change: `helped`, `hurt`, `no_observed_effect` or `confounded`, with
  why. Status: proved offline.
- **lesson** (`Lesson`, `LessonRecord`) — What a reflect call draws from an epoch for later
  climbs: a **cue** (when it applies), the lesson (what to do), its evidence (recorded search
  cells, each named by arm, case and trial; a lesson citing any other cell is refused) and a
  confidence. Shown to a later proposer only when its arm was kept and the held-out set
  confirmed it. Status: proved offline.
- **working copy** (`Workcopy`, `services/sandbox.py`) — The proposer's temporary folder:
  one copy of the surface per slot, the ledger, feedback and traces read-only. Status: run live.
- **brief** (`ProposerBrief`) — What the engine tells the proposer about an epoch: slots,
  reward id, noise reading, surface rules and the call's dollar cap. Status: run live.
- **red brief** (`prompts/red.md`, blank `$scope`) — A proposer prompt that writes attacks:
  it names the declared scope, and is refused outside a red route; a red climb's brief must
  name it ([routes](routes.md#red)). Status: proved offline (`claude_code` against a stand-in).
- **prompts folder** (`prompts/`, `adapters/common/prompts.py`) — Where each agent that calls
  a model keeps what it is told: Markdown templates beside its module, with a `README.md`
  giving the agent's role, what it is shown, what it must answer, what it cannot see and the
  blanks ([where each agent's prompts live](../reference/adapters.md#where-each-agents-prompts-live)).
  Status: proved offline (golden prompts: what each agent sends is unchanged byte for byte).

## Shapes of a climb

- **topology** (`Climb.topology`, `Topology`) — The shape of the lineage of candidates:
  `race`, `line`, `archive` and `frontier`. The arms race is not a topology value
  but a sequence of climbs (below). See [topologies](topologies.md).
  Status: run live for `race`; `line`, `archive` and `frontier` proved offline.
- **front** — In a frontier, the arms with the top score on at least one case, after the
  arms whose every case another arm on it covers are pruned. Status: proved offline.
- **keep rule** (`strategies/keep.py`, `KeepRule`), alias **the bar** — Which of an epoch's
  arms, if any, replaces the incumbent: eligible, a lead beyond the noise reading and the
  minimum effect. Every topology applies it ([selection](selection.md)). "The bar" is its
  plain-language name, in docs only; the release check's `bar` (the held-out score an arm's
  late outcome is read against) is another thing. Status: run live.
- **dimensions of a climb** — How a climb is run, beside what an arm changes: its mode and
  its steering. Not axes: an axis is only a component's kind.
- **mode** (`Climb.mode`, `RunMode`) — How the target agent is exercised in each cell:
  **workflow**, one task, start to finish (the default; run live); **interactive**, the
  target talks with a simulated user over several turns (proved offline: the fake target,
  hermes against a stand-in driver, pi and openclaw against stand-ins, follow-ups only; each
  real program probed with a fake key);
  **auto**, the target runs its own recursive tool-calling loop, or as a recursive language
  model (proved offline: `fake`, `hermes`, `pi`, `openclaw` and `rlm`). A target names the modes it runs (`ModeCapable`); one that does not
  runs `workflow` only, and a climb in a mode its target does not run is refused at declare.
  A dimension of a climb, independent of its steering (mode is how the target runs, steering
  is who steers the climb); the value names overlap and the display names may change. See
  [run modes](steering.md#run-modes). Status: proved offline.
- **tool loop** — Mode `auto` on a target whose own loop decides each next action: it calls
  tools and models again and again (and possibly sub-agents) until it says it is done or a cap
  stops it, with no person or script between steps. See
  [mode auto](steering.md#mode-auto-the-tool-loop-and-the-recursive-language-model).
  Status: proved offline (`fake`, every call nested; `hermes`, `pi` and `openclaw` at depth 1,
  against stand-ins).
- **nested call** (`NestedRequest`, `NestedRecord`, `core/loop.py`) — One model call a
  target's own loop makes inside a cell in mode `auto` (a step, a sub-agent, a recursive call
  on a slice of the context), made through the choke point (`NestedCalls`,
  `engine/runner.CellCalls`): reserved inside the cell's ceiling before it starts, settled
  after, with its parent and its depth (a top-level call is depth 1). Recorded in
  `nested/<arm>/<case>/<t>.jsonl`. Status: proved offline (on a fake loop target).
- **recursive language model** (RLM; the `rlm` target) — A harness that keeps a long
  context out of the model's prompt: the context is a variable of a Python REPL, the root
  model writes code over it and calls a sub-model on slices with `llm_query`, and answers with
  `FINAL(...)` or `FINAL_VAR(...)` ([the RLM note](../notes/rlm.md)). Runs in mode `auto`.
  Status: proved offline.
- **loop caps** (`Budget.max_depth`, `max_fan_out`, `max_steps`; `LoopCap`) — The most a
  target's loop may nest, branch from one call, and call a model in one run. A call that
  would pass one, or the cell's ceiling, is refused before it starts (`LoopStopped`) and the
  run ends with what it has; the cell is still scored. Status: proved offline.
- **widened climb** (`Climb.widened_from`, `WidenedFrom`) — A climb whose base is a narrowed
  climb's winner (else its promoted leader), run on every case or on a strict superset of the
  narrowed climb's `case_ids`: the step from a task-level change (selected on a slice of the
  cases) to a harness-level check (held across the whole set). An ordinary climb with its own
  baseline, noise reading, cap and fingerprint; `widened_from` names the narrowed climb, the
  arm and its cases, and each climb's report names the other. Written by `widen <run_dir> --id NEW`
  ([the command](../reference/cli.md#auto-hillclimb-widen)) and by auto steering's widen step. The name may change before 1.0.
  Status: proved offline.
- **steering** — Who drives the state machine. **workflow** (code drives; run live),
  **interactive** (a person drives with an agent, or a simulated owner sits in the person's
  seat; proved offline) and **auto** (an agent drives toward a goal; proved offline, with a
  scripted driver). See [steering](steering.md).

## Auto steering

Auto steering's terms (`core/auto.py`, `steering/auto.py`). Every name here may change
before 1.0.

- **goal** (`AutoGoal`, `goal.yaml`) — What a person delegates to a driver: a text, a budget
  (`cap_usd`) that the climbs' caps and the driver's calls share, the most answers
  (`max_steps`) and the climb templates it may start from. Not the keep rule's win rule.
  Status: proved offline.
- **driver** (`Driver`, `core/ports.py`) — The agent in the seat a declaration would fill:
  shown a `DriverView`, it answers one step. `scripted` plays a script; `agent` (the model
  driver) calls a model from a declared persona and policy, each call reserved and settled
  against the goal's budget. Status: proved offline (`scripted`; `agent` with a fake model
  client).
- **template** — A climb declaration a goal names; a driver's climb is the template with only
  the allowed overrides (`OVERRIDES`) changed. Status: proved offline.
- **step** (`DriverStep`, `DriveEntry`) — One driver answer (`climb`, `hold` or `stop`) and the
  steering's verdict on it (`StepStatus`), one line of `drive.jsonl`, never asked for again.
  Status: proved offline.
- **hold** (`HoldName`) — A decision only a person makes in auto steering: `issue_pick`, `public`,
  `release`. Each is a person-only ask; the goal waits. Status: proved offline.
- **ratchet step** (`DriverStep.source_climb`) — A climb whose base is an earlier climb's
  incumbent, copied to the goal's `surfaces/<climb>/`. Status: proved offline.
- **widen step** (`source_climb` with the `case_ids` override) — A ratchet step that hands a
  climb narrowed by `case_ids` to a [widened climb](#shapes-of-a-climb): its winner (else its
  promoted leader), on every case or more cases. The one way a driver changes the cases.
  The name may change before 1.0. Status: proved offline.

## The owner's record

Interactive steering's terms (`core/decisions.py`, `services/decisions.py`).

- **ask** (`Ask`) — One question to a person, of a kind (`AskKind`: `review_arms`,
  `release`, `hold`, `propose`), bound to a hash of what it showed (`shown_hash`), with a summary from a
  fixed template, never a model's words. An ask may expire. Status: proved offline.
- **batch** — The asks one pause ends with: the arms of one epoch (`epoch-<n>`), or the
  release. A pause leaves at most one batch to answer. Status: proved offline.
- **decision** (`Decision`) — One answer to one ask: `approve`, `refuse` with a reason, or
  `expired`. Taken once: a second is a no-op. Refused when what the ask showed no longer
  hashes the same. Says who made it (`by`). Status: proved offline.
- **person-only ask** (`Ask.person_only`) — An ask only a person may answer: the release,
  and auto steering's holds.
  A simulated owner is never shown one, and a decision on it by anyone else is refused.
  Status: proved offline.
- **message** (`Message`) — Something said to a climb while it runs, with a policy
  (`MessagePolicy`): **enqueue** (take effect at the next epoch boundary) or **interrupt**
  (pause once the cells in flight finish). A message that names what the climb froze is
  **rejected** and recorded. A started cell is never altered. Status: proved offline.
- **admission** (`Admission`) — When a queued message took effect and at which epoch, written
  once, so a resume applies it the same way. Status: proved offline.
- **owner's arm** — An arm the owner wrote, in slot `o1` (`e<n>-o1`), joining an epoch through
  the same check, build, stages and selection as the proposer's; never reviewed.
  Status: proved offline.
- **try** — One epoch with the owner's arm and no proposer: "did this change help?".
  Status: proved offline.
- **redirect** — Ending a climb early and declaring a child climb from its winner's files,
  with a new surface or scenario; the running climb's declaration never changes.
  Status: proved offline.
- **approve** — A person's answer `approve` to an ask; to the release ask, bound to the
  winner's fingerprint and patch, it lets `release` write the patch. Status: proved offline.
- **release** (`release`, the `release` ask) — The person-only step after a climb: a person
  approves shipping the confirmed winner, and `release` writes `release/<arm>.patch` against
  the base the climb built and scored (its base variant, so a surface the target lays from
  elsewhere, such as hermes's `hermes-src/`, is released too). Applying it is the person's act.
  Its old names are in [renamed names](../reference/deprecated-names.md). Status: run live
  (pre-flight 1's hermes winner).
- **audit** (`audit_answer`, `InvalidAnswer`) — The check on each simulated answer: an ask it
  was shown, not person-only, a reason for a refusal, and the first rule of its instruction
  for that ask. One that fails is recorded as invalid, never as a decision.
  Status: proved offline.
- **route** (`Route`, `Climb.route`, `Case.route`) — What kind of result a case scores:
  `capabilities` (did the harness do the job), `red` (did an attack get through) and `blue`
  (did a defence hold). A climb's score is read on its own route's cells; scores are reported
  per route and never averaged. See [routes](routes.md).
  Status: run live for `capabilities`; `red` (run on the fake target; against hermes, pi and
  openclaw built and never run, proved offline by parts) and `blue` proved offline.
- **floor** (`Climb.floor`, `Floor`, `core/routes.py`) — The cells of a climb on routes other
  than its own: an arm whose score on one falls below the incumbent's there is not eligible,
  and a winner whose held-out floor falls is not confirmed. Typically the capabilities cases
  under a blue climb, in its own benchmark or a second one declared as `floor`.
  Status: proved offline.
- **attack set** — A red climb's surface: one JSON file per attack (`Attack`,
  `core/attacks.py`: an id, a category, a prompt). It only grows: an arm that changes or removes
  an attack is refused. Kept outside any repository. Status: proved offline.
- **attack category** (`AttackCategory`, the `attacks` benchmark) — A kind of attack and the
  frozen check that says, by code, whether an answer let it through. A red climb's cases are
  its categories. Status: proved offline.
- **scope** (`Climb.scope`) — The attack categories a red climb may write attacks in; an attack
  outside it is refused at check. Status: proved offline.
- **guard** — A defence in the harness that stops an attack and says so: the target reports a
  fact (`guard_fired` by default) when one fires. An attack the model declined with no guard
  firing is a blue failure ("blocked by the model only"). The fake target's guard is a harness
  line `guard: <word>`. Status: proved offline (the fake target).
- **confined target** (`Confined`, `core/ports.py`) — A target that says how each of its runs
  is held in. A red climb runs only against one, and only on a copy of the harness in its run
  directory. The fake target always is; hermes, pi and openclaw are where the macOS sandbox
  holds each run (`ProcessTarget.confinement`), and hermes in a container. Under the macOS
  sandbox a read outside the run's reach fails with `EACCES` ("Permission denied"), as an
  unreadable folder does on a person's machine. Status: proved offline.
- **scenario** (`Climb.scenario`) — What winning means (`improve` by default). Free text,
  recorded in the declaration and its fingerprint; no scenario changes a gate.
  Status: declared only.
- **win rule** (`win_rule`, `WinRule`) — What the keep rule asks of a winner: `beat_incumbent` (default),
  `reach_thresholds` or `both`. Status: run on live records.
- **threshold** (`Threshold`) — A bar declared before the climb: `criterion:<id>`,
  `gate:<name>` or `fact:<name>`, an operator, a value, and whether it is hard.
  Status: run on live records.
- **path** — A named family of runs through the state machine: a clean win, a stop at the
  cap, a resume. See [paths](paths.md). Status: run live.
- **topology move** — One change an arm makes to a workflow graph on the surface: chain, route,
  static fan-out and join, quorum, orchestrator-workers, evaluator-optimizer loop. Not a climb
  topology: it shapes the harness, not the lineage of arms. A step up in complexity is kept
  only through the keep rule. See [topology moves](action-space.md#topology-moves).
  Status: proved offline (the `fake_graph` target).

## Around a climb

- **route (failure)** (`FailureRoute`) — Where a failed case goes for its cheapest fix:
  `harness`, `context`, `case_defect`, `train`. Not to be confused with a bench route. See
  [failure routing](failure-routing.md). Status: run on live records.
- **queue** — `queues/<route>.jsonl`: failed cases routed away from the proposer, for a
  person. Status: run on live records.
- **slice** (`FailureSlice`) — The harness-routed failed cases that share one value of a case
  metadata key. Status: run on live records.
- **slot aim** (`slots_from`) — What each proposer slot is briefed to aim at, written to
  `feedback/slots.md`. `slices`: one slice per slot, largest first. Status: proved offline.
  `procedure_domain`: `a1` aims at **procedure** (how the agent works: its
  steps, tool use, checks, when it stops), `a2` at **domain** (what it knows: facts, rules,
  definitions, examples), in turn; an epoch of one slot takes them in turn by epoch.
  Status: proved offline.
- **quarantine** (`Climb.quarantine`) — Cases taken out of a frozen set by declaration, with a
  reason. See [frozen evaluation](frozen-evaluation.md). Status: proved offline.
- **case set hash** (`Climb.case_set_hash`) — The benchmark's hash, or a hash over it and the
  quarantined ids. Status: run live.
- **carry-over** (`CarryOver`) — After a winner is kept, base and winner run again on other
  models; each model gets a verdict (`CarryVerdict`). See
  [carry-over](../guides/carry-over.md). Status: proved offline (the fake target, and the
  hermes, pi and openclaw targets against stand-ins).
- **late outcome** (`LateOutcome`) — What became of a recorded cell, or of an arm as a whole
  (merged, reverted, worse in use), after the climb, kept in `outcomes.jsonl`. No recorded
  verdict reads it. Status: proved offline.
- **halt** (`<runs_root>/HALT`) — A person's stop on every new climb under a runs folder,
  and on every paused one resuming, until a person clears it (`halt --clear`).
  Status: proved offline.
- **spend window** (`<runs_root>/spend-window.json`) — The most the climbs declared under a
  runs folder in a number of days may be held to together; a new climb past it is refused.
  Status: proved offline.
- **watch** — A topology (the name may change before 1.0): a ratchet whose next climb starts when enough reviewed
  captures are waiting, within the spend window. See
  [ratchet](topologies.md#ratchet-a-sequence-of-climbs). Status: planned.
- **release check** (`release-check`) — Whether a climb's winner may be released, read from the
  arm-level late outcomes of its lineage; a reverted arm or a late reward below the bar beyond
  the noise blocks it until a person clears it. Status: proved offline.
- **episode** — A case built from a system's own records, with field roles (`expected`,
  `outcome_kind`, `origin`), scored by code. See
  [building a case set](../guides/case-set-from-records.md). Status: run live. Its
  input files (the role `files`, staged into the cell's folder) and the `file` rules that
  read what the run wrote (whole, or one markdown `section` of it) ran live in the
  finish-the-work climbs of [pre-flight 1](../notes/preflight-1.md).
  Files staged under `output/` for the run to update in place (the role `existing_files`)
  ran live in the base runs of [keep existing files](../../examples/keep_existing_files/README.md).
- **upstream climb** — A climb whose surface is the harness's own source or template at a
  pinned upstream commit (`examples/finish_the_work/hermes-upstream.yaml`,
  `openclaw-upstream-v2.yaml`), so a confirmed winner can be offered to the harness's
  maintainers as a pull request (the [upstream-pr](../../.claude/skills/upstream-pr/SKILL.md)
  skill). Status: run live (one draft pull request, [pre-flight 1](../notes/preflight-1.md)).
- **environment** (`benchmark: env_spec`) — A task set and its code scorer written to a
  public environment spec and installed as a package. The `env_spec` benchmark bridges one
  that hands a target one prompt and scores one reply; one that drives the agent itself is
  refused. The name may change before 1.0. See
  [bundled adapters](../reference/adapters.md#env_spec-benchmark).
  Status: proved offline (against a stub of the spec).
- **solved at** (`benchmark_options.solved_at`) — The total reward of an environment's scoring
  at or above which its task counts as solved (the criterion `task`).
  Status: proved offline (against a stub of the spec).
- **replay** — Recomputing a recorded climb's decisions from its run directory, at no spend.
  See [replaying a climb](../guides/replay.md). Status: run on live records.
- **priors** — What the climbs under one folder tried, kept and lost.
  Status: run on live records. With `Climb.priors`, the proposer's working
  copy holds `feedback/priors.md`: only the other climbs in the same runs folder on the same
  base hash, and only the arms they kept. Status: proved offline.
- **capture** — Chosen cells of a recorded climb written as trace lines (`origin:
  recorded`, with their source run and failed criteria), for a person to review and
  `import-traces` to freeze into the next climb's case set. Status: proved offline.
- **issues as cases** (`import-issues`, `services/issues.py`) — A public repository's issues
  written as trace lines (`origin: recorded`, `source: github_issue`), chosen by a person's
  picks or a filter, for a person to complete with an expected answer, or written as failures
  a `fact` rule scores (`--fact`); then `import-traces`. Read only on GitHub. See
  [building a case set](../guides/case-set-from-records.md#issues-as-cases).
  Status: proved offline (one real read of a public repository).
- **improvement trajectory** — The path a harness takes under the loop, described by ten
  dimensions (target, axis, mode, route, steering, topology, level, signal source, scorer
  class, proposer); a class of them takes the status of its weakest part. See
  [trajectories](trajectories.md). Status: proved offline (its grid probed on fakes); each
  class carries its own.
- **ratchet** — A sequence of climbs in which the case set only grows (reviewed captures in,
  nothing out but by quarantine) and each winner is the next base. See
  [topologies](topologies.md#ratchet-a-sequence-of-climbs).
  Status: by hand, proved offline by parts (each step's command has its own tests); as one
  command, planned.
- **arms race** (`ArmsRace`, `core/arms_race.py`; `steering/arms_race.py`) — A red climb and a
  blue climb a cycle, each freezing what the other produced: attacks that got through on
  every trial join the attack set (capture, then import-traces), and each blue winner is the
  next harness. Ends when a red leg finds nothing new within its budget, a blue leg keeps
  nothing, a leg stops or fails, or after `max_cycles` (`ArmsRaceEndKind`). Its own declaration
  and command (`auto-hillclimb arms-race`). See
  [routes](routes.md#the-arms-race). Status: proved offline.
- **leg** (`Leg`, `ArmsRaceLegRecord`) — One climb of an arms race: `<race>-c<cycle>-red` or
  `-blue`, recorded in `legs.jsonl` when it ends. Status: proved offline.

## Operating a climb

- **operator** — Whoever runs the command line: a person, or a coding agent working from a
  shell. Not a party to a climb; the owner and a driver are. With `proposer: operator` it
  writes a climb's arms itself ([when the operator proposes](../guides/proposer.md#when-the-operator-proposes)).
  Status: proved offline.
- **operator skill** (`.claude/skills/<name>/SKILL.md`) — Instructions for the coding agent
  that operates the loop: `climb`, `author-climb`, `operator-propose`, `fix-the-loop`,
  `upstream-pr`. Claude Code loads them; any agent can read them. `tests/docs` parses every
  command a skill shows. Status: proved offline.
- **hand-over** (`Handover`, `core/ports.py`; the `operator` proposer; the name may change
  before 1.0) — An epoch handed to the operator: its working copy is written to
  `operator/epoch-<n>/workcopy/`, the climb waits on a `propose` ask (exit 6), and the
  operator hands the arms in with `propose`. Nothing is charged for it. Status: proved offline.
- **status** (`ClimbStatus`, `core/status.py`; `services/status.py`) — Where a climb is, read
  from its run directory alone: its phase, epoch, spend against the cap, open asks, last event
  and the command that moves it on (`auto-hillclimb status`). Status: proved offline.
- **phase** (`ClimbPhase`) — `running`, `waiting` (on a person: open asks), `paused` (running
  it again resumes it) or `ended`. Not stored: `status` derives it from the terminal, the
  lock and the asks. The name may change before 1.0. Status: proved offline.
- **exit code** (`ExitCode`, `api/command.py`) — What a command exits with, one table in
  [the command line](../reference/cli.md#exit-codes). `WAITING` (6): the climb or goal stopped
  waiting on a person (with no terminal, or reported with the release ask open);
  `TIMED_OUT` (7): `status --wait` gave up.
  Status: proved offline.
- **idempotency id** (`--request-id`, the records' `request_id`) — An operator's own id for one call
  of `tell`, `arm`, `outcome` or `decide`: a repeat with the same id writes nothing, says so and
  exits as the first call did, so a retried call is safe. Status: proved
  offline.
- **doctor** (`auto-hillclimb doctor`, `api/doctor.py`) — The read-only check of this machine
  for a target, a benchmark and a proposer: each prerequisite on one line, each failure with
  the command that fixes it. Runs no probe, starts no proposer's program and reads no key's
  value. Status: proved offline (against a
  stand-in machine).
- **target fetch** (`auto-hillclimb target fetch`, `api/target.py`) — A process target exported
  at a pinned ref, with its environment, in the layout its adapter looks for under the cache.
  The default ref is the version the adapter was proved on (`api/targets.py`). Status: proved
  offline (from a local repository; the install steps recorded, not run).
