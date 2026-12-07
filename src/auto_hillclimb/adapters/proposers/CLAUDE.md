# adapters/proposers/

## Purpose

Proposer adapters. Each implements `Proposer`: given a working copy and a brief, write up to n arms into the slots.

## What lives here

- `fake.py`: scripted arms, including ones the check must refuse.
- `claude_code.py`: Claude Code's command line, run headlessly in the working copy with file tools only, confined to that folder, under a per-call dollar cap. The climb's API key is taken out of its environment. Returns the cost the tool reports and saves the session as JSON lines. What each option was found to do: `docs/notes/m4-proposer-isolation.md`.
- `prompts/propose.md`: the proposer's prompt, with `$name` blanks the adapter fills from the brief. A climb may name its own brief instead (`proposer_options.prompt_path`), for arms the owner specifies.
- `replay.py`: the owner's own arms, written ahead of the climb (`proposer_options.arms_path`). They are laid into the slots and then diffed and checked like any proposal. No model is called.

## Does not own

- Computing a diff or judging an arm: the engine does both.
- Reading anything outside the working copy.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

M1: `fake.py`. M4: `claude_code.py`, used live for one round. Since then: a climb's own brief, and `replay.py`.
