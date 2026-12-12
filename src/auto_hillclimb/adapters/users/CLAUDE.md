# adapters/users/

## Purpose

Simulated users: the person the target talks to in a climb whose mode is `interactive`
(`UserSimulator`, `UserSource`, `core/ports.py`). Named by `Climb.user`, found in the
`auto_hillclimb.users` entry-point group.

## What lives here

- `golden.py`: `user: golden`, which plays each case's case user (`GoldenUser` in
  `adapters/common/thread.py`) at no cost; a case with no script is refused at declare.
- `agent.py`: `user: agent`, the AI user: a model plays the case's persona toward its goal
  (`AgentUser`), with a client per provider (`AnthropicUserModel` and `OpenAIUserModel`, the
  shared clients of `adapters/common/models.py` with role `user`). Its replies carry usage rows with role
  `user`. A case with no persona is refused at declare.
- `prompts/`: the AI user's prompts as Markdown templates (`system.md`, `turn.md` and the four
  cues `opening.md`, `question.md`, `approval.md`, `end.md`), filled by
  `adapters/common/prompts.py`; `prompts/README.md` says what the AI user is shown, what it
  must answer, what it cannot see and each template's blanks.

## Does not own

- Metering: the engine prices each reply, charges it to the cell and records it
  (`engine/runner.py`, `MeteredUser`). A simulator only reports what a reply cost.
- The trace: the target writes what the user said.
- The key: read from the process environment at the first call, never written.

## Allowed imports

`core` and `adapters/common`.

## Status

- proved offline: `golden`; `agent` (a fake model client; its two provider clients against
  stand-ins of the SDK and the HTTP call).
- planned: a live run of `agent`.
