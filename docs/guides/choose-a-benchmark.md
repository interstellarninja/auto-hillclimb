# Choosing a benchmark

A climb is only as good as the cases it is scored on. This page helps you pick one of the
bundled benchmarks, or decide to write your own. What each one needs and reads is in
[the bundled adapters](../reference/adapters.md); terms are in the
[vocabulary](../concepts/vocabulary.md).

## Start spike, then move to the tasks you care about

| Your situation | Benchmark | Scorer | Cost per case beyond the agent | Needs |
|---|---|---|---|---|
| Learning the loop, or rehearsing a climb before spending | `fake` | a keyword in the answer, ignoring case | none (play money) | a YAML case file |
| You have records of your own system's decisions with known right answers | `episodes` | rules, by code | none | a case set from `import-traces` ([building a case set](case-set-from-records.md)) |
| Your agent talks with a person over several turns (asks, approvals, plans) | `thread_suite` | code: the outcome, then the path | none | a file of threads |
| Professional document tasks with a rubric | `lab` | a judge model, one criterion at a time | the judge's tokens | the tasks fetched, the `anthropic` extra, `ANTHROPIC_API_KEY` |
| Multi-step shell tasks with their own tests | `terminal_bench` | the task's own tests in a container | none | Docker, the tasks fetched |
| A task set written to the public environment spec (one prompt, one scored reply) | `env_spec` | the environment's own code | none | the `verifiers` extra, the environment installed |
| Red and blue climbs: attacks against a guard | `attacks` | code: markers of an attack getting through | none | a checks file; on blue, frozen attack sets |

A `lab` task's documents are mostly `.docx` and `.xlsx`. A harness whose file tool reads only
text sees them as binary, and a climb on them measures file parsing; declare
`readable_copies: true` to stage a text copy beside each
([adapters](../reference/adapters.md#lab-benchmark)).

A reasonable order for a new harness: rehearse on `fake` (no network, no key), then climb on
the cases closest to the work the harness does. Cases built from your own records
(`episodes`) measure that best, because nothing about them is borrowed from someone else's
task.

## What makes a case set good enough to climb on

- **A held-out set.** A winner is confirmed on cases the proposer never saw. Mark some cases
  `held_out` (or let the benchmark hold a share out); with none, a kept arm is never confirmed
  and `release` refuses it ([paths](../concepts/paths.md)).
- **Enough cases for the noise.** The baseline is scored twice; the difference between the
  two runs is the noise reading, and a winner must beat it. With few cases, one case changing
  its verdict moves the score by a large step
  ([selection](../concepts/selection.md#the-noise-reading)).
- **A frozen scorer.** The benchmark's content and scorer are hashed at declare and
  re-checked before each stage; nothing a proposer writes can reach them
  ([frozen evaluation](../concepts/frozen-evaluation.md)).
- **Cost you can afford twice over.** Every case runs for the base twice, the control and
  each arm. Work out the bill before you run: cells ≈ cases × trials × (2 for the base + 1
  control + arms per epoch × epochs), each at most `cell_ceiling_usd`. `run` prints an estimate
  only for a carry-over plan, and `bench score lab` for judging
  ([spend](../concepts/spend.md#estimates-printed-before-a-run)).

## Benchmarks not bundled yet

A dated survey of agent benchmarks, with licences, cost per case, scorers and what each
needs, is in [the benchmarks shortlist](../notes/benchmarks-shortlist.md) (9 December 2026).
Its short form:

- Run today: Terminal-Bench 2 (`terminal_bench`) and single-turn environments of the public
  spec (`env_spec`).
- Not yet: benchmarks that drive the agent with a user simulator, give it tools, or call a
  judge model need a direct adapter, so that every model call goes through the loop's spend
  gate. `env_spec` refuses such an environment and says why rather than approximating it.

To write one, follow [writing a benchmark adapter](benchmark-adapter.md).
