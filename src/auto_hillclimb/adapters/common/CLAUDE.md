# adapters/common/

## Purpose

What more than one adapter needs, so that no adapter has to import another. An adapter in another distribution may import it too.

## What lives here

- `docx.py`: markdown to a Word package, standard library only. A target whose agent writes text uses it to render a `.docx` deliverable.
- `trace.py`: `TraceWriter`, one JSON line per record of a cell with long text cut and every credential's value replaced; `environment_secrets`, the credential values to replace; `read_trace` and `trajectory_facts`, the stock facts (`steps`, `repeated_tool_calls`, `tool_errors_unrecovered`, `claimed_done_after_error`, `model_calls`) read back from a trace.
- `docker.py`: the Docker command line for a benchmark that stages a case in a container and a target that runs its agent inside one: the command builders (a labelled, limited, self-removing container; an `exec` that takes a credential by name only), a runner that gives no command a credential, and the sweep of containers a killed process left.
- `options.py`: readers for a declaration's option mappings (a number, a path, a refusal of unknown keys).

## Does not own

- Anything specific to one target, benchmark or proposer.
- What a trace record means: each adapter chooses its own kinds and fields.

## Allowed imports

`core` and this folder's own modules. Never an adapter.

## Status

Built when the Word renderer and the trace writer were found to be needed by two targets.
