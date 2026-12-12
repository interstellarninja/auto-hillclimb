# auto-hillclimb documentation

The map of the docs. Concepts say what the loop is and the rules it keeps; guides are tasks
with code you can run; the reference lists every key, flag, file and name, checked against
the code by `tests/docs`; notes are dated records. Before 1.0, names and config keys may
change.

## Start here

- **A coding agent asked to run a climb**: [climb hermes](guides/quickstart-hermes.md), every
  step one command with an exit code; the operator's non-negotiables are in the root
  [CLAUDE.md](../CLAUDE.md). [llms.txt](../llms.txt) lists every page in one line.
  The operator skills in `.claude/skills/`: [climb](../.claude/skills/climb/SKILL.md), [author-climb](../.claude/skills/author-climb/SKILL.md), [operator-propose](../.claude/skills/operator-propose/SKILL.md), [fix-the-loop](../.claude/skills/fix-the-loop/SKILL.md), [upstream-pr](../.claude/skills/upstream-pr/SKILL.md).
- **A person trying it**: [your first climb](guides/first-climb.md), offline, then
  [choose a benchmark](guides/choose-a-benchmark.md) and
  [running live safely](guides/running-live.md).
- **An adapter author**: [protocol](concepts/protocol.md), then the
  [target](guides/target-adapter.md) or [benchmark](guides/benchmark-adapter.md) adapter
  guide, then [ports](reference/ports.md) and [entry points](reference/entry-points.md).
- **A reader asking what it found**: [pre-flight 1](notes/preflight-1.md), from hermes's,
  pi's and openclaw's public issues to a draft pull request on hermes, and the
  [finish-the-work example](../examples/finish_the_work/README.md) it ran, and the
  [record of its winning climb](../examples/hermes_preflight_1/README.md) to report and replay.
- **A contributor to the loop**: [AGENTS.md](../AGENTS.md), then the
  [state machine](concepts/state-machine.md), [selection](concepts/selection.md) and
  [replaying a climb](guides/replay.md).

## Status

[Status](status.md): what is built and how far each part is proved, in the five status words
of the [vocabulary](concepts/vocabulary.md).

## Concepts

| Page | What it settles |
|---|---|
| [Vocabulary](concepts/vocabulary.md) | every term, with its type in the code and its status: run live, run on live records, proved offline, declared only or planned |
| [State machine](concepts/state-machine.md) | the states, transitions, terminals, what is written at each step, resume |
| [Steering](concepts/steering.md) | who answers at propose, select and release; run modes; interactive steering's patterns, asks, messages and the simulated owner; auto steering and its widen step |
| [Routes](concepts/routes.md) | bench routes capabilities, red and blue; scores per route, never averaged; the arms race |
| [Topologies](concepts/topologies.md) | the race, line, archive and frontier, and the shapes that are planned |
| [Protocol](concepts/protocol.md) | one epoch as a sequence, the proposer's isolation boundary, the invariants |
| [Action space](concepts/action-space.md) | what a proposer and an arm may change, components and axes, levers, the refusal rules |
| [Selection](concepts/selection.md) | the keep rule as formulas: pass^k, the noise reading, margins, thresholds, the held-out rule |
| [Frozen evaluation](concepts/frozen-evaluation.md) | hashes, quarantine, the held-out leak check, synthetic cases, the grader-content tripwire |
| [Failure routing](concepts/failure-routing.md) | the routes, the signals in order, queues, slices, levers |
| [Improvement trajectories](concepts/trajectories.md) | the dimensions a climb is described by, which combinations run, are refused or degenerate, and each class's status |
| [Paths a climb takes](concepts/paths.md) | every way a climb goes, with what it leaves in the run directory |
| [Spend](concepts/spend.md) | reserve, settle and release; what a crashed cell costs; the cap across resumes |

## Guides

**Run a climb.**

| Page | Task |
|---|---|
| [Your first climb](guides/first-climb.md) | run, read, pause and resume a climb on the fake target |
| [Quickstart: climb hermes](guides/quickstart-hermes.md) | for a coding agent at a shell: rehearse offline, fetch, doctor, declare, run, wait, answer, report |
| [Running live safely](guides/running-live.md) | pricing, caps, keys, confinement, the hermes target's processes |
| [Choose a benchmark](guides/choose-a-benchmark.md) | which bundled benchmark fits, what each costs and needs |
| [Providers and models](guides/providers-and-models.md) | `provider`, prices, keys, `doctor --provider`, the declaration owning the model |

**Extend.**

| Page | Task |
|---|---|
| [Writing a target adapter](guides/target-adapter.md) | put your harness behind the port, with a complete example |
| [Writing a benchmark adapter](guides/benchmark-adapter.md) | a task set and its scorer; the `episodes` benchmark |
| [Writing or swapping a proposer](guides/proposer.md) | the proposer contract; `claude_code`, `replay`, `fake`; [writing a proposer brief](guides/proposer.md#write-a-proposer-brief) |

**Steer and automate.**

| Page | Task |
|---|---|
| [Interactive climbs](guides/interactive.md) | drive a climb with an agent at the command line; a scripted owner for unattended runs |
| [Auto steering](guides/auto.md) | a driver runs climbs toward a goal; holds wait for a person |
| [An arms race](guides/arms-race.md) | running an arms race of red and blue climbs on fakes |

**Around a climb.**

| Page | Task |
|---|---|
| [Building a case set from your records](guides/case-set-from-records.md) | records → episodes → a grouped held-out split → thresholds → a climb |
| [Failure routing and slices](guides/failure-routing.md) | declare routing, read queues and slices, add levers |
| [Carry-over across models](guides/carry-over.md) | run a winner again on other models |
| [Late outcomes and importing traces](guides/late-outcomes-and-traces.md) | what became of a cell; traces as a frozen case set |
| [Replaying a climb](guides/replay.md) | `replay`, `triage`, `priors`, and proving a rule change |

## Reference

| Page | Lists |
|---|---|
| [The climb declaration](reference/config.md) | every config key, its type, default and meaning |
| [The command line](reference/cli.md) | every command and flag, exit codes |
| [JSON output](reference/json-output.md) | the document each read-only command prints with `--json` |
| [The run directory](reference/run-directory.md) | every file and field a climb writes |
| [Ports and protocols](reference/ports.md) | the ports, factories, `run_workflow`, errors |
| [Entry-point groups](reference/entry-points.md) | the seven groups and the names registered |
| [The bundled adapters](reference/adapters.md) | every bundled target, benchmark, proposer, classifier, owner, driver and simulated user: what each needs and reads |
| [Closed vocabularies](reference/vocabularies.md) | statuses, stages, routes, verifier classes, verdicts, events |
| [Renamed names](reference/deprecated-names.md) | every renamed name, its old spelling and whether the old one still reads |

## Notes

Dated records of what live runs and self-improvement sessions found. They describe the loop as
it was on their date; the pages above describe it as it is. Where they say "the private
reference harness", the run was on a harness that is not in this repository.

- [What the first build found](notes/first-build-findings.md)
- [What holds the Claude Code proposer in its working copy](notes/m4-proposer-isolation.md)
- [The hermes iteration-budget calibration](notes/hermes-iteration-budget-calibration.md)
- [The first Terminal-Bench calibration](notes/terminal-bench-calibration.md)
- [Self-improvement session 1](notes/self-improve-1.md): case-level noise, held-out confirmation, inconclusive cells, replay, binds, quarantine, preflight
- [Self-improvement session 2](notes/self-improve-2.md): failure routing, verifier strength, carry-over, late outcomes, traces as cases
- [Self-improvement session 3](notes/self-improve-3.md): episodes, grouped held-out splits, thresholds and goals, slices and levers, priors
- [Self-improvement session 4](notes/self-improve-4.md): eight correctness fixes (base hash, spend in flight, metered classifier, leader), capture, trajectory facts, slots per slice, arm outcomes, a halt and a spend window
- [Self-improvement session 5](notes/self-improve-5.md): one codebase from ten streams: findings on duplication, a conformance suite, extension points, configuration, the two meanings of mode, status words and names
- [Improvement topologies between climbs](notes/persistent-agents-topologies.md): findings on base drift, capture, trajectory facts and climbs on a trigger
- [Benchmarks shortlist](notes/benchmarks-shortlist.md): agent benchmarks in use for climbs: licences, cost per case, scorers, what each needs
- [The pi target](notes/pi-adapter.md): how pi runs one turn, a conversation and its own loop, what is pinned, how it is confined, and the fake-key probe
- [The rlm target](notes/rlm.md): the recursive language model's shape and its sources, its REPL's two walls, and what is proved offline
- [The openclaw target](notes/openclaw-adapter.md): how openclaw runs one turn, a conversation and its own loop, what is pinned, how it is confined, why the subagent axis stays closed, and what a live run must still confirm
- [Pre-flight 1](notes/preflight-1.md): from a harness's issues to an upstream pull request; every live climb, the loop bugs it found, hermes#168647
- [Harness² comparison](notes/harness2-comparison.md): a public loop that improves a harness at test time, set beside this one; what to port
- [Interaction patterns and graph topology](notes/interaction-patterns.md): which patterns code can score from a trace, and topology moves on a workflow graph
- [Architecture, as built](architecture.html): one page, from the loop and its layers to the decisions log, checked against the code by `tests/docs`. It is raw HTML; GitHub shows it as source, so open it in a browser.
- [The design record, draft 2](notes/architecture-draft-2.html): written before the code; kept as history.
