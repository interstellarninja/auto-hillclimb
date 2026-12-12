# adapters/owners/

## Purpose

Owner simulators: stand-ins for the person who drives an interactive climb, so the steering can be
run and tested unattended (`OwnerSimulator`, `core/ports.py`).

## What lives here

- `scripted.py`: answers from a YAML script (rules per ask kind and arm, an owner's arm, a
  `try`, messages at a turn or while cells run, a redirect), at no cost and with no model
  (`estimate_usd` None: never metered).
- `agent.py`: the model owner (`--owner agent:<owner.yaml>`): the scripted owner's instruction
  answered by a model at each pause that shows asks, through the shared clients
  (`adapters/common/models.py`, usage role `owner`). It reports each turn's usage in
  `OwnerTurn` and declares `estimate_usd`; interactive steering meters, audits and records the
  turn. It is never shown a person-only ask. Refused before any call without the provider's
  key.
- `prompts/`: the model owner's prompts as Markdown templates (`system.md`, `rule.md`, one line
  per rule, and `turn.md`, the view), filled by `adapters/common/prompts.py`;
  `prompts/README.md` says what it is shown, what it must answer, what it cannot see and each
  template's blanks.

## Does not own

- The record its answers go into, the audit of its answers, or what it is shown: those are
  the steering's (`steering/interactive.py`, `simulate`). It answers only through the functions a
  person's commands call.
- Any ask only a person may answer (`Ask.person_only`: the release): it is never shown one.

## Allowed imports

`core` and `adapters/common`.

## Status

- proved offline: `scripted`; `agent` (a fake model client).
- planned: a live run of `agent`.
