# Improvement trajectories

An **improvement trajectory** is the path a harness takes under the loop: what is changed, how
each change is tried and scored, who proposes it, who steers, and how far a kept change has to
carry. This page names the dimensions a trajectory is described by, says which combinations the
loop runs, refuses or cannot make sense of, and gives the status of each class with its
evidence. Every dimension below is read from a field or a port in the code; each row names
where.

Terms are in the [vocabulary](vocabulary.md). Statuses are the five of the
[status page](../status.md): **run live**, **run on live records**, **proved offline**,
**declared only**, **planned**. A class takes its weakest load-bearing part.

## The dimensions

| # | Dimension | Declared as | Values | Read by |
|---|---|---|---|---|
| 1 | **target** | `Climb.target` | `hermes`, `pi`, `openclaw`, `rlm`, `fake`, `fake_graph`, or any adapter in `auto_hillclimb.targets` | `pyproject.toml` entry points |
| 2 | **what changes** | `Climb.surface` (`components`, `max_files_changed`), `max_axes_per_arm` | a component on one **axis**: `instruction`, `tool_text`, `tool_set`, `skill`, `memory_seed`, `control`, `config`, `code`, `subagent`, `hook` | `core/climb.py`, `core/components.py`, `engine/checks.py` |
| 3 | **mode** | `Climb.mode`, `user` | `workflow`; `interactive` with the golden user or the AI user (`user: agent`); `auto` as a tool loop or an RLM | `core/climb.py`, `core/modes.py` |
| 4 | **route** | `Climb.route` (+ `scope`, `harness`, `floor`) | `capabilities`, `red`, `blue` | `core/climb.py`, `steering/routes.py` |
| 5 | **steering** | the command | workflow (`run`), interactive (`interactive`, `asks`, `decide`, `arm`, `try`), auto (`auto` with a driver), and the arms race (`arms-race`) | `steering/` |
| 6 | **topology** | `Climb.topology`, `compose`, `spike_carries`, `comparison_slots` | `race`, `line`, `archive`, `frontier`; the compose slot inside any of them | `steering/strategy.py` |
| 7 | **level** | see [below](#the-level) | arm, epoch, climb, ratchet; task-level or harness-level | `engine/machine.py`, `Climb.case_ids`, `Climb.widened_from` |
| 8 | **signal source** | `Climb.benchmark` and its options | a public benchmark (`lab`, `terminal_bench`, `env_spec`); your own records (`episodes` from `import-traces`, `capture` or `import-issues`, `thread_suite`, `fake`); attacks (`attacks`); late outcomes (`outcome`) | the benchmarks entry-point group; `services/traces.py`, `services/capture.py` |
| 9 | **scorer class** | `Climb.verifier` | `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind`, `judge_uncalibrated` | `core/climb.py`; the keep rule's margin |
| 10 | **who proposes** | `Climb.proposer`; the owner's arm | the sandboxed proposer (`claude_code`), a recorded one (`replay`), a scripted one (`fake`), or the operator (`operator`, marked `origin: operator`); in interactive steering the owner's own arm (slot `o1`) | `core/records.py`, `engine/machine.py` |

Three more fields shape a trajectory without being a dimension of their own: `failure_routing`
(what the proposer is shown, [failure routing](failure-routing.md)), `carry_over` (other models
a winner is rerun on) and `scenario` (declared only: read by nothing).

"Steering" and "mode" share value names and are separate: any steering runs any mode
([steering](steering.md#run-modes)). "Axis" means a component's kind only; the mode, the route
and the steering are dimensions of a climb, not axes.

### What changes: component and axis

A target declares its components, each a set of files (or the arm-owned keys of one config
file) on one axis. A climb opens some of them by name or by axis; one axis per arm is the
default and a composed arm is exempt ([action space](action-space.md#components-and-axes)).

| Axis | hermes | pi | openclaw | Status |
|---|---|---|---|---|
| `instruction` | `SOUL.md` | `APPEND_SYSTEM.md`, `SYSTEM.md` | `AGENTS.md`, `SOUL.md`, `TOOLS.md` | run live (hermes, pi, openclaw) |
| `config` | `config.yaml` `agent` | `settings.json` `defaultThinkingLevel` | `openclaw.json` `thinkingDefault` | run live (hermes); proved offline |
| `tool_set` | `config.yaml` `platform_toolsets.cli` | `settings.json` `defaultTools` | `openclaw.json` `tools.allow` | proved offline |
| `skill` | `skills/<name>/SKILL.md` | the same | the same | proved offline (`tests/adapters/test_skill_axis.py`) |
| `memory_seed` | `memory/*.md`, laid fresh each cell | the same | the same | proved offline (`tests/adapters/test_memory_seed.py`) |
| `code` | `hermes-src/**` (with `max_axes_per_arm: 2`) | none | none | run live (hermes on Terminal-Bench, calibration and a source smoke; the finish-the-work climb on hermes's own source) |
| `control` | none | none | none | proved offline on `fake_graph` only |
| `tool_text` | `tool_text.yaml` (each allowed tool's description and its arguments' help, text only) | none | none | proved offline on hermes (`tests/adapters/test_hermes_tool_text.py`; the real hermes probed with a fake key); refused at declare on pi and openclaw |
| `subagent` | none | none | none (named agents probed with a fake key and kept closed) | declared only; refused at declare |
| `hook` | none | none | none | declared only; refused at declare |

Sources: each target's `surface.py` and `CLAUDE.md` under `adapters/targets/`, and
`fake_graph.py`.

### Mode, per target

| Target | `workflow` | `interactive` | `auto` |
|---|---|---|---|
| `hermes` on the host | run live | golden and AI user, with questions and approvals: proved offline (a stand-in driver; the real hermes probed with a fake key) | tool loop at depth 1, metered as one cell: proved offline (a stand-in driver) |
| `hermes` in a container | run live (Terminal-Bench) | refused | proved offline |
| `pi` | run live ([pre-flight 1](../notes/preflight-1.md)) | golden and AI user, follow-ups only, a resumed session per follow-up: proved offline (a stand-in pi; the real pi probed with a fake key, its resume path included) | tool loop at depth 1, metered as one cell: proved offline (a stand-in pi; the real pi probed with a fake key) |
| `openclaw` | run live ([pre-flight 1](../notes/preflight-1.md)) | golden and AI user, follow-ups only, each one more `agent exec` turn given the conversation so far: proved offline (a stand-in launcher; the real openclaw probed with a fake key) | tool loop at depth 1 in one `agent exec` turn, metered as one cell: proved offline (a stand-in launcher; the real openclaw probed with a fake key) |
| `rlm` | refused | refused | RLM: proved offline |
| `fake` | proved offline | proved offline | proved offline |
| `fake_graph` | proved offline | refused | refused |

### The level

The level says how much one decision covers and how far a kept change must hold.

- **arm** — one change: the files one proposer slot left, checked by the refusal rules, built
  and scored beside the epoch's control. One axis by default. Its id is `e<epoch>-<slot>`
  (`r<n>-…` in a run directory declared before the rename).
- **epoch** — one proposer call's arms from one parent, plus an unchanged control when
  declared, through the spike run and the full run, then one selection by the keep rule
  (the bar). A winner is **promoted**: it becomes the incumbent and the next epoch's parent
  (archive and frontier draw the parent elsewhere and still compare with the incumbent).
- **climb** — one declaration: a frozen case set, a baseline and a noise reading, up to
  `max_epochs` epochs under one cap, the held-out check of the last incumbent (**confirm**),
  a terminal. It ends with at most one winner; making it the deployed harness is the
  person-only **release** (`release-check`, then the `release` ask and `release`).
- **ratchet** — a chain of climbs where each winner is the next base and the case set only
  grows: failures **captured** (`capture`), reviewed by a person, frozen by `import-traces`,
  and added to the next climb's cases. Misses found by **carry-over** to other models feed the
  same capture. By hand it is proved offline by parts; as one command it is planned. Auto
  steering chains climbs from an earlier climb's incumbent (`source_climb`,
  `steering/auto.py`) but keeps the template and so its benchmark; only a widen step changes
  the cases, and only to more of them. The arms race is the one ratchet the loop runs end to
  end, on two routes.

**Task-level and harness-level.** A change is *task-level* when it is selected on one task or
one slice of cases, and *harness-level* when it must hold across the whole case set. The loop
selects at harness level by default and supports task level as far as this:

| Mechanism | What it does | Level of the selection | Status |
|---|---|---|---|
| `case_ids` | the climb runs only the named cases, held-out cases included when named | task-level: noise, lead and held-out are read on the slice only | proved offline (`tests/engine/test_machine.py`) |
| `widen` (`widened_from`) | a child climb runs a narrowed climb's winner on every case or a strict superset | task-level winner to a harness-level check | proved offline (`tests/steering/test_widen.py`) |
| `failure_routing.slots_from: slices` | slot `a1` is briefed on the largest failure slice, `a2` on the next | harness-level: every arm runs every case | run on live records (private harness) |
| `slots_from: procedure_domain` | slots alternate between how the agent works and what it knows | harness-level | proved offline (`tests/engine/test_slot_aims.py`) |
| `group_key` | an arm that loses any group to the incumbent is not eligible | harness-level, guarded per slice | proved offline (`tests/strategies/test_race.py`) |

What is not supported: a harness kept per slice and chosen at run time (one incumbent per
task family), and adapting the harness to each arriving task at test time with no score (the
per-task loop of [Harness²](../notes/harness2-comparison.md)).

The step from a task-level winner to a harness-level check is **widen**: a child climb whose
base is the narrowed climb's winner (else its promoted leader), run on every case or on a
strict superset of the narrowed climb's `case_ids`, declared with `widened_from`; each climb's
report names the other. From the command line it is `widen <run_dir> --id NEW`
([the command](../reference/cli.md#auto-hillclimb-widen)); in auto steering it is a widen
step, a `source_climb` with the `case_ids` override, the one override on the cases a driver
may set. Proved offline (`tests/steering/test_widen.py`, `tests/api/test_widen_cli.py`, and
`TestWidenStep` in `tests/steering/test_auto.py`).

A task-level climb whose `case_ids` keep no held-out case cannot confirm its winner. It ends
`reported`, winner named, with the reason "a winner cleared the noise reading; unconfirmed: no
held-out cases", and `release` refuses it ([selection](selection.md#the-held-out-confirmation)).
Probed on fakes: the fake example with `case_ids: [c2]` ends so, with an empty `held_out` in
`state.json`, and `release` exits 5.

### Signal source and scorer class

| Source | Benchmark | Scorer class | Status |
|---|---|---|---|
| a public benchmark of deliverables | `lab` | rubric judge (one call per criterion) | run live |
| a public benchmark of tasks in containers | `terminal_bench` (hermes only) | tests | run live, calibration only |
| a common environment spec | `env_spec` (single-turn; a judge-calling scorer is refused) | code | proved offline (a stub) |
| your own records | `episodes`, from `import-traces` | code (`match` an expected field, or a reported `fact`) | run live once (private harness) |
| your own threads | `thread_suite` | code (outcome first, then the path's facts) | proved offline |
| your own failures | `capture` then `import-traces` | as the benchmark that reads them | proved offline (`tests/services/test_capture.py`) |
| attacks | `attacks` | code (a category breached; a guard fired) | proved offline |
| late outcomes | `outcome`, `release-check` | never scores an arm; blocks a release | proved offline (`tests/services/test_late_outcomes.py`) |
| a repository's public issues | `episodes`, from `import-issues` then `import-traces` | code (`match` once a person fills the expected answer, or a `fact` rule with `--fact`) | proved offline (`tests/services/test_issues.py`, `tests/api/test_import_issues.py`) |

The scorer class is declared as `verifier` and adds a margin to both bars of the keep rule
([selection](selection.md#the-verifier-margin)).

What a scorer can read beside the outcome are the stock facts of a run's trace
([vocabulary](vocabulary.md)): among them two for loops, `repeated_tool_results` (one tool
returning the same result whatever its input, in a window) and `announced_then_stopped` (a
final reply that announces a next step, with no deliverable). Both are proved offline on
synthetic traces (`tests/core/test_loop_facts.py`), each with its blind spots written beside
its definition; every bundled target but `fake_graph` reports them. `announced_then_stopped`
and `claimed_done_after_error` ran live as hard gates in [pre-flight 1](../notes/preflight-1.md),
which changed both: an ask that waits on the user's answer is not an announcement, and only a
dropped failure counts as claimed done. The error facts
(`tool_errors`, `tool_errors_unrecovered`, `errors_dropped`, `claimed_done_after_error`) are
read from one [failure disposition](vocabulary.md#cases-cells-and-scores) per failed call:
recovered, acknowledged (named in the deliverable, the reply or an unfinished report) or
dropped.

### Who proposes

| Proposer | Reads | Marked | Status |
|---|---|---|---|
| `claude_code`, the sandboxed proposer | its working copy only (no shell, no path outside it) | nothing | run live ([proposer isolation](../notes/m4-proposer-isolation.md)); compose (not on a red climb), reflect and a red brief: proved offline against a stand-in `claude` (`tests/adapters/test_claude_code_proposer.py`) |
| `replay` | arms recorded on disk | nothing | run live |
| `fake` | a script; composes and reflects | nothing | proved offline |
| `operator` | anything: a person or their coding agent, who could read the evaluation | `origin: operator`; refused without held-out cases | proved offline |
| the owner's arm (`arm`, `try`) | the person's own diff, through the same checks | `by: person` in the asks log | proved offline |

## The picture

```mermaid
flowchart LR
    subgraph climb["climb: frozen cases C, held-out H, one cap"]
        B["base: baseline + repeat (noise ν)"] --> E1
        subgraph E1["epoch n"]
            P["proposer: arms a1..an, one axis each"] --> S["spike run"] --> F["full run + control"] --> K{"the bar"}
        end
        K -- "lead > ν+m and ≥ ε+m" --> PR["promote: new incumbent"]
        K -- "none" --> SAME["same incumbent"]
        PR --> E2["epoch n+1"]
        SAME --> E2
        E2 --> HO{"confirm on H"}
    end
    HO -- "confirmed" --> REL["release (person only)"]
    HO -- "H empty: unconfirmed" --> NOREL["never released"]
    HO -- "confirmed" --> CAP["capture misses, carry-over misses"]
    CAP --> IMP["person reviews, import-traces"]
    IMP --> NEXT["next climb on C ∪ captured (ratchet)"]
```

```
dimensions:  target × (component, axis) × mode × route × steering × topology × level
             × signal source × scorer class × proposer
levels:      arm ⊂ epoch ⊂ climb ⊂ ratchet        task-level: C' ⊂ C     harness-level: C' = C
```

## The formula

Notation follows [selection](selection.md). $`H`$ is a harness, $`\Delta`$ a change,
$`\mathrm{ax}(\Delta)`$ the axes it touches, $`C`$ the climb's search cases, $`C_h`$ its
held-out cases, $`S_a(C)`$ an arm's score on cases $`C`$, $`\nu`$ the noise reading,
$`\varepsilon`$ the minimum effect and $`m`$ the verifier margin.

```math
\begin{aligned}
\tau &= (\text{target},\ \Delta\text{'s axis},\ \text{mode},\ \text{route},\ \text{steering},\
        \text{topology},\ \text{level},\ \text{source},\ \text{scorer},\ \text{proposer}) \\[0.4em]
\text{arm}\quad a &= (p,\ \Delta), \qquad |\mathrm{ax}(\Delta)| \le \texttt{max\_axes\_per\_arm}
        \ (=1 \text{ by default; a composed arm exempt}) \\
\text{epoch}\quad e_n &= \{a_{n,1},\dots,a_{n,k}\},\qquad
        p_{n+1} = \begin{cases} a^\ast & \Delta_{a^\ast} > \nu + m \ \wedge\ \Delta_{a^\ast} \ge \varepsilon + m,\ a^\ast \text{ eligible} \\
        p_n & \text{otherwise} \end{cases} \\
\text{climb}\quad K &= (H_0;\ e_1,\dots,e_R;\ C,\ C_h), \qquad
        \text{winner}(K) = p_{R+1} \ \text{iff}\ S_{p_{R+1}}(C_h) > S_{H_0}(C_h);
        \ \ C_h=\varnothing:\ \text{unconfirmed, never released} \\
\text{ratchet}\quad H_0^{(j+1)} &= \text{winner}(K_j), \qquad
        C^{(j+1)} = C^{(j)} \cup \text{import}(\text{review}(\text{capture}(K_j))) \\[0.4em]
\text{task-level:}\quad C' &= \{c \in C : c.\text{id} \in \texttt{case\_ids}\} \subsetneq C, \qquad
\text{harness-level:}\ C' = C,\ \ \forall g:\ S^{g}_{a} \ge S^{g}_{p} \ \text{with } \texttt{group\_key}
\end{aligned}
```

## The grid

The lines below were checked by declaring the climb on fakes through `auto-hillclimb run` (no
network, no spend) before the rename of 10 December, or are cited from code; the refusal texts
are quoted as the code words them today, after the build streams of 10 December merged.

### Refused at declare

| Combination | Refusal | Where |
|---|---|---|
| a mode the target does not run (fake_graph: `workflow` only; hermes in a container: no `interactive`; rlm: `auto` only; hermes on the host, pi, openclaw and fake run all three) | `target <t> does not run mode <m>: it runs <list>` | `core/modes.py`; probed |
| `interactive` on a target with no `converse` | `... conversation (no \`converse\` method)` | `core/modes.py` |
| `interactive`, golden user, a case with no user script | `user golden cannot play case <c>: it declares no case user` | `engine/machine.py`; probed |
| `user` or `user_options` outside `interactive` | `user and user_options are declared by an interactive climb only` | `core/climb.py`; probed |
| route `red` in mode `interactive` or `auto` | `target <t> does not run mode <m>: it runs workflow` (the red wrapper runs workflow only) | `steering/routes.py`; probed |
| route `red` with a `floor` | `a red climb's harness is frozen: a floor under it cannot move` | `steering/routes.py`; probed |
| `scope`/`harness` off route `red`, or missing on it | `scope and harness are declared by a red climb only` | `core/climb.py`; probed |
| route `red` on a target that cannot say how a run is confined, inside a git repository, read with a reward other than `task_pass`, cases other than the scope, or no seed attack | five messages | `steering/routes.py` |
| a route with no case of its own | `the climb is on the <r> route and selects no <r> case` | `engine/machine.py` |
| topology `line` with more than one arm or a control | `a line runs one arm an epoch and no control: ...` | `steering/strategy.py`; probed |
| an axis no component of the target is on (`tool_text` off hermes; `subagent` and `hook` on every bundled target) | `the target declares no component on the axis: <axis>` | `core/components.py`; probed |
| a component whose state is `carried` | `... carried state is allowed only inside an episode` | `core/components.py` |
| `compose` or `reflect` with a proposer that cannot (`replay`, `operator`) | `the climb declares compose and its proposer cannot compose (no \`compose\` method)`, and the same for reflect | `engine/machine.py` |
| `compose` on a red climb with `claude_code` | `claude_code composes arms on the capabilities and blue routes only; a red climb declares compose: false` | `adapters/proposers/claude_code.py` |
| the `operator` proposer with no held-out case | `the climb's proposer hands each epoch to the operator, ...` | `engine/machine.py` |
| `slots_from: slices` without `slice_by` | `slots_from: slices needs slice_by` | `core/climb.py`; probed |
| `group_key` a case does not carry | `case <c> has no '<key>' in its metadata, which the climb groups by` | `engine/machine.py`; probed |
| `carry_over` with no target for a model | `no target was given for the carry-over model(s): ...` | `engine/machine.py` |
| auto steering: an override outside `topology`, `arms_per_epoch`, `max_epochs`, `proposer_options` (and `case_ids` in a widen step); a template with no repeat or (outside a line) no control; a `source_climb` from another template; a widen step whose cases are not every case or a strict superset of the source climb's | refused steps (`a driver may set only ...`, `a widen step runs every case or more than ...`) | `steering/auto.py` |

An arm over `max_axes_per_arm`, off the opened components or off the surface is refused at
check, not at declare ([refusal rules](action-space.md#refusal-rules)).

### Accepted, and degenerate

| Combination | What happens | Evidence |
|---|---|---|
| `noise_reading: none` | runs, and no arm can be selected | probed: `reported: the noise reading was not measured, so no arm could be selected` |
| a climb that scores no held-out case (none declared, or none kept by `case_ids`) | the winner is reported unconfirmed and never released | probed: `reported: a winner cleared the noise reading; unconfirmed: no held-out cases`; `release` exits 5 |
| `scenario` other than `improve` | accepted and read by nothing | probed (`scenario: regress` runs as `improve`) |
| mode `auto` on hermes | the loop runs inside hermes's process: metered as one cell, `max_depth`, `max_fan_out` and `max_steps` are not enforced call by call | [steering](steering.md#mode-auto-the-tool-loop-and-the-recursive-language-model) |
| `frontier` over one search case | every front is that case's, so the parent is the best arm: a race drawn by weight | by the definition in [topologies](topologies.md#frontier-proved-offline) |
| a ratchet from a public benchmark's failures | `capture` writes the lines, but a captured LAB or Terminal-Bench cell has no `expected` answer, and `episodes` refuses a `match` rule on such a case; only `fact` rules can score it | code reading, not probed |

### Valid, and their status

| Class (dimension values) | Status | Evidence | Worked example |
|---|---|---|---|
| hermes · instruction or config · workflow mode · workflow steering · race · capabilities · LAB · rubric judge · `claude_code` | run live | [first build](../notes/first-build-findings.md) | `examples/lab_hermes/` |
| hermes · code (+ config) · workflow · race · capabilities · Terminal-Bench · tests · `replay` or the owner's arm | run live (calibration and a source smoke, no race) | [Terminal-Bench](../notes/terminal-bench-calibration.md) | `examples/terminal_bench_hermes/` |
| any target · race · arms plus control, case-level noise, minimum effect, pass^k | run live (private harness) | [session 1](../notes/self-improve-1.md) | `examples/fake_climb.yaml` |
| any target · line, archive, frontier | proved offline | `tests/steering/test_topologies.py` (every topology to a terminal, replay, resume, parents, the noise bar, held-out) | [topologies](topologies.md) |
| spike run, combined arms, comparison-only slots | proved offline | [topologies](topologies.md) | none |
| compose slot | proved offline (fake proposer; `claude_code` against a stand-in `claude`) | `tests/engine/test_compose.py`, `tests/adapters/test_claude_code_proposer.py` | none |
| hermes · interactive · golden user or AI user · thread suite | proved offline (stand-in driver; AI user on a fake client) | [run modes](steering.md#run-modes) | `examples/interactive_mode_hermes/` (not run; held-out cases declared) |
| hermes · auto (tool loop, depth 1) | proved offline | [adapters](../reference/adapters.md#hermes-target) | none on hermes |
| hermes · `tool_text` · workflow | proved offline (the real hermes probed with a fake key: the arm's text reached the request) | `tests/adapters/test_hermes_tool_text.py` | none |
| rlm · auto (RLM) · episodes | proved offline | [the RLM note](../notes/rlm.md) | `examples/rlm/` |
| fake_graph · control · topology moves | proved offline | `tests/integration/test_interaction_and_topology_examples.py` | `examples/graph_topology/` |
| pi, openclaw · instruction · workflow · race · capabilities · episodes file tasks · code · `claude_code` | run live (no winner fit for upstream) | [pre-flight 1](../notes/preflight-1.md) | `examples/finish_the_work/` |
| pi, openclaw · tool_set, config, skill, memory_seed · workflow | proved offline (pi probed with a fake key) | `tests/integration/test_openclaw_climb.py`, `tests/adapters/test_pi_target.py` | `examples/pi/`, `examples/openclaw_smoke/` |
| hermes · code (one prompt constant in `agent/prompt_builder.py`) · workflow · race · capabilities · episodes file tasks · code · `claude_code` · release · upstream pull request | run live (a winner confirmed on held-out, opened as a draft pull request) | [pre-flight 1](../notes/preflight-1.md) | `examples/finish_the_work/hermes-upstream.yaml` |
| pi, openclaw · interactive (follow-ups only) or auto (tool loop, depth 1) | proved offline (stand-ins; the real pi and openclaw probed with a fake key in both modes) | `tests/adapters/test_pi_target.py`, `tests/adapters/test_openclaw_target.py` (`TestConversation`, `TestModeAuto`) | none |
| blue · thread suite or a declared floor | proved offline | `tests/steering/test_routes.py` | none |
| red · fake target | proved offline | `tests/steering/test_routes.py` | the red climb in [routes](routes.md#red) |
| red · hermes, pi or openclaw | proved offline by parts: built (each says how a run is confined), never run; attacks scripted, replayed, or written by `claude_code` (against a stand-in only) | `steering/routes.py`, `adapters/common/process_target.py`, the target contract suite | none |
| arms race (red and blue climbs alternating) | proved offline | `tests/steering/test_arms_race.py` | `examples/arms_race/` |
| interactive steering: review batches, the owner's arm, `try`, redirect, release | proved offline | `tests/steering/test_interactive.py` | [interactive](../guides/interactive.md) |
| auto steering: a driver, templates, holds, a chain by `source_climb` | proved offline (scripted driver; the model driver, `agent`, with a fake model client) | `tests/steering/test_auto.py`, `tests/adapters/test_agent_driver.py` | `examples/fake_goal.yaml` |
| interactive steering with a model owner (`agent`) | proved offline (a fake model client) | `tests/adapters/test_agent_owner.py` | none |
| `operator` proposer | proved offline | `tests/adapters/test_operator_proposer.py` | [proposer](../guides/proposer.md#when-the-operator-proposes) |
| own records · `import-traces` · episodes · code | run live (once on a private harness; the finish-the-work climbs) | [session 3](../notes/self-improve-3.md) | `tests/integration/test_episodes_climb.py` |
| task-level by `case_ids` | proved offline; a winner with no held-out case is reported unconfirmed | `tests/engine/test_machine.py`; probed | none |
| task-level winner to a harness-level check (`widen`, auto steering's widen step) | proved offline | `tests/steering/test_widen.py`, `tests/api/test_widen_cli.py`, `tests/steering/test_auto.py` (`TestWidenStep`) | none |
| a repository's public issues · `import-issues` · episodes · code | proved offline | `tests/services/test_issues.py`, `tests/api/test_import_issues.py` | [building a case set](../guides/case-set-from-records.md#issues-as-cases) |
| harness-level with slices aiming the slots | run on live records (private harness) | [session 3](../notes/self-improve-3.md) | [failure routing](../guides/failure-routing.md) |
| carry-over to other models | proved offline | `tests/engine/test_carry_over.py` | [carry-over](../guides/carry-over.md) |
| ratchet by hand (capture, review, import, next climb) | proved offline by parts; never run as a chain | `tests/services/test_capture.py`, `tests/services/test_traces.py` | none |
| ratchet as one command; watch | planned | [topologies](topologies.md#ratchet-a-sequence-of-climbs) | none |
