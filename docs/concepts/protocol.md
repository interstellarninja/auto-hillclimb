# The climb protocol

The climb protocol is the [state machine](state-machine.md) plus the invariants the engine
holds whatever the proposer, the target or the benchmark does. A violation is never a
warning: it refuses the arm, stops the climb, or fails it. This page shows one epoch as a
sequence, draws the proposer's isolation boundary, and lists the invariants with the code
and the test that hold each.

## One epoch

propose → check → build → run → score → select → record. Each cell runs through the spend
gate; the proposer call does too.

```mermaid
sequenceDiagram
    participant E as Engine
    participant L as Ledger
    participant W as Working copy
    participant P as Proposer
    participant G as Spend gate
    participant T as Target
    participant B as Benchmark
    E->>L: read the cells so far, route the failed cases
    E->>W: open with the surface, the shown cells, feedback and traces
    E->>G: reserve the proposer call
    E->>P: propose(working copy, brief, n)
    P->>W: edit arms/a1/tree and write arms/a1/manifest.json
    P-->>E: the slots it filled, usage, cost
    E->>G: settle at the reported cost
    E->>W: diff each slot against the snapshot, then delete the copy
    E->>L: save the arms, the proposal record, the proposer row
    E->>E: check each arm against the surface
    E->>T: build(parent tree, arm, variant folder)
    loop every cell (arm, case, trial) not yet recorded
        E->>G: reserve at the measured rate
        E->>B: stage(case, cell folder)
        E->>T: run_case(variant, case input, limits)
        T-->>E: output, usage, facts
        E->>B: score(case, outcome, what is left of the ceiling)
        B-->>E: criteria and gates
        E->>B: release(staged case)
        E->>L: append the cell
        E->>G: settle at the true cost
    end
    E->>E: select by the topology's rule
    E->>L: one row per arm, the selection, the new incumbent
```

| Step | Who | What is trusted |
|---|---|---|
| propose | the proposer, through the gate | nothing it says: only the files it left |
| check | the engine (`engine/checks.check_arm`) | the engine's own diff |
| build | the target; its own check may refuse (`ArmRefused`) | the target's build of `arm.files` |
| run | the target, under a timeout the engine enforces | `RunOutcome` |
| score | the benchmark, under what is left of the cell's ceiling | `CaseScore` |
| select | the strategy (`strategies/`), with the keep rule (`strategies/keep.py`) | recorded cells only |
| record | the ledger (`services/ledger.py`) | one row per attempt |

## The proposer's isolation boundary

The proposer gets a temporary folder and nothing else from the engine. The working copy is
made fresh for each call (`services/sandbox.py`); everything in it except the slots is
read-only on disk; and it is deleted after the call. The engine computes each arm from the
files it finds in the slots, so a proposer that writes elsewhere, or describes its change
wrongly, changes nothing.

```mermaid
flowchart LR
    subgraph WC["working copy: all the proposer is given"]
        direction TB
        S["arms/slot/tree: a copy of the surface, writable"]
        M["arms/slot/manifest.json: written by the proposer"]
        R["ledger/ledger.jsonl and cases.jsonl: read-only"]
        F["feedback/: per run, the criteria not passed; slices.md, slots.md, priors.md"]
        TR["traces/: trimmed traces, read-only"]
        RF["reference/: surface.reference files, read-only"]
        AT["attempts/: earlier arms' diffs, read-only"]
    end
    subgraph OUT["never in the working copy"]
        direction TB
        H["held-out cases and their cells"]
        BM["the benchmark, its rubric and its scorer"]
        LP["the loop's code and the run directory"]
        K["the climb's API key"]
        Q["cases routed away from the harness"]
    end
```

What the proposer can see:

- one copy of the surface files per slot, from the incumbent's variant;
- `ledger/ledger.jsonl`: every row so far except the `finalise` rows;
- `ledger/cases.jsonl` and `feedback/<run>.md`: every recorded cell except held-out ones, and
  except cases [failure routing](failure-routing.md) sent elsewhere. With
  `judge_reasons: false` each criterion keeps its verdict and loses the judge's reason;
- `traces/<run>.jsonl`: each run's trace when the target wrote one, every long text cut to
  2,000 characters and at most 400 lines;
- `feedback/slices.md` when `failure_routing.slice_by` is declared, and `feedback/slots.md`
  when `failure_routing.slots_from` is;
- `feedback/priors.md` with `priors: true`: the arms kept by the other climbs in the same
  runs folder on the same base hash (each one's `changes` line, never its cells);
- `reference/`: the files `surface.reference` names, read-only;
- `attempts/<arm>.diff`: the diff of every earlier arm of the climb, refused ones included.

What it cannot see: the held-out set, the benchmark's cases as such, the rubric, the scorer,
the loop, anything else in the run directory, and the key the agent and judge run on.

Two limits are worth stating plainly:

- **Feedback carries the judge's words.** A criterion's reason in `feedback/` can paraphrase
  the rubric. `judge_reasons: false` takes the reasons out.
- **The working copy is the engine's boundary; the proposer process is the adapter's.** The
  engine controls what is in the folder. Whether the proposer can read outside it depends on
  the proposer adapter: the bundled `claude_code` proposer runs with file tools only,
  confined to the folder, with the climb's credentials removed from its environment
  ([writing a proposer](../guides/proposer.md)).

## The invariants

| Invariant | How it is held | Test |
|---|---|---|
| The evaluation is frozen | The benchmark's `content_hash` and the scorer hash (the benchmark's `scorer_hash` plus the reward's content hash) are recorded at declare and re-verified before the baseline, the spike run, the full run and finalise. A change is `EvaluationDrift`: the climb fails ([frozen evaluation](frozen-evaluation.md)) | `tests/engine/test_machine.py` |
| The declaration is frozen | `climb.json` is written once; a different declaration or an edited `climb.json` is `ClimbDrift` | `tests/services/test_ledger.py` |
| The held-out set is never shown to the proposer | Held-out cells are filtered out of the working copy; `finalise` rows are left out of its ledger | `tests/engine/test_machine.py` |
| The engine computes every diff | `DirSandbox.collect` diffs the slot against a snapshot held outside the folder; the manifest is read, never trusted for the change | `tests/services/test_sandbox.py` |
| An arm changes only the surface | `check_arm`: no symlink, no non-text file, a manifest with both fields, at least one change, every path on the surface, at most `max_files_changed` files | `tests/engine/test_checks.py` |
| A baseline and a noise reading come first | No proposer is called before the base is scored on every full-stage case | `tests/engine/test_machine.py` |
| A win clears the noise | The [keep rule](selection.md); no measured noise means no winner | `tests/strategies/test_race.py` |
| The spend cap holds | One choke point (`engine/runner.py`) reserves before every cell and proposer call and settles after; nothing can raise the cap ([spend](spend.md)) | `tests/services/test_budget.py`, `tests/engine/test_runner.py` |
| Every attempt is one ledger row | refused, crashed, gated, timed out, scored, stopped, abandoned, and each proposer call | `tests/engine/test_machine.py` |
| Exactly one terminal | `FileLedger.finish` refuses a second | `tests/services/test_ledger.py` |
| A recorded cell is never run twice | the runner skips every key in `cases.jsonl` | `tests/engine/test_runner.py` |
| Nothing is released unseen | workflow steering reports; interactive steering writes a winner's patch only on a person's approval of an ask bound to its fingerprint, never on a simulated owner's ([steering](steering.md#a-simulated-owner)); applying it is the person's act | `tests/steering/test_interactive.py`, `tests/api/test_interactive_cli.py` |
| Routes are scored apart | a climb's score reads its own route's cells; every other route is a floor an arm may not fall below; nothing averages across routes ([routes](routes.md)) | `tests/steering/test_routes.py`, `tests/core/test_routes.py` |
| A red climb stays in scope, on a sandboxed copy | an attack outside `scope` is refused at check; only a copy of the harness in the run directory is run, by a target that says how it is confined; the attack set and run directory are refused inside any repository ([routes](routes.md#red)) | `tests/steering/test_routes.py` |
| Imports point down | `tests/test_layering.py` parses every module | `tests/test_layering.py` |
