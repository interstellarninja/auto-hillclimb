# Steering

Steering says who drives the [state machine](state-machine.md): who answers at propose, select
and release, and who stops a climb. Each kind of steering (workflow, interactive, auto) writes the same ledger and keeps the same
[protocol](protocol.md); the budget, the freeze and the record belong to the engine in all of
them. Nothing below `steering/` knows who steers the climb: each kind composes the engine with
services, and the engine is given at most a generic pause hook, a proposer and a sandbox.

| Who answers at | Workflow | Interactive | Auto |
|---|---|---|---|
| which climb next | the declaration | the person | the driver, from declared templates |
| propose | the proposer | the proposer, and the owner's own arm through the same checks | the proposer |
| an epoch's arms run | always | once the owner approved each arm the proposer wrote | always |
| select | the topology's rule | the rule, shown to the owner | the rule |
| release | nobody: it reports | a person, by approving a patch bound to the winner | the driver asks; a person approves |
| stopping | epochs or the cap | the owner (an interrupt, a last epoch), epochs or the cap | the driver, the goal's budget or steps, a halt |
| status | run live | proved offline, with a scripted or a model owner | proved offline, with a scripted or a model driver |

## Run modes

Steering says who steers the climb; the **mode** (`Climb.mode`) says how the target agent is
exercised in each cell. They are two dimensions of a climb, and their value names overlap:

| Dimension | Declared as | Says | Values |
|---|---|---|---|
| **mode** | `mode` in the climb | how the target agent is exercised in each cell | `workflow`, `interactive`, `auto` |
| **steering** | the command that runs the climb | who drives the state machine | workflow, interactive, auto |

Any steering can run any mode. A climb in `interactive` mode can be steered by workflow code;
a climb in `workflow` mode can be steered by a person.

| Mode | The target agent | Status |
|---|---|---|
| `workflow` | does one task, start to finish (the default; every climb before modes) | run live (hermes, pi, openclaw) |
| `interactive` | talks with a simulated user over several turns | proved offline |
| `auto` | runs its own recursive tool-calling loop, or runs as a recursive language model | proved offline |

A target names the modes it runs (`ModeCapable`, [ports](../reference/ports.md)); one that
does not runs `workflow` only. A climb in a mode its target does not run is refused at
declare, before anything is written or spent: "target <t> does not run mode <m>: it runs
<list>" (`core/modes.py`, `refuse_mode`). A target that says it runs `interactive` and has no
`converse` is refused there too. Every model call a mode adds (a simulated user's turns, the
nested calls of a loop) goes through the one spend choke point (`engine/runner.py`), with its
own usage rows and cost, counted against the cap; a recorded call is never made again. `mode`
is left out of the fingerprint at `workflow`, so every run directory written before it
resumes and replays as before.

### Interactive mode

Each cell is a conversation. The engine builds the climb's simulated user for the cell and
hands it to the target (`Conversing.converse`); the target asks it for the opening, puts its
agent's questions and approvals to it, and after each of the agent's turns asks it to follow
up, until the user ends the conversation.

```
engine ── MeteredUser(simulator) ──▶ target.converse
              │  prices each reply,        │ opening ─▶ agent turn ─┬─ question ─▶ user answers
              │  charges it to the cell,   │                        ├─ approval ─▶ user decides
              │  records user-calls.jsonl  │                        └─ end ──────▶ user follows up
              ▼                            │                                       or ends it
         cases.jsonl: user_cost_usd        └─ trace: user, ask, approval_request, approval, ...
```

The simulated user is declared in the climb (`user`, `user_options`):

| `user` | Plays | Needs from each case | Costs |
|---|---|---|---|
| `golden` (the default) | the case user's script: an opening, answers, approvals, follow-ups, in order | a `user` script | nothing |
| `agent` (the AI user) | a model playing the case's persona toward its goal; it ends the conversation when the goal is met, at its turn cap, or on its stop token | a `persona` | its tokens, role `user`, charged to the cell |

A case the declared user cannot play refuses the climb at declare. What the user says is
written in the case user's records, so the [interaction facts](vocabulary.md#cases-cells-and-scores)
and the `thread_suite` scores read the same as in mode workflow: the thread suite climbed in
interactive mode with the golden user writes the same cells and ledger as in workflow mode.
The user's calls go through the one choke point ([spend](spend.md#the-simulated-users-calls)).

| Target | golden user | AI user |
|---|---|---|
| `fake` | proved offline | proved offline (a fake model client) |
| `hermes` (on the host) | proved offline (a stand-in driver; the real hermes probed with a fake key) | proved offline (the same channel; never run with a model) |
| `pi` | proved offline (a stand-in pi; the real pi probed with a fake key, its resume included), follow-ups only | proved offline (the same channel; never run with a model) |
| `openclaw` | proved offline (a stand-in launcher; the real openclaw probed with a fake key), follow-ups only: each is one more `agent exec` turn given the conversation so far, since `agent exec` cannot resume a session; no question or approval reaches the user | proved offline (the same turns; never run with a model) |
| `hermes` in a container, `fake_graph`, `rlm` | no | no |

hermes asks the user over its driver's stdin and stdout: its `clarify` tool's questions, its
gate's approvals, and a follow-up after each turn, run as the next turn with the conversation so
far ([bundled adapters](../reference/adapters.md#hermes-target)). pi plays a conversation as
one process per turn: each follow-up resumes the session the earlier turns left in the same
throwaway root (`--continue`). With extensions off pi has no question or approval callback, so
a question the agent writes ends its turn and the user's answer is the follow-up
([bundled adapters](../reference/adapters.md#pi-target)). openclaw plays a conversation as one
`agent exec` turn per process too, but `agent exec` cannot resume a session, so each follow-up
is one more turn given the conversation so far in its message; it has no question or approval
callback either, so the user only follows up
([bundled adapters](../reference/adapters.md#openclaw-target)). A question and approval
channel on pi and openclaw, and interactive on hermes in a container, are planned.

### Mode auto: the tool loop and the recursive language model

In mode `auto` the target agent decides its next action itself, calling tools and models
again and again (and possibly sub-agents) until it says it is done or a cap stops it, with no
person and no script between steps. Two shapes are bundled:

- **tool loop**: the harness's own loop. The `fake` target runs a scripted recursive one
  (`examples/auto_mode/`); `hermes` runs its own, as one agent at depth 1 (delegation stays
  off), and so do `pi` (it has no sub-agent; extensions stay off) and `openclaw` (one
  `agent exec` turn; no tool that starts another agent may be allowed).
- **RLM** (recursive language model): the long context is a variable of a Python REPL, never
  the model's prompt; the root model writes code over it and calls a sub-model on slices of it
  (the `rlm` target, [the RLM note](../notes/rlm.md), `examples/rlm/`).

A target that runs its loop through the choke point (`LoopRunner`) makes each model call a
**nested call** (`NestedCalls`): reserved inside the cell's ceiling before it starts, checked
against the loop caps (`budget.max_depth`, `max_fan_out`, `max_steps`), settled after, and
recorded with its parent and depth in `nested/<arm>/<case>/<t>.jsonl`
([spend](spend.md#nested-calls-in-a-cell)). A call a cap would refuse is never started; the
run ends with what it has and is scored on it. A target whose loop runs inside its own process
(hermes, pi, openclaw) is metered as one cell, as in `workflow`, and watched against the ceiling.

What the climb measures, as stock facts any threshold, `binds` or lever reads: the
**loop facts** (`depth`, `fan_out`, `nested_calls`, `nested_cost_usd`, `stopped_at_cap`), the
trajectory facts (`steps`, `repeated_tool_calls`, `tool_errors`, `tool_errors_unrecovered`,
`errors_dropped`, `claimed_done_after_error`, `model_calls`, `repeated_tool_results`,
`announced_then_stopped`) and the recovery fact `recovered_from_tool_error` (`tool_errors`,
once a recovery fact only, is now reported for every trace). Declare `cell_ceiling_usd` on an `auto` climb: without it a
cell's ceiling is its reservation, the largest cost measured so far, so a loop cut short early
leaves the next cells less room.

| Target | Tool loop | RLM |
|---|---|---|
| `fake` | proved offline (scripted, every call nested) | no |
| `hermes` | proved offline (depth 1, against a stand-in driver; metered as one cell) | no |
| `rlm` | no | proved offline (scripted model, the real REPL; not run live) |
| `pi` | proved offline (depth 1, against a stand-in pi; metered as one cell; the real pi probed with a fake key) | no |
| `openclaw` | proved offline (depth 1, against a stand-in launcher; metered as one cell; the real openclaw probed with a fake key) | no |
| `fake_graph` | no (`workflow` only) | no |

## Workflow

Code drives. The climb is a declared run: a fixed number of epochs, a fixed topology, a spend
cap. The engine calls the proposer once per epoch, resumes where it stopped and ends with a
report. Nothing is released. `run --review`, `--refuse` and `--last-epoch` let the owner take
part in an epoch by hand ([the command line](../reference/cli.md#auto-hillclimb-run)).

## Interactive

A person drives, with an agent at the command line (`auto-hillclimb interactive`, `asks`,
`decide`, `tell`, `arm`, `try`, `approve`, `redirect`). The guide walks one session:
[interactive steering](../guides/interactive.md).

```
interactive ─▶ machine ─┬─ terminal ───────────────────────────▶ release ask (person only)
     ▲                  └─ pause (one hook before each cell and proposer call)
     │                       ├─ review: epoch n's arms are built, none has run ─▶ one batch
     │                       ├─ interrupt: a message said stop; cells in flight finished
     │                       └─ boundary: enqueued messages wait ─▶ admitted, walk again
     └── decide / tell / arm, then interactive again: the walk is a replay
```

### The interaction patterns

| Id | Pattern | How |
|---|---|---|
| I-1 | Asked and answered: did this change help? | `try <climb.yaml> --arm DIR`: one epoch with the owner's arm and no proposer, on the declared base, cases and scorer |
| I-2 | The owner's arm joins the race | `arm <run_dir> DIR`: in slot `o1` of the next epoch with no proposal recorded; the engine diffs it, `check_arm` and the target's own check apply, it runs the same cells and is selected by the same rule. It is put in place after the proposer returns, so the proposer never sees it, and the owner is shown no held-out result to write it from |
| I-3 | A decision batch | each epoch pauses before any of its cells runs, with one ask per arm the proposer wrote; `decide ASK=approve` or `ASK=refuse:REASON`. A refusal is the arm's ledger row (`refused` at `check`) |
| I-4 | Redirect between epochs | the surface, cases, scorer and cap of a running climb never change. `redirect --id NEW` queues the climb's end after the epoch in progress; after the terminal it writes a child declaration on a copy of the winner's files, which the owner edits and runs as a new climb ([ratchet](topologies.md#ratchet-a-sequence-of-climbs) style) |
| I-5 | Approve to release | at a `reported` terminal whose winner the held-out set confirmed and the [release check](../guides/late-outcomes-and-traces.md#arm-outcomes-and-release) clears, one `release` ask bound to the winner's fingerprint and patch. Once a person approves it, `release` writes `release/<arm>.patch` (`approve`, its old name, still runs); applying it is the person's act |

### Asks and decisions

- **One batch per pause.** A review pause ends with one batch in `asks.jsonl`: the arms of one
  epoch. The climb cannot pass the epoch until every arm in it is answered, so a second batch
  is never open beside it. An interrupt or `--max-cells` pause leaves whatever batch was open.
- **Bound to what was shown.** Each ask carries a hash of what it showed (for a review, the
  arm's id, fingerprint and diff; for a release, the winner's fingerprint and the patch).
  A decision whose ask no longer hashes the same is refused, and the run asks again.
- **Exactly once.** The first decision for an ask is the one that counts; a second is a no-op.
- **Expiry.** With `--ask-ttl`, an ask still unanswered past its time is recorded `expired`
  by the loop, once: a review refuses the arm, a release is not approved.
- **Fixed templates.** Every summary shown is made by a template from recorded facts (ids,
  paths, line counts, fingerprints), never from a model's words; the proposer's manifest is
  not quoted, the diff is the thing to read.

### Messages while a climb runs

| Policy | What happens |
|---|---|
| enqueue (default) | the message is admitted at the next epoch boundary, before the next proposer call. A running climb pauses there, admits it and walks again in the same process; a note goes to the proposer's working copy as `owner/notes.md`, an arm to the epoch's slot `o1`, a last epoch ends the climb after it |
| interrupt | the pause hook stops every new cell and proposer call; the cells in flight finish and are recorded, then the climb pauses. The message is admitted when the climb is next run |
| reject | a message that names what the climb froze (surface, cases, quarantine, scorer, reward, cap, epochs, thresholds, goal, scenario, topology, target, proposer) or that no directive covers is rejected and recorded, with the reason. Change those in a child climb ([redirect](#the-interaction-patterns)) |

A started cell is never altered: there is no rollback and no steer inside a cell, because
every arm must run the same case the same way. A last epoch is never later than declared and
never before the epoch in progress, so every arm an epoch built still gets its row.

### A run is a replay

Every answer, message and admission is a record in the run directory
([the run directory](../reference/run-directory.md#asksjsonl)). Each run recomputes the
owner's refusals, last epoch, notes and arms from them, so an answer is never asked for again
and a message takes effect at the epoch fixed when it was admitted. A climb paused for review
and resumed after the answers writes the same ledger as one run straight through with the same
answers already on disk (`tests/steering/test_interactive.py`, `TestReplay`).

### A simulated owner

So the steering can be run and tested unattended, a simulated owner can sit in the person's seat
(`interactive --owner NAME:ARG`; `scripted:<script.yaml>` is bundled). It is held to the
rules a simulated user is held to in an evaluation:

- **An instruction**: a persona, rules (the answer per ask kind and arm), and a hidden goal
  with one valid end state (how the climb ends, with which winner), read by nothing but the
  final check (`goal met`).
- **A stop signal**: it says when it has nothing more to do.
- **It sees what a person would see**: the climb's progress, the asks it may answer with their
  fixed-template summaries, and their diffs (`OwnerView`). Never a score, a held-out case or
  result, or the proposer's working copy.
- **The same path**: every answer, message, arm, try and redirect goes through the functions
  the commands call, into the same record, marked `by: simulated:<name>`; a person's are
  `by: person`, an expiry's `by: loop`. `asks --log` shows which is which.
- **Audited**: an answer to an ask it was not shown, to an ask only a person may answer, a
  refusal with no reason, or an answer that breaks the first rule of its own instruction for
  that ask is written to `invalid-answers.jsonl` and is not a decision; the ask stays open.

**What a simulated owner may answer.** Reviews of an epoch's arms (`review_arms`), messages
(enqueue, interrupt; a rejected one is recorded as for a person), its own arm, a `try`, and a
redirect. **What it may not.** The release and anything public (a push, a pull request, a
post): those asks are `person_only`. A simulated owner is never shown one; a decision on one
`by` anything but `person` is refused; and `release` writes a patch only on a person's
approval. A `hold` ask a kind of steering raises for anything public is `person_only` the same way. So an
unattended run ends at the terminal with the release ask open for a person.

A simulator that calls a model (`agent`, [adapters](../reference/adapters.md#agent-owner)) is
held to all of this. Each of its turns after the start is reserved against the climb's cap and
settled through `engine/runner.py` (`owner_call`), and recorded in `owner-calls.jsonl` with
the hash of the view it was shown: a resumed climb that shows the same view is given the
recorded turn and makes no call ([spend](spend.md#the-simulated-owners-calls)). No key of its
declaration lets it answer an ask only a person may answer. Proved offline with a fake model
client.

## Auto

An agent drives (`auto <goal.yaml> --driver NAME:ARG`). Given a goal, a budget and the climb
templates a person declared, a driver chooses each climb, reads the results and chooses the
next, and hands a person the decisions only a person makes. It is the workflow engine with
the driver in the seat a declaration would fill: every climb it starts is an ordinary climb,
with its baseline, noise reading, freeze, cap and record. The guide walks one goal:
[auto steering](../guides/auto.md).

```
auto ─▶ driver call (reserved at the choke point) ─▶ one step, judged by the steering
  ▲        ├─ climb: a template + allowed overrides ─▶ an ordinary climb ─▶ its terminal ─┐
  │        ├─ hold: issue_pick | public | release ─▶ person-only ask ─▶ pause (A-3)     │
  │        └─ stop ─▶ end.json                                                           │
  └──────── the driver is shown the result and the answers (A-1) ◀──────────────────────┘
```

### The interaction patterns

| Id | Pattern | How |
|---|---|---|
| A-1 | Delegated goal: the driver runs climbs until the goal or the budget | `run_auto` (`steering/auto.py`) asks the driver for one step at a time, runs each climb it starts to its terminal, and shows it the result. A step with `source_climb` starts from that climb's incumbent's files ([ratchet](topologies.md#ratchet-a-sequence-of-climbs) style); with the `case_ids` override too it is a widen step: a climb narrowed by `case_ids` hands its winner (else its promoted leader) to a climb on every case or a strict superset of them ([`widen`](../reference/cli.md#auto-hillclimb-widen)). The goal ends when the driver stops, the budget cannot cover the next driver call, or `max_steps` answers were given |
| A-2 | Fan-out: one sub-agent per arm | no code of auto steering's own: the driver sets `arms_per_epoch`, the proposer fills an epoch's slots (by sub-agents if it is built that way), and the cells run in parallel up to `budget.concurrency` |
| A-3 | Escalate at a hold | a `hold` step writes a person-only ask and the goal pauses until a person answers it; the driver is then shown the answer. `release` is the climb's own `release` ask (`decide`, then `release` writes the patch); `issue_pick` and `public` are `hold` asks in the goal's folder |

### What the driver cannot do

Held by the steering, not by the driver's good behaviour; each has a test in
`tests/steering/test_auto.py` (`TestTheDriverCannot`):

- **Raise a budget.** The climbs' declared caps and the driver's own calls add up to at most
  the goal's `cap_usd`; each climb keeps its template's cap; a changed goal is refused on
  resume.
- **Touch the evaluation.** Only `topology`, `arms_per_epoch`, `max_epochs` and
  `proposer_options` may differ from a template. The benchmark and its options, the
  quarantine, the reward, the thresholds, the held-out split and the verifier are the
  template's; the cases too, but in a widen step, which may only run an earlier climb's
  winner on every case or more cases than it ran (`TestWidenStep`); a changed template is
  refused on resume.
- **Skip a baseline.** A template must measure the noise reading (`repeat`) and run a control
  unless it is a line; the steering sets the control from the topology.
- **Pass a hold.** Every hold is a person-only ask: a simulated owner's answer is refused, and
  the driver has no step that answers one.
- **Start while halted, or past the spend window.** The runs folder's halt flag is read before
  every driver call and every climb, new or resumed; the window before a climb is declared;
  `run_climb` takes the one-climb-per-target lock.
- **Schedule.** Nothing in auto steering starts a goal or a climb later. A trigger outside runs
  `auto` again, and the halt flag outranks it.
- **Read the held-out set.** The driver's view holds each climb's search-stage summary, never
  a held-out score or case, never a terminal's text.

Which climb fields a driver may decide alone was an open decision in the design record
(scenario and topology only, also the surface, also the benchmark). Built: the topology and
the epoch's shape, the proposer's options, a base from an earlier climb's incumbent, and, in a
widen step only, more cases than that climb ran; not the scenario, the surface's declaration or
the benchmark.

### A run is a replay

Every driver answer is a line of `drive.jsonl` with the steering's verdict, written once; a
recorded step is never asked for again, and the climb in flight resumes from its ledger. An
interrupted goal and an uninterrupted one with the same driver write the same `drive.jsonl`
and ledgers (`TestReplay`). A driver call in flight when a process died is charged its
reservation and asked again.

### Driver spend

A driver call is reserved and settled through `engine/runner.py` (`drive_call`, key
`[driver, step-<n>, 0]`) against what the goal's budget leaves after the climbs' caps:
`driver_estimate_usd` before one is measured, then the largest measured. A driver that cannot
be covered is not called, and the goal ends `budget`. Built and tested with a fake driver that
reports a cost; the bundled `scripted` driver costs nothing. The `agent` driver calls a
model for each step and reports its usage (role `driver`); it can ask at a hold, never answer
one ([adapters](../reference/adapters.md#agent-driver)). Proved offline with a fake model
client.
