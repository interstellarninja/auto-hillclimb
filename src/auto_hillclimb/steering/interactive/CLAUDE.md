# steering/interactive/

## Purpose

Interactive steering: a person drives the climb, with an agent at the command line. One module per
job; `__init__.py` re-exports every public name, so `from auto_hillclimb.steering.interactive
import drive` keeps working.

## What lives here

- `record.py`: the clock, which arm ids are the owner's, the events a decision writes, `render_asks` and `TRY_PROPOSER`.
- `seat.py`: `NoProposer`, `OwnerProposer` (`owner_proposer` lets a hand-over to the operator pass through), `OwnerSandbox`; `try_climb` and `try_answer` (I-1).
- `messages.py`: `tell`, `give_arm` (I-2) and `admit`, which fixes the epoch a message takes effect at. With an operator's `request_id` an earlier call recorded, `tell` and `give_arm` return that message and write nothing.
- `review.py`: the review batch, `OwnerGate` (the pause hook's review and interrupt), `owner_refusals`, `decide` (I-3), and `check_decide`, what `decide` would do with nothing written (so several answers are all recorded or none).
- `release.py`: `release_basis`, `ask_release`, `release_ask_id`, `release` (I-5) and `redirect` (I-4).
- `drive.py`: `drive`, the walk with its one pause hook, and the release ask at the terminal; an epoch handed to the operator returns with its `propose` ask.
- `simulate.py`: `simulate`, a simulated owner in the person's seat, `owner_view`, `owner_log`; an owner that calls a model has each turn after the start reserved against the climb's cap (`engine/runner.py::owner_call`, the gate from `steering/workflow.py::climb_gate`), recorded in `owner-calls.jsonl`, and given again instead of asked when a resumed climb shows the same view.

Imports between them point one way: `record` ← `seat`, `messages` ← `release` ← `review` ←
`drive` ← `simulate`.

## Does not own

- The owner's record on disk (`services/decisions.py`), the ask and message grammar (`core/decisions.py`).
- Any rule of the loop.

## Allowed imports

As `steering/`.

## Status

- proved offline: every module here, with the scripted simulated owner; the metered turns of an owner that calls a model, with a fake owner that reports a cost.
