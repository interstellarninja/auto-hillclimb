# adapters/targets/rlm/

## Purpose

The `rlm` target: a minimal recursive language model (Zhang, Kraska and Khattab, "Recursive Language Models", 2025; `docs/notes/rlm.md`) as a `TargetAdapter` a climb can improve, in mode `auto` only. The case's long context is the variable `context` of a confined Python REPL, never the root model's prompt; the root model writes code, the code calls a sub-model with `llm_query`, and the root answers with `FINAL(...)` or `FINAL_VAR(...)`.

## What lives here

- `surface.py`: the surface (`instruction.md`, `config.yaml`), its check (`load_home`: exactly `max_iterations`, `output_chars`, `max_output_tokens`, `exec_timeout_s`, in range) and `COMPONENTS` (`instruction` on `instruction`, `loop` on `config`).
- `adapter.py`: `RlmTarget` (`modes()` is `auto` only; `run_case` refuses at no cost; `run_loop` runs the root loop, every root turn and every `llm_query` a nested call through the engine's `NestedCalls`), `code_blocks` and `final_answer` (the convention).
- `repl.py`: the parent's side of the REPL (`Repl`: start, run code answering its `llm_query` requests, get a variable, close the whole session), and `repl_profile`, its macOS sandbox profile.
- `repl_child.py`: the REPL itself, a script run as `python -I -S repl_child.py <case folder>`, never imported by the package: an audit hook first, then one JSON line per request.
- `client.py`: `RlmModel` (one model call) and the clients of the allowed providers, each SDK imported on first use; the key stays in memory.
- `factory.py`: `create`: `model`, `sub_model`, `provider`, `sandbox`; both models checked against the provider and the price table.

## Does not own

- The metering of each call, the loop's caps and the loop facts (`engine/runner.py`, `CellCalls`; `core/loop.py`).
- Scoring (the benchmark: `examples/rlm/` uses `episodes`).

## Confinement

Two walls. Inside the REPL, an audit hook it cannot remove refuses sockets, new processes, `ctypes`, and files outside the case folder (reading the standard library is allowed). Around it on macOS, `repl_profile`: writes and reads only the case folder (reads also of the interpreter's install, the REPL's script and the system's libraries), no program but the interpreter, no network at all. The environment holds `PATH`, `LANG` and `PYTHONDONTWRITEBYTECODE` only; the key is never in it. `confinement()` says so only where the outer wall holds.

## Allowed imports

`core` and `adapters/common`; the provider SDKs on first use. `repl_child.py` imports the standard library only.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- proved offline: the loop, the convention, the metering of every call with its depth, the caps, the REPL's confinement (both walls, each also tested alone) and its end, the fake-key probe against an SDK stand-in that refuses as the provider does; a whole climb from `examples/rlm/climb.yaml` with a scripted model in both seats (`tests/integration/test_auto_mode_examples.py`).
- declared only: a live run (`examples/rlm/`); the `openai` client (its SDK is not a dependency).
- planned: deeper recursion (a sub-call that is itself an RLM); batched sub-calls.
