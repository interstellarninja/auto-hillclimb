# auto-hillclimb documentation

The map of the docs. Concepts say what the loop is and the rules it keeps; guides are tasks
with code you can run; the reference lists every key, flag, file and name, checked against
the code by `tests/docs`. Before 1.0, names and config keys may change.

## Reading orders

**Using it on your harness.**
[First climb](guides/first-climb.md) →
[vocabulary](concepts/vocabulary.md) →
[selection](concepts/selection.md) →
[paths a climb takes](concepts/paths.md) →
[running live safely](guides/running-live.md) →
[bundled adapters](guides/bundled-adapters.md) →
[config reference](reference/config.md).

**Writing an adapter.**
[First climb](guides/first-climb.md) →
[protocol](concepts/protocol.md) →
[target adapter](guides/target-adapter.md) or [benchmark adapter](guides/benchmark-adapter.md)
or [proposer](guides/proposer.md) →
[ports](reference/ports.md) →
[entry points](reference/entry-points.md).

**Contributing to the loop.**
[AGENTS.md](../AGENTS.md) →
[state machine](concepts/state-machine.md) →
[protocol](concepts/protocol.md) →
[selection](concepts/selection.md) →
[spend](concepts/spend.md) →
[replaying a climb](guides/replay.md) →
[run directory](reference/run-directory.md).

**A coding agent given this repository.** [AGENTS.md](../AGENTS.md) first (the commands and
the invariants), then [vocabulary](concepts/vocabulary.md), [protocol](concepts/protocol.md)
and the reference page for what you are changing. [llms.txt](../llms.txt) lists every page in
one line each.

## Concepts

| Page | What it settles |
|---|---|
| [Vocabulary](concepts/vocabulary.md) | every term, with its type in the code and whether it is built |
| [State machine](concepts/state-machine.md) | the states, transitions, terminals, what is written at each step, resume |
| [Topologies](concepts/topologies.md) | the race (built) and the shapes that are planned |
| [Protocol](concepts/protocol.md) | one round as a sequence, the proposer's isolation boundary, the invariants |
| [Action space](concepts/action-space.md) | what a proposer and an arm may change, levers, the refusal rules |
| [Selection](concepts/selection.md) | the keep rule as formulas: pass^k, the noise reading, margins, thresholds, the held-out rule |
| [Frozen evaluation](concepts/frozen-evaluation.md) | hashes, quarantine, the held-out leak check, synthetic cases |
| [Failure routing](concepts/failure-routing.md) | the routes, the signals in order, queues, slices, levers |
| [Paths a climb takes](concepts/paths.md) | every way a climb goes, with what it leaves in the run directory |
| [Spend](concepts/spend.md) | reserve, settle and release; what a crashed cell costs; the cap across resumes |

## Guides

| Page | Task |
|---|---|
| [Your first climb](guides/first-climb.md) | run, read, pause and resume a climb on the fake target |
| [Writing a target adapter](guides/target-adapter.md) | put your harness behind the port, with a complete example |
| [Writing a benchmark adapter](guides/benchmark-adapter.md) | a task set and its scorer; the `episodes` benchmark |
| [Building a case set from your records](guides/case-set-from-records.md) | records → episodes → a grouped held-out split → thresholds → a climb |
| [Writing or swapping a proposer](guides/proposer.md) | the proposer contract; `claude_code`, `replay`, `fake` |
| [Failure routing and slices](guides/failure-routing.md) | declare routing, read queues and slices, add levers |
| [Carry-over across models](guides/carry-over.md) | run a winner again on other models |
| [Late outcomes and importing traces](guides/late-outcomes-and-traces.md) | what became of a cell; traces as a frozen case set |
| [Replaying a climb](guides/replay.md) | `replay`, `route`, `priors`, and proving a rule change |
| [Running live safely](guides/running-live.md) | pricing, caps, keys, confinement, the hermes target's processes |
| [The bundled adapters](guides/bundled-adapters.md) | hermes, LAB, Terminal-Bench, episodes, fake: what each needs |

## Reference

| Page | Lists |
|---|---|
| [The climb declaration](reference/config.md) | every config key, its type, default and meaning |
| [The command line](reference/cli.md) | every command and flag, exit codes |
| [The run directory](reference/run-directory.md) | every file and field a climb writes |
| [Ports and protocols](reference/ports.md) | the ports, factories, `run_workflow`, errors |
| [Entry-point groups](reference/entry-points.md) | the four groups and the names registered |
| [Closed vocabularies](reference/vocabularies.md) | statuses, stages, routes, verifier classes, verdicts, events |

## Notes

Dated records of what live runs and self-improvement sessions found. They describe the loop as
it was on their date; the pages above describe it as it is.

- [What the first build found](notes/first-build-findings.md)
- [What holds the Claude Code proposer in its working copy](notes/m4-proposer-isolation.md)
- [The hermes iteration-budget calibration](notes/hermes-iteration-budget-calibration.md)
- [The first Terminal-Bench calibration](notes/terminal-bench-calibration.md)
- [Self-improvement session 1](notes/self-improve-1.md): case-level noise, held-out confirmation, inconclusive cells, replay, binds, quarantine, preflight
- [Self-improvement session 2](notes/self-improve-2.md): failure routing, verifier strength, carry-over, late outcomes, traces as cases
- [Self-improvement session 3](notes/self-improve-3.md): episodes, grouped held-out splits, thresholds and goals, slices and levers, priors
- [Self-improvement session 4](notes/self-improve-4.md): eight correctness fixes (base hash, spend in flight, metered classifier, leader), capture, trajectory facts, slots per slice, arm outcomes, a halt and a spend window
- [Improvement topologies between climbs](notes/persistent-agents-topologies.md): findings on base drift, capture, trajectory facts and climbs on a trigger

The design record written before the code is [architecture.html](architecture.html): draft 2,
out of date in parts, kept as history.
