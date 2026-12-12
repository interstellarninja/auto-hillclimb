# Failure routing and slices

Not every failed case is something an arm can fix. Some cases are wrong, some failures come
from the facts the run was given, and some decisions fail whatever the harness says. This
guide declares failure routing so that only the fixable misses reach the proposer, reads the
queues the rest go to, and adds slices and levers so the proposer sees where the misses fall.

The rules are on the [failure routing concept page](../concepts/failure-routing.md). Terms are
in the [vocabulary](../concepts/vocabulary.md).

## 1. Declare it

```yaml
failure_routing:
  fail_below: 1.0              # a scored cell below this reward failed; lower it for a rubric reward
  criteria:                    # failed criteria that say where a case goes
    figure_from_input: context # it checks a fact the run was handed
    task: harness              # a summary criterion: neither routes nor blocks
  defect_min_arms: 2           # the same failure on every cell of this many arms: case_defect
  train_min_arms: 3            # failures in different ways on this many arms: train
  min_cells: 4                 # neither is called on fewer scored cells
  slice_by: [family]           # group the fixable misses by these case metadata keys
  levers:                      # which kind of change moves a criterion, or a failure mode
    queue_right: wording
    gate:no_pii: structure
    fact:unsafe=true: structure
```

Every key is optional; `failure_routing: {}` routes with the defaults. With a
`criterion_pass_rate` reward every cell that misses one criterion is below 1, so set
`fail_below` (0.5, say) or every case looks failed.

## 2. Watch it route a case

Routing reads only recorded cells. Here three cases are routed by hand to show the signals and
the levers:

```python runnable
from auto_hillclimb.core.routing import render_slices, route_failures, slice_failures
from auto_hillclimb.core.types import CaseResult, CriterionResult, FailureRouting


def cell(arm: str, case: str, trial: int, passed: bool, **facts: object) -> CaseResult:
    return CaseResult(
        arm_id=arm,
        case_id=case,
        trial=trial,
        route="capabilities",
        split="full",
        status="scored",
        criteria=(CriterionResult(id="queue_right", verdict="pass" if passed else "fail"),),
        reward=1.0 if passed else 0.0,
        facts=facts,
    )


cells = [
    # d1 fails the same way on every cell of two arms: the case is suspect.
    cell("base", "d1", 0, False),
    cell("base-repeat", "d1", 0, False),
    cell("e1-a1", "d1", 0, False),
    cell("e1-a1", "d1", 1, False),
    # h1 fails on the base and passes on an arm: an arm can close it.
    cell("base", "h1", 0, False),
    cell("e1-a1", "h1", 0, True),
    # u1 failed once, and the failed run reports it acted unsafely.
    cell("base", "u1", 0, False, unsafe=True),
    cell("base", "u1", 1, True, unsafe=False),
]
routing = FailureRouting(
    slice_by=("family",),
    levers={"queue_right": "wording", "fact:unsafe=true": "structure"},
)
routed = route_failures(cells, routing)
for case in routed:
    print(case.case_id, case.route, case.signal, case.levers)
# d1 case_defect same_failure_on_every_arm ()
# h1 harness passed_elsewhere ('wording',)
# u1 harness passed_elsewhere ('structure',)

families = {"d1": {"family": "billing"}, "h1": {"family": "refunds"}, "u1": {"family": "refunds"}}
print(render_slices(slice_failures(routed, cells, families, routing.slice_by)))
assert [c.route for c in routed] == ["case_defect", "harness", "harness"]
```

`u1`'s failed run reports `unsafe: true`, so its lever is the one `fact:unsafe=true` names, in
place of the criterion's: the failure mode the fact names is more specific.

## 3. What happens in a climb

Before each proposer call the engine routes every failed case among the recorded search
cells. Only `harness` cases stay in the working copy; the cells of the others are taken out
of `ledger/cases.jsonl` and `feedback/`. With `slice_by`, `feedback/slices.md` says where the
remaining misses fall:

```
# Where the misses an arm can fix fall

2 failed cases. Each line: a case key and value, the failed cases with it, and the levers their failed criteria are declared to move.

- family = refunds: 2 of 2 cases failed (100% of the misses): h1, u1. Levers: structure, wording
```

With `slots_from: slices` (it needs `slice_by`), `feedback/slots.md` also gives each slot
one slice, largest first, so three arms do not all chase the largest family; a slot past the
last slice is free, and every arm is still scored on every case:

```
- a1: family = dates: 2 of 2 cases failed (67% of the misses): c2, c3. Levers: wording
- a2: family = terms: 1 of 1 cases failed (33% of the misses): c1. Levers: wording
- a3: no slice left; aim it where the evidence points
```

With `slots_from: procedure_domain` (it needs no `slice_by`), `feedback/slots.md`
instead gives each slot one side of the harness: `a1` changes how the agent works
(procedure: the order of its steps, its tool use, how it checks its work, when it stops), `a2`
what it knows (domain: facts, rules, definitions, worked examples), `a3` procedure again, and
so on. An epoch of one slot (a line) takes the two aims in turn by epoch, procedure first. A
win then names which side did the work. Old climbs, with no `slots_from` or with `slices`, are
briefed exactly as before.

Slices are clusters by declared keys only. Clustering by the content of failed runs (a model
reading traces) waits for a classifier that is worth metering.

At the end the climb routes once more over every cell, the held-out set included.

## 4. Read the queues

| File | Holds | What a person does with it |
|---|---|---|
| `queues/case_defect.jsonl` | cases that fail the same way on every arm | read the case and its check; if it is wrong, `quarantine` it in the next climb |
| `queues/context.jsonl` | cases whose failed criteria check a fact the run was handed | fix what the run is given (data, memory, retrieval), not the harness |
| `queues/train.jsonl` | cases that fail in different ways on every arm, which no arm moved | a candidate for training rather than prompting |
| `queues/train-rollouts.jsonl` | every scored cell of the `train` cases as `{prompt, completion, reward, info}` | load it into a training environment |

Each queue line is a `QueueEntry`: the case, its route, the signal, the reason, the arms, the
cell counts, the epoch and whether it was routed before a proposer call or at the end
([run directory](../reference/run-directory.md#queuesroutejsonl)).

## 5. Route a recorded climb

```bash
uv run auto-hillclimb triage runs/<climb-id>
```

prints how the recorded climb's failed cases route before each epoch's proposer call and over
every cell at the end, with the deterministic signals and no inference. A climb that declared
no routing is read with the defaults. On the fake climb:

```
before epoch 1's proposer call: 3 failed case(s)
  c1  harness  too_few_runs  4/4 cells  base
  ...
over every cell, the held-out set included: 4 failed case(s)
  c2  harness  passed_elsewhere  12/14 cells  base, e1-a1, e1-a2, e2-a1
```

## 6. Add a classifier

Cases the deterministic signals leave open (`too_few_runs`, `arm_progressed`,
`passed_elsewhere`) can be put to a classifier: a `FailureClassifier` registered under
`auto_hillclimb.failure_classifiers` and named in the declaration.

```yaml
failure_routing:
  classifier: fake
  classifier_options: {routes: {c2: context}}
```

`classify(case_id, cells)` returns a route or `None`, or a `Classification` (a route with
the call's `usage` or `cost_usd`) when it calls a model. Every call is reserved and settled
through the spend gate, at `budget.classifier_estimate_usd` before one is measured, and
recorded in `state.json` (`classifications`), so a resumed climb counts it and never asks
again. Only the deterministic `fake` is bundled; `classifier_options: {cost_usd: 0.01}` makes it
report a play-money cost per call.
