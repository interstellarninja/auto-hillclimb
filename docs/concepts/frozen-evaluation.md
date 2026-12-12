# Frozen evaluation

The thing being evaluated cannot edit the evaluation, and nobody can edit it quietly in the
middle of a climb. Four mechanisms hold that: hashes recorded at declare and checked before
every stage, a frozen declaration, quarantine as the only way a case leaves a set, and a leak
check on the held-out set before anything runs.

Terms are in the [vocabulary](vocabulary.md).

## Hashes

| Hash | Computed by | Covers |
|---|---|---|
| benchmark hash (`Climb.benchmark_hash`) | `BenchmarkAdapter.content_hash()` | the task set: its cases and their inputs |
| scorer hash (`Climb.scorer_hash`) | `engine/checks.scorer_identity`: SHA-256 over the benchmark's `scorer_hash()` and the reward's `content_hash` | how a run is marked: the judge's model and prompt, the rubric text, the matching rules, and the reward function |
| case set hash (`Climb.case_set_hash`) | the benchmark hash, or SHA-256 over it and the sorted quarantined case ids | the cases this climb actually runs on |
| declaration fingerprint (`Climb.fingerprint`) | SHA-256 over the declaration as JSON | every declared field |
| base hash (`ClimbState.base_hash`) | `engine/checks.surface_hash`: SHA-256 over the path and bytes of every file the surface's globs take in, read where the target lays it from (`SurfaceSourced`, recorded as `base_sources`; else under `surface.root`) | the base's surface content; it is the base arm's fingerprint |

The two evaluation hashes are written into `climb.json` at declare. A declaration may give
them itself (`benchmark_hash`, `scorer_hash`); an empty value means "record what is measured
now". Giving them pins the climb to an evaluation known in advance: if the benchmark on this
machine is not that one, the climb fails at the baseline.

`verify_frozen` recomputes both and compares them with the declaration:

```
declare ──▶ baseline ◆ ──▶ spike ◆ ──▶ full ◆ ──▶ … ──▶ finalise ◆
                     ◆ = benchmark hash and scorer hash re-verified
```

A difference raises `EvaluationDrift` and the climb ends `failed`. What each benchmark puts
in its hashes is its own responsibility, stated on its page:
[bundled adapters](../reference/adapters.md). A benchmark that reads its files on every
call (the fake one does) shows an edit to them in its hash straight away.

## The declaration is frozen

`climb.json` is written once, with the fingerprint in `state.json`. On every later run:

- the YAML is loaded again and compared field by field with `climb.json`; any difference is
  `ClimbDrift`, naming the fields;
- `climb.json` edited by hand is caught by its fingerprint.

Fields added to `Climb` after the first run directories were written are left out of the
fingerprint while they hold their default, so an old run directory keeps its fingerprint.

## The base is frozen

The base's surface files are hashed when the climb starts (`base_hash` in `state.json`), and
the hash is the base arm's fingerprint, so every arm's fingerprint chains from the content it
was proposed against. On every resume the files are hashed again; a difference is
`ClimbDrift` and nothing runs. A skill, memory or prompt file edited in the target between
start and resume would otherwise put resumed base cells and new arm cells on two bases.
`priors` prints each climb's base hash, so two climbs on different bases are never read as one
line. A deliberate change of base is a new climb, with its own baseline and noise reading; to
race it, declare the changed files as a candidate against the pinned old base (a planned
**drift check**; the name may change before 1.0). A run directory written before the base was hashed has no `base_hash`: its
base keeps the old constant fingerprint and is not checked.

The surface's files are hashed where the target lays them from. Most targets read the whole
surface from `surface.root`. A target that lays part of it from elsewhere names where
(`SurfaceSourced`): hermes lays `hermes-src/` from its export, so a source climb's base hash
covers the export's files the surface takes in, and an export changed between start and resume
is `ClimbDrift`. Where the hash was read is recorded as `base_sources` in `state.json`; `release`
checks the base against those folders. A run directory without `base_sources` (written before
it existed) is hashed over the surface root alone, as it began. A surface read from its root
alone hashes exactly as before. Status: proved offline.

## Quarantine

A case found defective in an earlier climb (its check is wrong, its answer leaks from its
input) leaves the set by declaration, never by editing the set:

```yaml
quarantine:
  c03: "the answer is in the case's own input"
```

A quarantined case is never staged, scored or shown to a proposer. The climb then runs on a
new case set: `case_set_hash` differs from the benchmark hash, and the report prints both
with the reasons. Quarantine is part of the declaration, so adding it to a climb already
running is `ClimbDrift`: declare a new climb (a new `id`). A quarantined id the benchmark
does not have is refused at declare.

Failure routing suggests candidates for quarantine (the `case_defect` queue). Quarantine stays
a person's declaration ([failure routing](failure-routing.md)).

## The held-out set and its leak check

The held-out set is scored once, at finalise, for the base and the last kept winner, and is
never shown to a proposer. Before anything runs, `core/splits.check_split` checks it against
the search cases (spike and full, after the case filter and quarantine):

| Rule | Refused when |
|---|---|
| synthetic cases are never held out (always) | a held-out case's metadata has `provenance: synthetic` |
| `split_by.disjoint: [key, …]` | a value of the key is on both sides (an entity, a tenant, a period): a held-out case could be scored by recognising one seen in the search |
| `split_by.stratify: [key, …]` | a held-out case has a value of the key no search case has (a failure family): the held-out set would test a family the search never saw |

A key's value is a string, a whole number or a list of them; a list shares a value with the other
side when any member does. A case without the key is refused. A leak is `ClimbRefused`:
nothing is written and nothing is spent.

```yaml
split_by:
  disjoint: [customer]
  stratify: [family]
```

### Cutting a held-out set by group

A benchmark may cut the split itself. `core/splits.assign_splits(cases, split_by,
held_out_share, seed)` holds out whole groups (the cases that share every disjoint key's
value land on one side together), chosen by a seeded hash, so the same cases and seed always
give the same split. A synthetic case always stays in the search set. The `episodes`
benchmark does this with `benchmark_options.held_out_share` and `seed`, and both go into its
content hash ([building a case set](../guides/case-set-from-records.md)).

### Synthetic cases

A case's `origin` metadata key says where it came from: `recorded` (a run or a record),
`synthetic` (written to fill a gap) or `override` (a person's correction). A synthetic case
may be searched on and is never held out: `import-traces` refuses a synthetic line marked
`held_out`, `assign_splits` never holds one out, and `check_split` refuses the climb if one
is there.

## Arms the operator wrote

A sandboxed proposer sees only its working copy; the operator, proposing with
`proposer: operator`, can read the whole run directory, the cells, the judge's reasons and
the scorer's code. Its arms may fit the search cases in ways a sandboxed proposer's cannot,
so a lead on those cases says less. The loop does not forbid this; it marks it and holds it to
the one set the operator never needed to read:

- **Marked.** Every arm the operator wrote carries `origin: operator` in `arm.json` and its
  ledger rows. `report`, `status`, `release-check` and `approve` show it, and once one exists
  the report says the proposer could read the evaluation.
- **Held to held-out.** A climb with `proposer: operator` and no held-out cases is refused at
  declare. A winner whose lineage (this climb's and the earlier climbs named) holds an
  operator arm is released only once a held-out score confirmed it; with no held-out score the
  release is refused, the reason naming the mark.

The held-out set is still never put in a working copy, and the operator has no reason to read
it: it is scored only at finalise, after the last epoch.

## The grader-content tripwire

A benchmark may declare its grader's own text (`leak_markers()`, `LeakMarked`): strings such as
a judge prompt's fixed lines or a reference solution, and globs such as a task's test script.
None may reach a proposer, so the engine checks three places and names the marker and the
file each time:

| Where | When | What happens |
|---|---|---|
| the files under `surface.root` | at declare | the climb is refused at no spend: `grader text under the surface's root: ...` |
| the proposer's working copy | after it is built, before each proposer call | the climb fails: `SandboxError: grader text in the proposer's working copy: ...` |
| an arm's files and manifest | at check | the arm is refused: `grader text in the arm: ...` |

It is a tripwire, not the defence: when it fires, the read path that put the grader's text
there is the bug. A benchmark that declares no markers is checked as before.

## What the agent can read in a cell

The target's agent works in its case's folder, which holds only the task's files: the inputs
the case stages (an episode's `files`; LAB's documents and, with `readable_copies`, a text copy
of each `.docx` and `.xlsx`, both in the benchmark hash). The loop's own records of the cell
are written beside the folder, not in it, so the agent can neither list nor read them: a
process target's trace (`work/<arm>/<case>/<t>.trace.jsonl`) and, in mode `interactive`, the
simulated user's replies (`<t>.user-calls.jsonl`), which on a resume would show the replies of
turns not yet reached ([run directory](../reference/run-directory.md)). Under the macOS sandbox
a read outside the run's reach fails with `EACCES` ("Permission denied"), as an unreadable
folder does on a person's machine, so a harness handles it as it would there. Status: proved
offline; run live in [pre-flight 1](../notes/preflight-1.md).

## What is not frozen

- **The target's code outside the surface.** The base hash covers the surface's files, where
  the target lays them from, so an edit to them between start and resume is `ClimbDrift`
  ([the base is frozen](#the-base-is-frozen)).
  The target's own program (its checkout, its environment) is not hashed: a change there is
  not seen, and the cells already recorded keep their old scores.
- **The judge's behaviour.** The scorer hash covers the judge's model name and prompt, not
  the provider's model weights. A provider change under the same model name is not seen.
- **Adapters' own code.** The hashes cover what a benchmark reports, not this package's
  version.
