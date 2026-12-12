# auto-hillclimb

![auto-hillclimb: climb your own hill](docs/assets/repo-hero.png)

**A recursive self-improvement loop for agent harnesses. Climb your own hill.**

Point it at an agent harness with a spend cap. A proposer writes candidate changes, the loop
scores each one beside an unchanged control on a frozen case set, and a change is kept only if
it beats the noise and then holds up on cases kept out of the search. Only a person releases.

It does not promise a better harness. It makes the attempt honest.

<!-- LAUNCH VIDEO: add the link to the launch post here once it is live. Do not invent a URL. -->

## A climb on hermes

Pre-flight 1 pointed the loop at hermes's own source, on 18 small file tasks built around one
failure: ending a turn on a promise instead of finishing the work.

| Climb | Spend | Outcome |
| --- | --- | --- |
| 1 | $1.29 | no winner (a gate misfired; fixed) |
| 2 (a larger case set) | $5.32 | no winner (a gate misfired; fixed) |
| 3 | $1.33 of an $8.00 cap | winner `v2`, confirmed on held-out |

Climb 3, in two epochs:

| | base | winner |
| --- | --- | --- |
| search cases | 0.75 | 0.92 |
| held-out cases | 0.67 | 0.83 |

The whole change is two instruction lines, and hermes's own tests pass. It is open as the draft
pull request
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647).

Climbs 1 and 2 kept nothing, and each found a bug in the loop's own checks, fixed with a test
before climb 3. A loop that always finds a win is measuring noise. And 18 tasks is a small set. Read this as a demonstration of the loop, not a benchmark
result. The full record is [docs/notes/preflight-1.md](docs/notes/preflight-1.md).

## Try it in a minute, offline

The record of climb 3 ships in the repository, so nothing has to run first:

```bash
git clone https://github.com/interstellarninja/auto-hillclimb && cd auto-hillclimb
uv sync
uv run auto-hillclimb report examples/hermes_preflight_1/run    # the real scoreboard of climb 3
uv run auto-hillclimb replay examples/hermes_preflight_1/run    # recompute every decision, no inference
```

No network, no key. `report` prints the scoreboard as the climb left it (rows cut after the
cost column here):

```
climb      finish-the-work-hermes-upstream
target     hermes   benchmark episodes   route capabilities   reward criterion_pass_rate   topology race
terminal   reported: a winner cleared the noise reading
winner     v2 (e2-a3)
versions   v0 (base), v1 (e1-a3), v2 (e2-a3)
noise      0.0000   (case-by-case, base vs base-repeat)
verifier   code_check   (the keep rule adds 0.0000 to the noise reading and the minimum effect)
win rule   beat_incumbent; thresholds fact:claimed_done_after_error <= 0 (hard), fact:announced_then_stopped <= 0 (hard)
spend      $1.3281 of $8.00   (agent $1.1904, judge $0.0000, proposer $0.1377)

arm          parent  epoch  stage     status    cells  reward  vs base  criteria  cost $
base         -       0      baseline  scored    12     0.7500  -        27/36     0.1198
base-repeat  base    0      baseline  scored    12     0.7500  +0.0000  27/36     0.1035
e1-a3        base    1      full      scored*   12     0.8333  +0.0833  30/36     0.1075
e2-control   e1-a3   2      full      scored    12     0.8333  +0.0833  30/36     0.1081
e2-a3        e1-a3   2      full      scored*   12     0.9167  +0.1667  33/36     0.1154
...

held-out set (scored once, at finalise):
arm    reward  criteria  status
base   0.6667  12/18     scored
e2-a3  0.8333  15/18     scored
```

`replay` recomputes each epoch's keep decision from the recorded scores and ends with
`the recorded rule reproduces the record: yes`. What the record keeps is in
[its README](examples/hermes_preflight_1/README.md). To watch a climb run end to end on play
money, follow [your first climb](docs/guides/first-climb.md).

## Climb a real harness: hand it to your coding agent

Your coding agent is the operator. Open a clone in Claude Code, Codex or hermes and paste:

```text
Improve <target> on <tasks>. Follow docs/guides/quickstart-hermes.md: rehearse offline first,
keep the spend cap I give you, and bring me every ask. Never answer a review or a release
for me.
```

The agent then runs, step by step, each with an exit code it branches on:

```bash
uv sync
uv run auto-hillclimb target fetch hermes --ref REF               # the harness, at a ref
uv run auto-hillclimb doctor --target hermes --benchmark fake     # exit 8: each FAIL names its fix
# writes climb.yaml, cases.yaml and brief.md (the quickstart shows each)
uv run auto-hillclimb interactive climb.yaml --runs-dir runs &    # spends, under the cap
uv run auto-hillclimb status runs/<climb id> --wait               # exit 6: asks for a person
uv run auto-hillclimb asks runs/<climb id> --json                 # shown to you; you answer
uv run auto-hillclimb report runs/<climb id>
```

The skills in `.claude/skills/` tell the agent how: `climb`, `author-climb`,
`operator-propose`, `fix-the-loop` and `upstream-pr` ([AGENTS.md](AGENTS.md#run-a-climb)).

`interactive` is `run` with a person answering reviews and releases; a climb nobody needs to
review runs with `uv run auto-hillclimb run climb.yaml`.

[AGENTS.md](AGENTS.md) holds the invariants an agent must keep if it changes the loop itself.

## How the loop works

An agent harness is everything around a model that makes it an agent: its instructions, tool
descriptions, settings and code.

1. **Declare.** A climb names a target, a benchmark, a proposer, the surface an arm may edit,
   and a spend cap. The case set is frozen and hashed before anything runs.
2. **Baseline.** The unchanged harness is scored twice. The gap between two identical runs is
   the noise.
3. **Propose and check.** Each epoch the proposer writes arms. An arm is one candidate change;
   one that leaves the declared surface is refused before it costs anything.
4. **Run.** Every arm is scored beside an unchanged control.
5. **Promote.** An arm is kept only if it beats the noise: that is the bar.
6. **Confirm.** The winner must hold up on held-out cases the search never saw.
7. **Release.** Only a person releases. A winner no held-out set confirmed is never released.

The full machine is in [state machine](docs/concepts/state-machine.md), and every word above
is defined in [vocabulary](docs/concepts/vocabulary.md).

## What plugs in

| | Ships with | Bring your own |
| --- | --- | --- |
| **Targets** (the harness) | `hermes`, `openclaw`, `pi`, `rlm` | four methods and an entry point |
| **Benchmarks** (the hill) | `lab` (knowledge work), `terminal_bench`, `episodes` (cases built from your own records) | [a case set from your records](docs/guides/case-set-from-records.md) |
| **Proposers** | `claude_code`, `replay`, `operator` | an adapter found by name |
| **Search strategies** | race, line, archive, frontier | |
| **Routes** | capabilities, red, blue | |

Not every combination has been run live. [Status](#status) says which have.

## How it differs

- **Frozen evaluation and a noise reading before any win.** The proposer never touches the
  benchmark or the scorer, and the unchanged harness is scored twice before any arm runs.
- **A spend gate and a ledger you can replay.** Every call reserves against the cap first;
  every attempt, refused or crashed included, is a ledger row, and `replay` recomputes every
  decision with no inference.
- **Someone else's harness, an operator in the loop.** Targets, benchmarks and proposers are
  adapters found by name; a person answers reviews and releases, by command or by agent.

## Install

From a clone, with [uv](https://docs.astral.sh/uv/) and Python 3.12 or later: `uv sync`. There
is no package on PyPI yet. The core needs only `pydantic` and `pyyaml`; the LAB judge's client
is an extra (`uv sync --extra anthropic`). The hermes, pi and openclaw targets run their agent
under the macOS sandbox; on Linux `sandbox: auto` runs it unconfined ([security](SECURITY.md)).

Before 1.0, names and config keys may change.

## Status

Each part carries one of five statuses: run live, run on live records, proved offline,
declared only, planned. In short:

- **Run live**: the workflow climb on `hermes` with `lab` and `terminal_bench`; the
  `claude_code` and `replay` proposers; the `pi` and `openclaw` targets in mode `workflow`; the
  `episodes` benchmark's file tasks; the race, case-level noise and the held-out split; and a
  climb on hermes's own source through to a draft upstream pull request.
- **Proved offline**: interactive and auto steering, the other search strategies, the red and
  blue routes, the operator commands and skills, and the `rlm` target.
- **Declared only or planned**: the `subagent` and `hook` axes, a first red run against a real
  target, the ratchet as one command.

The full table, with evidence for each row, is [docs/status.md](docs/status.md).

## Documentation

- [docs/index.md](docs/index.md): the map, with a starting point for each kind of reader.
- [Climb hermes](docs/guides/quickstart-hermes.md): the path for a coding agent at a shell.
- [The reference](docs/index.md#reference): every config key, command, run-directory field and
  closed vocabulary, checked against the code by `tests/docs`.
- [llms.txt](llms.txt): every page in one line, for an agent's context.

## Contributing, security, licence

- [CONTRIBUTING.md](CONTRIBUTING.md): the checks, and what to edit to add an adapter.
- [SECURITY.md](SECURITY.md): how to report a vulnerability, and what the sandbox does not hold.
- [CHANGELOG.md](CHANGELOG.md): what each version holds.
- MIT; see [LICENSE](LICENSE).
