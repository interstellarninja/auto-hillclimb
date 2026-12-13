# services/

## Purpose

One concern per module, each behind a port from `core`.

## What lives here

- `budget.py`: the hard spend cap (reserve, settle, release), with its own rate for proposer, classifier, driver and simulated owner calls, with an optional cap of its own for the baseline and for the epochs.
- `metering.py`: tokens to dollars from a price table, for a target or judge that reports no cost. Every price cites the published page and the date it was read.
- `ledger.py`: the run directory (`climb.json`, `state.json`, `cases.jsonl`, `ledger.jsonl`, `events.jsonl`, `arms/<id>/`, `nested/<arm>/<case>/<t>.jsonl`: mode `auto`'s nested call records); `line`, a record as one JSON line with an unset `request_id` left out; a late outcome whose `request_id` is there is not written again. A declaration that resumes a run directory written before `max_axes_per_arm` is read at that directory's rule.
- `sandbox.py`: the proposer's working copy, its pristine snapshot, and each arm's diff. Beside the surface it lays out, read-only, the ledger, a feedback file per scored run (criteria not passed and the judge's reasons) and each run's trace with long text cut. A surface that matches no file under the base is an error unless the engine says an arm may create it (`may_be_empty`): each slot's `tree/` is then an empty folder.
- `report.py`: the scoreboard, generated from the run directory alone (with `calls_table`, each epoch's winner's lead per added model call, when the `components` event names an opened component whose cost class is `adds_calls`); `report_document`, what it is made from as one JSON-ready mapping (`report --json`); `widened_to`, the climbs widened from a run directory (`Climb.widened_from`), which the report names beside the one each came from.
- `priors.py`: what the climbs under one folder tried, kept and lost (`priors`), read only; a climb hands it to its proposer as reference material, or with `Climb.priors` as `feedback/priors.md` (`priors_note`: same base hash, kept arms only).
- `traces.py`: traces with outcomes (or a climb's rollout records) as a frozen case set (`import-traces`).
- `standing.py`: the guards over every climb under one runs folder: the halt flag (on a new climb and on a paused one resuming: `check_start`), the spend window (on a new climb), one climb per target (`halt`, `window`).
- `release.py`: the release check (`release-check`): the arm-level late outcomes of a winner's lineage, clear or blocked, read only.
- `decisions.py`: the owner's record in a run directory (`asks.jsonl`, `decisions.jsonl`, `messages.jsonl`, `admissions.jsonl`, `invalid-answers.jsonl`, `owner-calls.jsonl`, `owner/arms/`): append-only; a decision is taken once, refused when its ask expired or what it showed no longer hashes the same, and refused from anyone but a person on an ask only a person may answer; `check_decision` says so with nothing written; `by_request` finds what an operator's `request_id` (`--request-id`) already wrote.
- `goals.py`: an auto steering goal's folder (`goal.json`, `drive.jsonl`, the driver calls' `reservations.jsonl`, `surfaces/`, `end.json`): append-only or written once; a changed goal is refused.
- `handover.py`: an epoch handed to the operator: the `propose` ask recorded once (`ask_operator`), and the hand-in that answers it (`hand_in`: `handed-in.json` and the decision).
- `lineage.py`: a run directory's arms read as a lineage (`lineage`, `ancestor_ids`, `lineage_files`), each incumbent's harness version (`harness_versions`, `versioned`), the arms the operator wrote (`operator_arms`), a surface's files (`surface_paths`), and an ended climb's incumbent written out (`write_incumbent`); used by release, redirect, auto's ratchet and the arms race.
- `routing.py`: failure routing over a recorded climb (the `triage` command): how its failed cases route before each epoch's proposer call and at the end, read only.
- `floor.py`: `FloorBenchmark`, a climb's own benchmark and its declared floor's run as one: the cases of both, each scored by its own, hashes over both.
- `arms_race.py`: an arms race's directory (`arms_race.json`, `legs.jsonl`, `end.json`, the harness versions, attack sets and captures): append-only or written once, the one writer `steering/arms_race.py` and the `arms-race` command go through.
- `status.py`: where a climb is, read from its run directory alone (`status`): its phase, epoch, spend against the cap, open asks, last event and the command that moves it on; read only.
- `capture.py`: chosen cells of a recorded climb as trace lines for `import-traces` (`capture`), read only; `write_capture` also writes `import-issues`'s lines.
- `issues.py`: a repository's public issues as trace lines for `import-issues` (`Issue`, read from `gh`'s or the REST API's records; chosen by a person's picks or a filter; one line each), no network: `api/issues.py` reads them.

## Does not own

- The order of the climb (engine).
- The winner rule (strategies).
- Any target, benchmark or proposer.

## Allowed imports

`core` only. Modules here may import each other.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `budget.py`, `metering.py`, `ledger.py`, `sandbox.py`, `report.py`.
- run on live records: `routing.py`, `priors.py`, `report.py`'s `compare_runs`.
- proved offline: `priors_note` in `priors.py`, `lineage.py`, `traces.py`, `capture.py` (with `attack_lines`), `issues.py`, `release.py`, `standing.py`, `status.py`, `decisions.py`, `handover.py`, `goals.py`, `arms_race.py`, the per-route table in the report, `floor.py`.
