# The action space of a proposer and an arm

A proposer can do one kind of thing: leave changed files in up to `n` slots of its working
copy, each with a manifest. Everything else it might do is outside the action space: the
engine either ignores it (text it prints, a file outside a slot) or refuses the arm (a change
off the surface). This page lists what an arm may change, the levers that name the kind of
change, and the refusal rules in the order they are applied.

Terms are in the [vocabulary](vocabulary.md).

## What a proposer may do

```
for each slot a1 … an (n = arms_per_round):
    leave it untouched                    ──▶ no arm
    edit, add or delete files in its tree ──┐
    write arms/<slot>/manifest.json        ─┴─▶ one arm r<round>-<slot>, then checked
```

- **edit** a surface file: the arm's `FileChange` holds the new content;
- **add** a file whose path matches an `include` glob (a glob such as `tests/test_*.py`
  permits new files);
- **delete** a surface file: a `FileChange` with `content: null`;
- **write the manifest**: `{"changes": "...", "provenance": "..."}`.

A slot counts as touched when anything in it differs from the snapshot, or it holds a
symlink, a non-text file or a manifest. An untouched slot is no arm and no row.

The arm is computed by the engine: `DirSandbox.collect` compares the slot's tree with the
snapshot it took before the call, file by file, and writes the unified diff to
`arms/<id>/patch.diff`. The arm's fingerprint is a hash of its parent's fingerprint and its
changes, so two identical changes from the same parent have the same fingerprint.

## Surfaces

A surface (`Surface`) is declared per climb and must equal the surface the target exposes
(`TargetAdapter.surface()`), or the climb is refused at declare.

| Field | Meaning |
|---|---|
| `kind` | a label the target defines (`prompt`, `hermes_home`) |
| `root` | the folder that holds the harness; relative to the declaration file |
| `include` | globs, relative to `root`, of the files an arm may change or add |
| `max_files_changed` | the most files one arm may change (default 1) |
| `reference` | globs of files the proposer may read under `reference/` and never change |

What a surface typically holds, by kind of harness:

| Harness piece | Lever | Example on a bundled target |
|---|---|---|
| instructions, persona, system prompt text | `wording` | `prompt.txt` (fake), `SOUL.md` (hermes) |
| a tool's description | `tool_description` | a tool-description file the target reads |
| an output model or a tool's arguments | `schema` | a JSON schema file |
| code, the order of steps, a graph's nodes | `structure` | `hermes-src/...` files (hermes source arms) |
| a setting | `config` | `config.yaml`'s `agent.max_turns` (hermes) |

## Levers

A lever (`Lever`) names the kind of change that closes a failure: `wording`,
`tool_description`, `schema`, `structure` or `config`. Levers do not change what an arm may
do or how it is selected. They are hints in the proposer's feedback: with
`failure_routing.levers` declared, each failed case routed to the harness names the levers of
what it failed, and `feedback/slices.md` groups them ([failure routing](failure-routing.md)).

`failure_routing.levers` maps a key to a lever:

| Key | Matches |
|---|---|
| `<criterion id>` | a failed criterion with that id |
| `gate:<name>` | a failed hard gate |
| `fact:<name>=<value>` | a failed cell whose fact `<name>` has that value, written as JSON for a number or a yes-or-no value (`fact:unsafe=true`, `fact:iterations=3`) and as itself for text (`fact:rule=late_fee`) |

When any `fact:` key matches a failed cell of a case, the case's levers are the fact levers
alone: the failure mode a run's fact names is more specific than the criterion it failed.
Otherwise they are the levers of its failed criteria and gates.

## Refusal rules

An arm is refused when the first of these rules fails. The rule's text is the row's `reason`;
the status is `refused` at stage `check`.

| # | Rule | Reason recorded |
|---|---|---|
| 1 | no symlink anywhere in the slot (the slot itself, a file, a folder, the manifest) | `symlink in the arm: <paths>` |
| 2 | every file in the slot's tree decodes as UTF-8 text | `non-text file in the arm: <paths>` |
| 3 | a manifest exists and parses | `no manifest` |
| 4 | the manifest's `changes` is not blank | `the manifest does not say what changed` |
| 5 | the manifest's `provenance` is not blank | `the manifest states no provenance` |
| 6 | at least one file changed | `the arm changes nothing` |
| 7 | every changed path matches an `include` glob (no absolute path, no `..`) | `outside the surface: <paths>` |
| 8 | no more than `max_files_changed` files changed | `<k> files changed; the surface allows <m>` |
| 9 | the owner has not refused it (`run --refuse ARM=REASON`) | `refused by the owner on reading the diff: <reason>` |
| 10 | the target's own check passes at build (`ArmRefused`) | the target's message |

Rules 1 to 8 are `engine/checks.check_arm`; rule 9 is the owner's; rule 10 is the target's.
The bundled hermes target uses rule 10 to refuse a source arm whose hermes tests fail or that
removes hermes source files. Its `config.yaml` check (a pinned section changed, another
toolset enabled) raises `TargetError` instead, so such an arm is recorded as `crashed` at
`build`, not `refused`.

A refused arm is never built, run or charged. It stays in the ledger, its diff stays under
`arms/<id>/`, and later proposers see it under `attempts/`.

A failure after the checks is not a refusal:

| What happened | Status | Stage |
|---|---|---|
| the target's `build` raised anything other than `ArmRefused` | `crashed` | `build` |
| a cell crashed or timed out | `crashed` or `timeout` | the stage it was at |
| a cheap-stage gate stopped it | `gated` | `cheap` |
| the climb ended before it ran | `abandoned` | `build` or `check` |
