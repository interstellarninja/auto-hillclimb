# adapters/targets/nib/

## Purpose

The nib target adapter: mudler/nib in headless JSON mode (`nib --json --yolo`) as a `TargetAdapter`, one case per child process, the task on stdin (`Launch.stdin_text`).

## What lives here

- `surface.py`: the surface files (`instructions.md`, `config.yaml`) and the check a variant must pass. `config.yaml` holds only `TUNABLE` keys; `model` and `base_url` are the declaration's and a file that says them is refused.
- `usage.py`: nib's JSON Lines read into trace records and one `per_run` usage row.
- `adapter.py`: `NibTarget`, a `ProcessTarget`; and where a run may happen (`refusal`, `in_container`).
- `factory.py`: `create`.

## Where it runs

`--yolo` makes nib's tools act unasked, so there is no unconfined mode: the macOS sandbox (loopback network only) or a container, else `ClimbRefused` at declare and `TargetError` at run.

## Checked against the real binary (nib 0.14.2, a mock server)

The event names `content_delta`, `reasoning`, `response`, `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`, `turns`), exit 0 on success; `config.yaml` at `$XDG_CONFIG_HOME/nib/` with `model` and `base_url`, the key in `API_KEY`. A read probe emitted `tool_start` with JSON in `arguments` and `tool_result` with JSON in `result`. The latter carries `success: false` for a missing file. The tunable keys' names and nib's other exit codes remain unchecked.
