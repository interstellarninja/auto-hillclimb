# adapters/drivers/

## Purpose

Auto steering drivers: the agent that, given a goal and a budget, chooses the next climb, asks a
person at a named hold, or stops (`Driver`, `core/ports.py`).

## What lives here

- `scripted.py`: answers from a YAML script, one step per answer, at no cost and with no
  model.
- `agent.py`: the model driver (`--driver agent:<driver.yaml>`): one model call per step, from a
  declared persona and policy, through the shared clients (`adapters/common/models.py`, usage
  role `driver`). It reports the call's usage in `DriverTurn`; `engine/runner.py::drive_call`
  reserves, prices and settles it against the goal's budget. Refused before any call without
  the provider's key.
- `prompts/`: the model driver's prompts as Markdown templates (`system.md`, `turn.md`, the
  view), filled by `adapters/common/prompts.py`; `prompts/README.md` says what it is shown,
  what it must answer, what it cannot see and each template's blanks.

## Does not own

- The verdict on a step (what a template may change, the goal's budget, the window, the halt,
  the holds), the record of steps, or what the driver is shown: those are the steering's
  (`steering/auto.py`).
- Running a climb, or any decision a hold holds: a driver can ask at a hold, never pass one.

## Allowed imports

`core` and `adapters/common`.

## Status

- proved offline: `scripted`; `agent` (a fake model client).
- planned: a live run of `agent`.
