# auto-hillclimb

![auto-hillclimb: climb your own hill](docs/assets/repo-hero.png)

An auto hill-climb loop for agent harnesses: it makes "did this change help?" a capped,
recorded answer that clears the noise or says it did not.

An agent harness is everything around a model that makes it an agent: its instructions, tool
descriptions, settings and code. A proposer writes candidate changes; the loop checks each
against a declared surface, scores it beside an unchanged control on a frozen benchmark, and
keeps it only if it clears the noise of two identical runs, and then a held-out set when the
benchmark has one, under a hard spend cap. A winner no held-out set confirmed is never
released. It does not promise a better harness. It makes the attempt honest.

Before 1.0, names and config keys may change.

## Hand it to your coding agent

Open a clone in Claude Code, Codex or hermes and paste:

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

## Or run it yourself, offline

```bash
git clone https://github.com/interstellarninja/auto-hillclimb && cd auto-hillclimb
uv sync
uv run auto-hillclimb run examples/fake_climb.yaml
```

A fake target whose harness is one text file, a fake benchmark that looks for keywords, and a
fake proposer: two epochs, six arms (three refused by the loop), a held-out check, no network,
play money. It prints the scoreboard:

```
terminal   reported: a winner cleared the noise reading
winner     v2 (e2-a1)
versions   v0 (base), v1 (e1-a1), v2 (e2-a1)
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.5060 of $1.00   (agent $0.4600, judge $0.0460, proposer $0.0000)

arm          parent  epoch  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    6      0.1111  -        2/16      0.0660
e1-a3        base    1      check     refused   0      -       -        0/0       0.0000  outside the surface: scorer.py
e1-a1        base    1      full      scored*   6      0.5000  +0.3889  8/16      0.0660  Ask for citations
e2-a1        e1-a1   2      full      scored*   6      0.7778  +0.6667  12/16     0.0660  Ask for worked steps
...
```

Then:

```bash
uv run auto-hillclimb report runs/fake-climb     # the scoreboard again
uv run auto-hillclimb replay runs/fake-climb     # recompute every decision, no inference
```

The walk-through is [your first climb](docs/guides/first-climb.md).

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

## Concepts

- A **climb** is one declared run: a target, a benchmark, a proposer, a surface and a cap
  ([vocabulary](docs/concepts/vocabulary.md), [state machine](docs/concepts/state-machine.md)).
- An **arm** is one candidate change, refused if it leaves the surface
  ([action space](docs/concepts/action-space.md)).
- The **noise reading** and the **held-out set** are the bars a winner must clear
  ([selection](docs/concepts/selection.md), [frozen evaluation](docs/concepts/frozen-evaluation.md)).
- The **spend cap** is held at one choke point, across resumes ([spend](docs/concepts/spend.md)).
- **Steering** says who answers at propose, select and release; the **mode** says how the
  target is exercised in each cell: one task (`workflow`) or a conversation with a simulated
  user (`interactive`) ([steering and run modes](docs/concepts/steering.md#run-modes)).

## Status

Each part carries one of five statuses: run live, run on live records, proved offline,
declared only, planned. In short:

- **Run live**: the workflow climb on the `hermes` target with `lab` and `terminal_bench`, the
  `claude_code` and `replay` proposers, frozen hashes; in [pre-flight 1](docs/notes/preflight-1.md),
  the `pi` and `openclaw` targets in mode `workflow`, the `episodes` benchmark's file tasks, the
  hard gates on the trajectory facts, and a climb on hermes's own source through to a draft
  upstream pull request; the race, case-level noise and the held-out split run live (private
  harness).
- **Run on live records**: replay, priors, failure routing.
- **Proved offline**: interactive and auto steering (scripted, and the model owner and driver
  with a fake model client), `widen`, the other topologies, the red and blue routes, the
  operator commands and skills, the operator proposing (`proposer: operator`,
  marked and held to held-out), `claude_code` composing, reflecting and writing attacks (against
  a stand-in), issues as cases (`import-issues`); run mode `interactive` with a golden user or
  an AI user (the fake target; hermes, pi and openclaw against stand-ins, each real program
  probed with a fake key); run mode `auto` (the fake target's loop with every nested call
  metered; hermes, pi and openclaw each running its own loop as one metered cell) and the `rlm`
  target (a recursive language model); the `tool_text` axis on hermes; LAB `readable_copies`. Red against real targets is built and never run; the
  ratchet by hand is proved offline by parts.
- **Declared only**: `Climb.scenario`; the `subagent` and `hook` axes.
- **Planned**: the model owner and driver run live, a first red run against a real target, a
  failure classifier that calls a model, the ratchet as one command.

The full table, with evidence for each row, is [docs/status.md](docs/status.md).

## Results

Pre-flight 1: a climb on hermes's own source found a change confirmed on held-out, opened as
the draft pull request
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647);
full record in [docs/notes/preflight-1.md](docs/notes/preflight-1.md).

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
