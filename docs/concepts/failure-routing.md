# Failure routing

With `failure_routing` declared, each failed case is routed to its cheapest fix before every
proposer call: `harness` (an arm can fix it), `context` (the facts the run was given were
wrong or missing), `case_defect` (the case or its check is wrong) or `train` (a recurring
decision no arm fixed). Only `harness` cases reach the proposer's working copy. The others
are queued in the run directory for a person. The rules are deterministic and read only the
recorded cells; a declared classifier is asked about the cases they leave open.

Code: `core/routing.py`; the engine calls it in `engine/machine.py` (`_route`). Terms are in
the [vocabulary](vocabulary.md). The how-to is [failure routing and slices](../guides/failure-routing.md).

## What counts as a failure

A cell **failed** when it is `scored` and its reward is below `fail_below` (default 1.0: any
miss). Crashed, timed-out and inconclusive cells are not failures of the case: a crash is the
loop's or the target's, an inconclusive cell the judge's. A climb whose reward is a share of
criteria (`criterion_pass_rate`) should declare a lower `fail_below`, or every cell is a
failure.

**Arms are counted, not cells.** The base's repeat counts as the base. An epoch's control
repeats an arm already counted, so it adds cells and no arm. A carry-over arm (`<id>@<label>`)
is never routed.

**The same way** means the same set of failed criteria and failed gates (`gate:<name>`). A
judge's wording is not compared.

## The signals, in order

The first signal that applies decides. `RouteSignal` names it in the queue entry.

```mermaid
flowchart TD
    F["a case with a failed cell"] --> D{"its failed criteria all declared as one route other than harness?"}
    D -- "yes" --> R1["that route: declared_criteria"]
    D -- "no" --> CD{"every cell failed, the same way, on at least defect_min_arms arms and min_cells cells?"}
    CD -- "yes" --> R2["case_defect: same_failure_on_every_arm"]
    CD -- "no" --> TR{"every cell failed, in different ways, on at least train_min_arms arms and min_cells cells, and no arm scored above the base?"}
    TR -- "yes" --> R3["train: fails_on_every_arm"]
    TR -- "no" --> CL{"a declared classifier names a route?"}
    CL -- "yes" --> R4["that route: classifier"]
    CL -- "no" --> H{"why harness"}
    H -- "every cell failed, enough arms and cells, an arm moved" --> R5["harness: arm_progressed"]
    H -- "every cell failed, too few to tell" --> R6["harness: too_few_runs"]
    H -- "another cell passed" --> R7["harness: passed_elsewhere"]
```

| # | Signal | Route | Applies when |
|---|---|---|---|
| 1 | `declared_criteria` | the declared one | every failed criterion or gate not declared `harness` is declared in `failure_routing.criteria`, all to the same route |
| 2 | `same_failure_on_every_arm` | `case_defect` | every cell failed, with one signature, over at least `defect_min_arms` arms (default 2) and `min_cells` cells (default 4) |
| 3 | `fails_on_every_arm` | `train` | every cell failed, with more than one signature, over at least `train_min_arms` arms (default 3) and `min_cells` cells, and no arm scored above the base's best on the case |
| 4 | `classifier` | the classifier's | a declared classifier named a route for a case left open by 1 to 3 |
| 5 | `arm_progressed` | `harness` | every cell failed over at least `train_min_arms` arms and `min_cells` cells, in different ways, and an arm scored above the base |
| 6 | `too_few_runs` | `harness` | every cell failed, and none of the above applied |
| 7 | `passed_elsewhere` | `harness` | some cell of the case passed |

A criterion declared `harness` (a summary criterion such as `task`) neither routes nor blocks
signal 1. Signals 2 and 3 both need `min_cells` scored cells: one failed run per arm is not a
pattern.

**The classifier** (`failure_routing.classifier`, a name in the
`auto_hillclimb.failure_classifiers` entry-point group) is asked only about the cases signals
1 to 3 leave open, with every scored cell of the case so far. It returns a route or `None`
(no opinion). Only a deterministic fake is bundled; a classifier that calls a model is not
metered by the spend gate today.

## When routing runs

| When | Over which cells | What it writes |
|---|---|---|
| before each proposer call (stage `propose`) | every recorded cell except held-out ones | queue entries for non-harness cases; the shown cells lose the routed-away cases; `feedback/slices.md` when `slice_by` is set; the event `routed` with the counts |
| once at the end (stage `finalise`) | every cell of the climb, the held-out set included, carry-over cells left out | queue entries; the event `routed` |

## Queues and rollouts

- `queues/<route>.jsonl` (`context`, `case_defect`, `train`): one `QueueEntry` per routed
  case, with the epoch and stage. A case already queued for the same epoch and stage is not
  queued again. Nothing acts on a queue: quarantine and retraining are a person's calls.
- `queues/train-rollouts.jsonl`: every scored cell of a `train` case, as a plain JSON line a
  training environment can load:

  ```json
  {"prompt": [{"role": "user", "content": "..."}],
   "completion": [{"role": "assistant", "content": "..."}],
   "reward": 0.0,
   "info": {"climb_id": "...", "case_id": "...", "arm_id": "...", "trial": 0,
            "split": "full", "failed_criteria": ["..."], "signal": "fails_on_every_arm"}}
  ```

  The completion is the cell's recorded answer (`outputs/`). A cell already exported is not
  exported again.

## Slices

`failure_routing.slice_by: [key, …]` groups the harness-routed failed cases by each key of
their metadata before every proposer call, and writes `feedback/slices.md` into the working
copy:

```
- family = refunds: 3 of 4 cases failed (60% of the misses): t5, t6, t8. Levers: wording
```

A slice (`FailureSlice`) has the key and value, its failed cases, how many scored cases carry
the value, its failed cases as a share of every harness-routed failed case, and the levers of
those cases. Slices are ordered by share, largest first. A case without the key is in no
slice of it; a list value puts the case in one slice per member. Slices change what the
proposer reads, not how arms are selected.

`failure_routing.slots_from: slices` aims the proposer's slots: `feedback/slots.md` gives slot
`a1` the largest slice, `a2` the next, and so on (`core.routing.render_slot_aims`).
`slots_from: procedure_domain` aims them at one side of the harness instead: `a1` at how the
agent works, `a2` at what it knows, in turn (`core.routing.render_procedure_domain`). Either
way the comparison stays a race: every arm runs every case.

## Levers

`failure_routing.levers` maps a criterion id, `gate:<name>` or `fact:<name>=<value>` to a
lever. Each harness-routed case carries the levers of what it failed, and a fact-keyed lever,
when one matches, replaces the criterion-keyed ones ([action space](action-space.md#levers)).

## Replaying a routing

`auto-hillclimb triage <run_dir>` routes a recorded climb with the deterministic signals, as
it would have been routed before each epoch's proposer call and at the end, with no
inference. A climb that declared no routing is read with the defaults.
