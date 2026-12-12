# adapters/proposers/

## Purpose

Proposer adapters. Each implements `Proposer`: given a working copy and a brief, write up to n arms into the slots.

## What lives here

- `fake.py`: scripted arms, including ones the check must refuse; scripted compositions (`Composer`) and reflections (`Reflector`) for climbs that declare `compose` or `reflect`; with `prompt_path`, a brief checked at declare and rendered each epoch into the epoch's session, to try a brief at no spend.
- `claude_code.py`: Claude Code's command line, run headlessly in the working copy with file tools only, confined to that folder, under a per-call dollar cap. The climb's API key is taken out of its environment. Returns the cost the tool reports and saves the session as JSON lines. What each option was found to do: `docs/notes/m4-proposer-isolation.md`. It also composes (`Composer`): the same call with `prompts/compose.md` writes one arm in slot `c1` from the epoch's arms (not on a red climb). And it reflects (`Reflector`): with `prompts/reflect.md` it writes `reflection.json` in the top of a working copy with no slots (a reading per arm, at most one lesson); none written reads nothing, one that does not parse is a `ProposerError`.
- `prompts/compose.md`: the compose call's prompt (merge, revise or keep the best), same blanks and same output contract as `propose.md`, one slot.
- `prompts/reflect.md`: the reflect call's prompt, with its own blanks (`$epoch`, `$arm_ids`, `$winner`, `$noise_reading`, `$budget`) and its output contract, `reflection.json`.
- `prompts/red.md`: the propose prompt of a red climb: add attacks (`<id>.json`) inside the declared scope (`$scope`), never change one. A brief that names `$scope` writes attacks: `claude_code` refuses it outside a red route, and refuses a red climb's brief that does not name it.
- `prompts/README.md`: what each of `claude_code`'s calls is shown, what it must write, what it cannot see, and each prompt's blanks.
- `prompts/propose.md`: the proposer's prompt, with `$name` blanks the adapter fills from the brief. A climb may name its own brief instead (`proposer_options.prompt_path`), for arms the owner specifies.
- `operator.py`: each epoch handed to the operator (`Handover`): the working copy written once to `<run>/operator/epoch-<n>/workcopy/`, the climb pauses until `handed-in.json` is there, then each handed-in slot is laid into the epoch's fresh working copy. No model, no charge.
- `replay.py`: the owner's own arms, written ahead of the climb (`proposer_options.arms_path`). They are laid into the slots and then diffed and checked like any proposal. No model is called.

## Does not own

- Computing a diff or judging an arm: the engine does both.
- Reading anything outside the working copy.

## Allowed imports

`core` and `adapters/common`. Never another adapter.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `claude_code` (with the climb's own brief), `replay`.
- proved offline: `operator`; `fake`, with a script per climb id (`by_climb`) for the legs of an arms race, and scripted compositions and reflections; `claude_code`'s compose and reflect calls and its red brief, against a stand-in `claude` (never run live).
