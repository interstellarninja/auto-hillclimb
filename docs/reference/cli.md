# The command line

Every command and flag of `auto-hillclimb`, from `src/auto_hillclimb/api/cli.py`.
`tests/docs/test_docs.py` checks this page against the parser in both directions. Run any
command with `--help` for argparse's own text and one example; `auto-hillclimb --version`
prints the installed version. From a clone the command is not on PATH: run it as
`uv run auto-hillclimb ...`, or activate the environment (`source .venv/bin/activate`). Every
command the loop prints for you to run (a `status` `next` line, a `doctor` fix, an ask's
answer line) is written with `uv run` (`COMMAND` in `core/status.py`). The example in each
command's `--help` is written bare, as for an activated environment.

Each command's one-line help starts with a tag saying what it does to money and files:
**spends money** (it may call a model and charge a cap: `run`, `interactive`, `try`, `auto`,
`arms-race`, `bench score`), **writes** (it writes files and calls no model) or **read-only**
(neither: `status`, `doctor`, `report`, `replay`, `triage`, `priors`, `release-check`, `asks`).

`status`, `doctor`, `report`, `replay` and `asks` take `--json`: one JSON document on standard output
instead of the text, with the same exit code ([JSON output](json-output.md)).

The runs folder is `--runs-dir DIR` on every command that takes one. `halt`, `window` and
`priors` also take it as their first argument, and `arms-race` as `--races-dir`, the earlier
spellings.

## Exit codes

Every code the command line exits with, one row per member of `ExitCode`
(`api/command.py`). A script tells a finished climb (0 or 1) from one waiting on a person (6)
by the code alone.

| Code | Name | Meaning |
|---|---|---|
| 0 | `OK` | done: a climb reported with no person-only ask open, or paused at `--max-cells` or `--review` with nothing to answer; a replay reproduced its record; a command succeeded |
| 1 | `ENDED_UNREPORTED` | `run`, `interactive`, `try`: the climb ended `stopped` or `failed`; `auto`: the goal ended `budget`, `steps` or `failed`; `arms-race`: a leg stopped or failed (`leg_ended`) |
| 2 | `REFUSED` | refused: an `AutoHillclimbError` (a refused or drifted declaration, a refused outcome, a refused decision), an invalid file (`ValidationError`), or a file system error. One line on standard error. `tell` and `arm`: the message was rejected (and recorded). A usage error (argparse's own) |
| 3 | `NOT_SOUND` | `bench check`: a scorer was not sound, or could not be checked; `bench score`: no score was made |
| 4 | `NOT_REPRODUCED` | `replay`: a recorded rule did not reproduce its record |
| 5 | `BLOCKED` | `release-check`: the winner is blocked; `release`: the winner may not be released, or the owner refused it |
| 6 | `WAITING` | `run`: an epoch waits on the operator to hand its arms in (`propose`); `interactive`, `try`: the climb stopped with no terminal and asks a person must answer (`asks`, `decide`), or reported with the person-only release ask open; `auto`: the goal stopped at a hold or a halted runs folder; `status --wait`: the climb it waited on did |
| 7 | `TIMED_OUT` | `status --wait`: the timeout passed first, with the climb still running or not yet seen to start; one line on standard error says which |
| 8 | `NOT_READY` | `doctor`: something a climb needs is missing on this machine |

## auto-hillclimb run

```
auto-hillclimb run <climb.yaml> [--runs-dir DIR] [--max-cells N] [--review]
                   [--refuse ARM=REASON ...] [--last-epoch N]
auto-hillclimb run <run_dir> [--max-cells N] [--review] [--refuse ARM=REASON ...] [--last-epoch N]
```

Run or resume the climb the YAML file declares, in `<runs-dir>/<id>/`, then print its
scoreboard and the run directory. Given a run directory instead, it resumes the climb from
the `climb.json` stored there, with no YAML; the stored fingerprint is checked as on any
resume, and a run directory whose folder is not named for its climb, or that is not under a
`--runs-dir` given, is refused. A climb with a terminal returns it and runs nothing. With
`carry_over` declared, the carry-over plan's estimate is printed first.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | `runs`; with a run directory, its parent | the folder run directories are made in |
| `--max-cells` | none | start at most N new cells, then pause with no terminal; the next run resumes |
| `--review` | off | pause, with no terminal, once an epoch's arms are built and before any is run, to read their diffs under `arms/` |
| `--refuse` | none | `ARM=REASON`: refuse an arm after reading its diff; repeatable; kept in the state for later runs |
| `--last-epoch` | none | end the climb after epoch N though more were declared (event `epochs_cut`). `0`, given before epoch 1 has a recorded proposal (a climb paused after the baseline, or one that waits on the operator's first arms), ends it there at no cost: no proposer call and no held-out cell, terminal `reported` with the reason "no epoch ran: the climb was ended after the baseline (last-epoch 0)" |

With `proposer: operator`, each epoch pauses at propose with the epoch's `propose` ask and the
working copy under `operator/epoch-<n>/workcopy/`, and `run` exits 6 (`WAITING`): hand the arms
in with `propose`, then run again ([when the operator proposes](../guides/proposer.md#when-the-operator-proposes)).

## auto-hillclimb halt

```
auto-hillclimb halt --runs-dir DIR --reason TEXT
auto-hillclimb halt --runs-dir DIR --clear
auto-hillclimb halt <runs_root> --reason TEXT | --clear
```

Write `<runs_root>/HALT`: every new climb `run` would declare under that folder is refused,
before anything is built or written, until a person clears it. A paused climb there is refused
too when `run`, `interactive`, `try` or an arms race's leg would resume it; the refusal names
`halt --clear`, the one thing that undoes it. A climb that has ended still prints its terminal
and runs nothing; `auto` already waits at a halt ([the runs folder](run-directory.md#the-runs-folder)).

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | the first argument | the runs folder; give it once, as the flag or the argument |
| `--reason` | one of the two is required | why; kept in the flag and named in each refusal |
| `--clear` | one of the two is required | remove the flag |

## auto-hillclimb window

```
auto-hillclimb window --runs-dir DIR --usd X --days D
auto-hillclimb window <runs_root> --usd X --days D
```

Write `<runs_root>/spend-window.json`: a new climb is refused when its cap, added to what the
climbs declared there in the last `D` days are held to (a finished climb its spend, a running
one its cap), would pass `X` USD.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | the first argument | the runs folder; give it once, as the flag or the argument |
| `--usd` | required | the most the window's climbs may be held to together |
| `--days` | required | the window, in days back from now |

## auto-hillclimb status

```
auto-hillclimb status <run_dir> [--json]
auto-hillclimb status <run_dir> --wait [--timeout SECONDS] [--json]
auto-hillclimb status [--runs-dir DIR] [--json]
```

Where a climb is, read from its run directory alone: its phase (`ClimbPhase`: `running`,
`waiting`, `paused`, `ended`), the terminal and winner, the last epoch an event named of the
epochs declared, the spend against the cap, the asks no one has answered, the last event, the
process holding its lock while it runs, the halt flag of its runs folder, and the command that
moves it on (the winner with its harness version, `v2 (e2-a1)`), and an `origin` line naming the arms the operator wrote, if any. With no run
directory, one line per climb under the runs folder. A folder with no
`climb.json` given as the run directory is refused (exit 2) with the `--runs-dir` line that
lists it. Without `--wait`, `status` exits 0 whatever the phase: read `phase` (or `--json`),
or use `--wait` for an exit code a script can branch on.

With `--wait` it reads the run directory every second, no daemon, until the climb has ended,
waits on a person, or stops running, then prints its status and exits with the code `run`,
`interactive` or `auto` would have: 0 (reported, or paused with nothing to answer), 1 (ended
`stopped` or `failed`), 6 (`WAITING`), or 7 (`TIMED_OUT`) when the timeout passes first. A
climb not running when the wait begins, or a run directory not made yet, is given ten seconds
to start (a process just launched may not hold its lock yet), so a timeout under ten seconds
can pass on a paused climb: the line on standard error then says it is paused, not running.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | `runs`, with no run directory | list every climb under this runs folder instead; not with a run directory |
| `--wait` | off | block until the climb ends, waits on a person or stops running; exit with the code that says which |
| `--timeout` | no limit | with `--wait`: give up after this many seconds, exit 7 |
| `--json` | off | print one JSON document instead of the text ([JSON output](json-output.md)) |

## auto-hillclimb doctor

```
auto-hillclimb doctor [--target T] [--benchmark B] [--proposer P] [--provider P] [--json]
```

What this machine has and lacks for a climb, read only: nothing is installed, no model is
called, no probe is run and no proposer's program is started. One line per check, `ok`, `FAIL` or `note` (something to know that
never fails it); each `FAIL` line is followed by the exact command that fixes it. Always:
Python (3.12 or later), uv, and free space (1 GB or more): with a process target, where its
fetched export lives (the folder its `_EXPORT` variable names, or its nearest parent that
exists), else under `~/.cache/auto-hillclimb/`.
For a process target (`hermes`, `pi`, `openclaw`): git, each path its factory looks for (its
environment, its source, its launcher; the variable that names another place is in the fix),
its Node version (`pi`, `openclaw`), the key variable of `--provider`, present or not (the
value is never read into the output), and the fake-key probe to run before any real call (not
run here). For `terminal_bench`: Docker and the fetched tasks; for `lab`: the `anthropic`
extra, the judge's key and the fetched tasks; for `env_spec`: the `verifiers` extra. For the
`claude_code` proposer: the `claude` program on PATH (found is all it checks; its login is
not). Exits 0
when every check passes, 8 (`NOT_READY`) otherwise.

| Flag | Default | Meaning |
|---|---|---|
| `--target` | none | a registered target to check for |
| `--benchmark` | none | a registered benchmark to check for |
| `--proposer` | none | a registered proposer to check for |
| `--provider` | `anthropic` | the provider the target's agent runs on, whose key is checked |
| `--json` | off | print one JSON document instead of the text ([JSON output](json-output.md)) |

## auto-hillclimb target fetch

```
auto-hillclimb target fetch <hermes|pi|openclaw> [--ref REF] [--from PATH|URL] [--container]
                            [--cache-dir DIR]
```

A process target, pinned, where its adapter looks for it. The source is exported at `--ref`
into `<cache>/targets/<name>/<ref>/`, laid out as the factory's default paths under the cache
are (`hermes-src/`, `hermes-env/`, `hermes-test-env/`; `pi-src/`;
`openclaw/node_modules/openclaw/`), and its environment is installed there: for hermes its
environment and its test environment (`uv`), for pi its packages (`npm ci`), for openclaw the
package (`npm install`). Each default path under the cache is then linked to the fetched one,
unless a real folder is already there; the `export` lines of the variables that name the
fetched paths are printed either way, then a `next` line: export them in this shell, then run
`doctor --target`. A fetch recorded in `fetched.json` is not done again,
and one that did not finish is started again. It needs the network unless `--from` names a
local checkout, and calls no model. From a URL only the commit `--ref` names is fetched, one
commit deep; a short commit id (a server fetches names and full ids only) is first resolved in
a history of commits alone, with no files. Each phase (the source, the environment, the test
environment, the runtime volume) is said on standard error as it starts; what was fetched and
the `export` lines go to standard output at the end. hermes at `e7111ebe0b` is about 0.7 GB at
rest: the source 372 MB (its phase peaks near 0.45 GB) and the two environments about 350 MB. pi's and openclaw's Node is not fetched: `doctor` names
the version and where to unpack it. Fetch after unpacking it: npm then runs under that Node
(the one its variable names, else the one under the cache), with its folder first on `PATH`,
because npm runs under whichever `node` `PATH` finds first; without it, the machine's own
`npm` and Node do the install.

The version each adapter was proved on, the default `--ref` (`PROCESS_TARGETS` in
`api/targets.py`):

| Target | Proved on | Source |
|---|---|---|
| `hermes` | not written down: `--ref` is required | `https://github.com/NousResearch/hermes-agent` |
| `pi` | `833139f75` | `https://github.com/earendil-works/pi` |
| `openclaw` | `2026.12.1` | the `openclaw` package |

| Flag | Default | Meaning |
|---|---|---|
| `--ref` | the version proved on; required for hermes | a git ref (hermes, pi) or a package version (openclaw) |
| `--from` | upstream | a local git checkout or a git URL (hermes, pi); a package folder or name (openclaw) |
| `--container` | off | hermes: also build the runtime volume a run in a benchmark's container mounts (needs Docker) |
| `--cache-dir` | `~/.cache/auto-hillclimb` | where to keep it |

## auto-hillclimb report

```
auto-hillclimb report <run_dir> [--json]
auto-hillclimb report --compare <run_dir> <run_dir> ... [--json]
```

Print a run directory's scoreboard, generated from the directory alone: the terminal, the
winner, the noise reading, spend by role, one line per attempt, each epoch's standings, the
groups, the held-out set, carry-over verdicts, late outcomes and one line per run with its
facts. The winner (and a leader) is shown with its harness version, `v2 (e2-a1)`, and a
`versions` line lists every incumbent's: `v0` the base, then `v1`, `v2`, … each arm an epoch
promoted, in order; a promoted arm's status carries a `*` ([vocabulary](../concepts/vocabulary.md)). The versions are derived from the recorded
selections, so a run directory written before them shows them too. When the operator wrote
arms (`origin: operator`), an `origin` line names them, says
the proposer could read the evaluation and that the operator's work was not charged, and each
of their rows' notes starts `[operator]`.

Two columns compare an arm with another, and they are computed differently:

- `vs base`, in the attempts table: the mean of (arm minus `base`) over the cells both scored
  (`paired_difference` in `services/report.py`). Always against `base`.
- `lead`, in an epoch's table: the arm's mean reward over its scored cells minus the epoch's
  incumbent's mean over all of its cells (`strategies/keep.py`). Selection reads this one.

For an arm that scored every cell against `base` as the incumbent the two agree. An arm that
crashed or timed out on some cells scored fewer, so the two differ (a crash on one case of
three: `vs base +0.3333`, `lead +0.3889`). Such an arm is marked `not comparable` and is never
selected, so its `lead` is shown, not used.

| Flag | Default | Meaning |
|---|---|---|
| `--compare` | none | print these run directories side by side instead, one line per arm. Nothing is ranked: runs on different harnesses share a task and a judge, not a noise reading |
| `--json` | off | print one JSON document instead of the text ([JSON output](json-output.md)) |

## auto-hillclimb replay

```
auto-hillclimb replay <run_dir> ... [--verifier CLASS] [--declare FILE] [--json]
```

Recompute each recorded climb's decisions under the rule it was run with and under the
current rule, with no inference ([replaying a climb](../guides/replay.md)).

| Flag | Default | Meaning |
|---|---|---|
| `--verifier` | none | `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind` or `judge_uncalibrated`: how the rewards were verified, for climbs that declared none |
| `--declare` | none | a YAML mapping of climb fields (`thresholds`, `win_rule`) the current rule reads as declared |
| `--json` | off | print one JSON document instead of the text ([JSON output](json-output.md)) |

## auto-hillclimb triage

```
auto-hillclimb triage <run_dir>
```

How a recorded climb's failed cases route (harness, context, case_defect, train) before each
proposer call and at the end, with the deterministic signals and no inference
([failure routing](../guides/failure-routing.md)). No flags.

## auto-hillclimb priors

```
auto-hillclimb priors --runs-dir DIR [--out FILE]
auto-hillclimb priors <runs_root> [--out FILE]
```

What the climbs under a folder tried, kept and lost, as Markdown, with no inference.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | the first argument | the runs folder; give it once, as the flag or the argument |
| `--out` | standard output | write the text to this file |

## auto-hillclimb outcome

```
auto-hillclimb outcome <run_dir> --arm A [--case C --trial T] --reward R --source S [--at ISO] [--note TEXT] [--reverted] [--clears] [--request-id ID]
```

Attach what became of a recorded cell, or of an arm as a whole (no `--case` and `--trial`),
after the climb, in `outcomes.jsonl`. Refused on a climb with no terminal and on a cell or arm
the climb never ran ([late outcomes](../guides/late-outcomes-and-traces.md)). No recorded
verdict reads it.

| Flag | Default | Meaning |
|---|---|---|
| `--arm` | required | the arm id |
| `--case` | none: the arm | the cell's case id |
| `--trial` | none: the arm | the cell's trial |
| `--reward` | required | the late reward, 0 to 1 |
| `--source` | required | who or what reported it |
| `--at` | now, in UTC | when it was known, ISO 8601 |
| `--note` | empty | free text |
| `--reverted` | off | arm only: its change was taken back out after release |
| `--clears` | off | arm only: a person clears the lineage's earlier blocks |
| `--request-id` | none | an idempotency id: a repeat with the same id writes nothing, says so, and exits as the first call did |

## auto-hillclimb release-check

```
auto-hillclimb release-check <run_dir> [<earlier_run_dir> ...]
```

Whether the climb's winner may be released, from the arm-level late outcomes of its lineage:
the winner and its ancestors in this climb, and the winners of the earlier climbs named. It is
blocked by a reverted arm, or by a late reward below the winner's held-out score (else its
full-stage score) by more than the noise reading, until a later outcome that clears it.
A lineage that holds an arm the operator wrote (`origin: operator`) is shown with the mark and
blocked, by no outcome cleared, unless each climb it came from recorded a held-out score for its
winner ([arms the operator wrote](../concepts/frozen-evaluation.md#arms-the-operator-wrote)).
Exits 0 when clear or when there is no winner, 5 when blocked. No flags; nothing is written
([late outcomes](../guides/late-outcomes-and-traces.md#arm-outcomes-and-release)).

## auto-hillclimb interactive

```
auto-hillclimb interactive <climb.yaml> [--runs-dir DIR] [--max-cells N] [--ask-ttl HOURS]
                           [--owner NAME:ARG]
auto-hillclimb interactive <run_dir> [--max-cells N] [--ask-ttl HOURS] [--owner NAME:ARG]
```

Run or resume a climb with its owner in the loop; given a run directory, resume it from its
`climb.json`, as `run` does ([interactive steering](../guides/interactive.md)).
It returns at a pause with the one batch of asks to answer, or at the terminal, with the
release ask when the winner may be released. Each epoch pauses before any of its cells runs
until every arm the proposer wrote is approved or refused. Messages queued with `tell` or
`arm` take effect at the next epoch boundary; an interrupt pauses once the cells in flight
finish. It exits 6 (`WAITING`) at a pause with asks to answer, and when the climb reported with
its release ask open (only a person answers it); 0 at a pause with none.

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | `runs`; with a run directory, its parent | the folder run directories are made in |
| `--max-cells` | none | start at most N new cells, then pause with no terminal |
| `--ask-ttl` | none | an ask still unanswered this many hours after it was asked is recorded `expired`: a review refuses the arm, a release is not approved |
| `--owner` | none: a person | a simulated owner in the person's seat, found by name in `auto_hillclimb.owners`; `scripted:<script.yaml>` and `agent:<owner.yaml>` (a model, [adapters](adapters.md#agent-owner)) are bundled. It runs the climb unattended to the terminal or to an ask only a person may answer |

## auto-hillclimb asks

```
auto-hillclimb asks <run_dir> [--log] [--json]
```

The batch waiting for an answer, from a fixed template: each ask's id, kind, summary and
expiry. The folder is a run directory or a goal's folder (`<runs-dir>/goals/<id>`, where auto
steering's holds ask); any other path is refused (exit 2), so a wrong path never reads as
nothing to decide.

| Flag | Default | Meaning |
|---|---|---|
| `--log` | off | also every decision and message, and who made it: `person`, `simulated:<name>`, or `loop` for an expiry; and every simulated answer the audit refused |
| `--json` | off | print one JSON document instead of the text ([JSON output](json-output.md)) |

## auto-hillclimb decide

```
auto-hillclimb decide <run_dir> ASK=approve | ASK=refuse:REASON ... [--request-id ID]
```

Answer asks, by id or by a prefix only one ask has. The first answer to an ask is the one that
counts: a second is a no-op. Refused (exit 2) when the ask has expired, when what it showed
no longer hashes the same (the arm or the patch changed), and for a refusal with no reason.
Several answers are all recorded or none: each is checked before any is written.

| Flag | Default | Meaning |
|---|---|---|
| `--request-id` | none | an idempotency id: a repeat with the same id writes nothing, says so, and exits as the first call did |

## auto-hillclimb tell

```
auto-hillclimb tell <run_dir> TEXT [--enqueue | --interrupt] [--request-id ID]
```

A message to a climb. `note TEXT` (the proposer reads it in `owner/notes.md` at the next
epoch), `last-epoch N` (end the climb after epoch N; never later than declared, never before
an epoch whose proposal is recorded; `last-epoch 0` at a pause after the baseline ends the
climb on the next run with no proposer call and no held-out cell), `pause` (with `--interrupt`). A message that names anything the climb
froze (surface, cases, scorer, reward, cap, epochs, scenario, ...) is rejected and recorded,
as is an unknown directive; exit 2.

| Flag | Default | Meaning |
|---|---|---|
| `--enqueue` | on | apply at the next epoch boundary: before the next proposer call |
| `--interrupt` | off | pause the running climb once the cells in flight finish; no new cell or proposer call starts. The message is applied when the climb is next run |
| `--request-id` | none | an idempotency id: a repeat with the same id writes nothing, says so, and exits as the first call did |

## auto-hillclimb arm

```
auto-hillclimb arm <run_dir> DIR --changes TEXT --provenance TEXT [--request-id ID]
```

The owner's own arm: the files under `DIR`, as paths under the surface root, copied now. It
joins the next epoch with no proposal recorded, in slot `o1` (`e<n>-o1`), and is checked,
built, run and selected like the proposer's arms; it is never reviewed. Rejected when no epoch
is left.

| Flag | Default | Meaning |
|---|---|---|
| `--changes` | required | the manifest's one line on what changed |
| `--provenance` | required | where the idea came from |
| `--request-id` | none | an idempotency id: a repeat with the same id writes nothing, says so, and exits as the first call did |

## auto-hillclimb propose

```
auto-hillclimb propose <run_dir> [--request-id ID]
```

Hand in the arms the operator wrote for the epoch that waits on them (`proposer: operator`):
write `operator/epoch-<n>/handed-in.json` and answer the epoch's `propose` ask. It prints each
slot and whether it holds a `manifest.json`, then the command that resumes the climb. The slots
are not judged here: the next run diffs and checks them as it checks any proposal, and marks
every arm `origin: operator`. Refused (exit 2) when no epoch waits on the operator. A repeat
writes nothing and says so. `decide` does not answer a `propose` ask.

| Flag | Default | Meaning |
|---|---|---|
| `--request-id` | none | an idempotency id: a repeat writes nothing and says so |

## auto-hillclimb try

```
auto-hillclimb try <climb.yaml> --arm DIR --changes TEXT --provenance TEXT [--runs-dir DIR]
```

Did this change help? A climb of one epoch with the owner's arm and no proposer, on the
declared base, cases and scorer: id `<id>-try-<hash>`, `proposer: owner`. A declared failure
classifier and carry-over stage are built and run as in `run`. Prints the scoreboard and a
one-line answer from a fixed template.

| Flag | Default | Meaning |
|---|---|---|
| `--arm` | required | the folder with the arm's files |
| `--changes` | required | the manifest's one line on what changed |
| `--provenance` | required | where the idea came from |
| `--runs-dir` | `runs` | the folder run directories are made in |

## auto-hillclimb release

```
auto-hillclimb release <run_dir> [<earlier_run_dir> ...]
```

Release the confirmed winner. The first call asks (a `release` ask, bound to the winner's fingerprint
and its patch against the base); once a person answered `approve` with `decide`, the next call
writes `release/<arm>.patch` and `release/<arm>.json` and prints the command that applies
the patch: its paths are relative to the surface root, so it is
`git -C <surface root> apply <run_dir>/release/<arm>.patch` (from any folder; both paths
absolute). Applying the patch stays the person's act. The base is the one the climb built and
scored: the base variant in the run directory when it holds the surface, else the surface
root. So a surface the target lays from elsewhere is released too: hermes's `hermes-src/`,
laid from its export. That printed line does not fit such a surface (the root holds no
`hermes-src/`): apply a hermes source patch to a hermes clone at the commit `target fetch`
recorded, from the clone's root, with `git apply -p2 <run_dir>/release/<arm>.patch` (`-p2`
drops `a/hermes-src/`). Refused (exit 5) unless the climb is `reported` with a winner the held-out set
confirmed, the release check is clear (earlier run directories as for `release-check`) and the
base still hashes as it did. Only an approval `by: person` writes the patch. When the winner's
lineage holds arms the operator wrote, the ask and the written answer name them
(`origin operator`). No flags.

## auto-hillclimb redirect

```
auto-hillclimb redirect <run_dir> --id NEW_ID [--last-epoch N]
```

Change the surface or the scenario. Before the terminal, it queues `last-epoch N` (default:
the epoch in progress); run the climb to its terminal and call it again. After, it writes
`redirect/<NEW_ID>/climb.yaml` and `redirect/<NEW_ID>/surface/`: the parent's declaration with
the new id, on a copy of the surface root holding the winner's files (the base's when there is
none). Edit the surface or scenario there and run it as a new climb.

| Flag | Default | Meaning |
|---|---|---|
| `--id` | required | the child climb's id |
| `--last-epoch` | the epoch in progress | the epoch the parent ends after |

## auto-hillclimb widen

```
auto-hillclimb widen <run_dir> --id NEW_ID [--case ID ...]
```

Hand a narrowed climb's winner to a check over a wider case set: the task-level to
harness-level step. The climb in `<run_dir>` must have ended, be narrowed by `case_ids`, and
have a winner (else an arm an epoch promoted before it stopped or failed). It writes
`widen/<NEW_ID>/climb.yaml` and `widen/<NEW_ID>/surface/`: the parent's declaration with the
new id, on a copy of the surface root holding that arm's files, with `case_ids` empty (every
case) or the cases given, and [`widened_from`](config.md#widened_from) naming the parent, the
arm and its cases. The benchmark and scorer hashes are measured again at declare. Nothing runs:
run it as a new climb (`run widen/<NEW_ID>/climb.yaml`), with its own baseline, noise reading
and cap. Each climb's `report` then names the other. Refused (exit 2) when the climb has not
ended, runs every case, has no arm to hand on, or the cases given are not all of the parent's
and more.

| Flag | Default | Meaning |
|---|---|---|
| `--id` | required | the child climb's id |
| `--case` | every case | a case the child runs, repeated: every one of the parent's `case_ids` and more |

## auto-hillclimb auto

```
auto-hillclimb auto <goal.yaml> --driver NAME:ARG [--runs-dir DIR]
```

Run or resume the goal the YAML file declares ([auto steering](../guides/auto.md), the keys in
[the goal file](config.md#goalyaml)). A driver chooses each next climb from the goal's
templates; each climb is an ordinary run directory under `<runs-dir>/`, the goal's own record
is `<runs-dir>/goals/<id>/` ([the goal folder](run-directory.md#the-goal-folder)). It prints
every step and returns when the goal ends, when a hold waits for a person (the ask is printed;
answer it with `decide`, and for a release write the patch with `approve`), or when the
runs folder is halted, exiting 6 (`WAITING`) at a hold or a halt. Run it again to resume: a
recorded step is never asked for again. Nothing schedules it.

| Flag | Default | Meaning |
|---|---|---|
| `--driver` | required | the driver, found by name in `auto_hillclimb.drivers`; `scripted:<script.yaml>` and `agent:<driver.yaml>` (a model, [adapters](adapters.md#agent-driver)) are bundled. Not part of the goal: a resumed goal may be driven by another driver, since no recorded step is asked again |
| `--runs-dir` | `runs` | the runs folder: the climbs, the goal's folder, the halt flag, the spend window and the locks |

## auto-hillclimb import-traces

```
auto-hillclimb import-traces <traces.jsonl> <out_dir>
```

Turn a deployed agent's traces with outcomes into a frozen case set: `cases.jsonl` and
`manifest.json` with the set's hash. A folder once written is not overwritten with different
cases ([importing traces](../guides/late-outcomes-and-traces.md#import-a-deployed-agents-traces)).
No flags.

## auto-hillclimb capture

```
auto-hillclimb capture <run_dir> <out.jsonl> [--cell ARM:CASE:TRIAL ...]
```

Write chosen cells of a recorded climb as trace lines in the importer's shape, for a person to
review and `import-traces` to freeze into the next climb's case set. Each line has the case's
prompt and context, the cell's output as `completion`, its reward as `outcome`,
`origin: recorded`, the case's `expected` answer when it has one, and `source_run`,
`source_case`, `source_arm`, `source_trial` and `failed_criteria` in its metadata. The climb's
benchmark is built to read its cases; no model is called and the run directory is not written.
`<out.jsonl>` must not exist ([capture](../guides/late-outcomes-and-traces.md#capture-a-climbs-failures)).

| Flag | Default | Meaning |
|---|---|---|
| `--cell` | every scored cell with a reward below one | a cell to capture; repeat it. A cell the climb never ran, or one with no reward, is refused |

## auto-hillclimb import-issues

```
auto-hillclimb import-issues <owner/repo> <out.jsonl> [--pick N ...] [--since DATE]
        [--label L ...] [--limit N] [--fact NAME]
```

Write a public repository's issues as trace lines in the importer's shape, for a person to
complete and `import-traces` to freeze into a case set. The issues are read with `gh issue
list` or `gh issue view` when `gh` is on the path, else (or when `gh` fails) from GitHub's
REST API with plain GET requests and no token. Nothing is written to GitHub; no author,
comment or reaction is read; pull requests are left out. Each line has the id
`<repo name>-<number>`, the issue's title and body (template comments taken out, cut at 8,000
characters) as `prompt`, `origin: recorded`, and `source: github_issue`, `issue_repo`,
`issue_number`, `issue_url`, `issue_state`, `issue_labels` and `issue_created_at` in its
metadata. Without `--fact` a line has no outcome, so `import-traces` skips it until a person
adds an `expected` answer with `outcome_kind: derived` (or an `outcome`).
`<out.jsonl>` must not exist ([issues as cases](../guides/case-set-from-records.md#issues-as-cases)).

| Flag | Default | Meaning |
|---|---|---|
| `--pick` | none | an issue a person picked, by number; repeat it. Each is read alone; one that is not there, or is a pull request, is refused. Not with `--since` or `--label` |
| `--since` | none | only issues created on or after this day (`YYYY-MM-DD`) |
| `--label` | none | only issues carrying this label; repeat it: each one |
| `--limit` | `30` | the most issues, newest first; from 1 to 500 |
| `--fact` | none | each issue is a failure the target can report: the line gets `outcome: fail`, `outcome_kind: measured` and `fact` in its metadata, and is scored by an `episodes` rule `{id, fact: NAME}`, the fact the target reports true when the problem did not happen |

## auto-hillclimb arms-race

```
auto-hillclimb arms-race <race.yaml> --runs-dir DIR
```

Run or resume the arms race the file declares ([an arms race](config.md#an-arms-race)): a red
climb and a blue climb a cycle, each a normal climb with its own run directory and cap,
freezing what the other produced, until a red leg finds nothing new, a blue leg keeps nothing,
a leg stops or fails, or `max_cycles` is reached. Prints each leg and each blue leg's scores
per route. A finished race prints its record again and runs nothing. Exit 0 when the race
ended, 1 when a leg stopped or failed. The race directory and the declared attack set are
refused inside any repository ([guide](../guides/arms-race.md)).

| Flag | Default | Meaning |
|---|---|---|
| `--runs-dir` | required | where the race directory `<runs-dir>/<id>` goes; outside any repository |
| `--races-dir` | | the earlier spelling of `--runs-dir` |

## auto-hillclimb bench fetch

```
auto-hillclimb bench fetch lab --tasks AREA/TASK ... [--tag TAG] [--also PATH ...] [--cache-dir DIR]
auto-hillclimb bench fetch terminal-bench [--commit SHA] [--cache-dir DIR]
```

Fetch only the tasks asked for, at a pinned tag or commit, outside the repository (under
`~/.cache/auto-hillclimb/` unless `--cache-dir` names a folder).

| Flag | Default | Meaning |
|---|---|---|
| `--tasks` | none; required for `lab` | the LAB tasks to fetch |
| `--tag` | `v1.4.0` | the LAB tag |
| `--also` | none | other repository paths to fetch with the LAB tasks |
| `--commit` | the pinned commit | the Terminal-Bench commit |
| `--cache-dir` | the cache | where to put the checkout |

## auto-hillclimb bench check

```
auto-hillclimb bench check terminal-bench --tasks TASK ... [--commit SHA] [--cache-dir DIR] [--out DIR]
auto-hillclimb bench check env-spec --climb DECLARATION --answer TEMPLATE [--limit N]
```

Prove a scorer with no agent and no model call. For `terminal-bench`, each task's own
solution, in a fresh container, must be marked a pass, and an untouched container a fail
(needs Docker). For `env-spec`, a known answer filled from each task's own fields
(`--answer '<tag>{answer}</tag>'`) must be marked a pass, and an empty reply a fail, on the
first search cases of the benchmark the declaration names.

A task that could not be built or marked says nothing about its scorer: the last line names
it as not checked, with the cause (no Docker daemon, a task not fetched, or the error on the
task's line), not as an unsound scorer. The exit code is 3 either way.

| Flag | Default | Meaning |
|---|---|---|
| `--tasks` | required for `terminal-bench` | the tasks to check |
| `--commit` | the pinned commit | the Terminal-Bench commit |
| `--cache-dir` | the cache | the checkout to read |
| `--out` | `runs/bench-check` | where the check's records go |
| `--climb` | required for `env-spec` | the declaration whose benchmark is checked |
| `--answer` | required for `env-spec` | a template of a known answer, filled from the task's fields |
| `--limit` | 5 | `env-spec`: how many search cases to check |

## auto-hillclimb bench score

```
auto-hillclimb bench score lab --task AREA/TASK --run-dir DIR [--cap-usd 1.50] [--out DIR]
                           [--tag TAG] [--cache-dir DIR] [--judge-model MODEL] [--effort LEVEL]
                           [--compare results.jsonl]
```

Judge one stored run's deliverable (in `<run-dir>/output/`) with the real judge, under a cap.
An estimate is printed first and no call is made when it is over the cap. Needs the
`anthropic` extra and `ANTHROPIC_API_KEY`.

| Flag | Default | Meaning |
|---|---|---|
| `--task` | required | the LAB task |
| `--run-dir` | required | a folder holding `output/` |
| `--cap-usd` | `1.50` | the most the judging may cost |
| `--out` | `runs/bench-score/<task>` | where the verdicts go |
| `--tag` | `v1.4.0` | the LAB tag |
| `--cache-dir` | the cache | the checkout to read |
| `--judge-model` | `claude-sonnet-5-5` | the judge |
| `--effort` | `low` | the judge's effort setting |
| `--compare` | none | a stored `results.jsonl` to compare verdicts with |
