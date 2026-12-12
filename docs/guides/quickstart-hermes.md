# Quickstart: climb hermes

Written for a coding agent (or a person) handed this repository and the words "improve hermes
on these tasks", to follow top to bottom from a shell. Every step is one command with an exit
code that says what happened, and `status`, `report`, `replay`, `asks` and `doctor` take
`--json` ([JSON output](../reference/json-output.md)). Terms are in the
[vocabulary](../concepts/vocabulary.md); every command and flag is in
[the command line](../reference/cli.md).

The exit codes a script branches on ([all of them](../reference/cli.md#exit-codes)):

| Code | Read it as |
|---|---|
| 0 | done: the climb reported with nothing to answer, or paused with nothing to answer |
| 1 | the climb ended `stopped` or `failed`: read `report` |
| 2 | refused: one line on standard error says why; nothing was spent |
| 6 | waiting on a person: answer the asks, then resume |
| 7 | `status --wait` timed out: still running, wait again; or paused, run its `next` line |
| 8 | `doctor`: something is missing; each failing line names its fix |

## 1. Rehearse the whole loop offline

The same loop on the fake target first: no network, no key, no spend. From a clone:

```bash
uv sync
```

Every command below runs through `uv run`, which uses the clone's environment without
activating it.

Save this declaration as `climb.yaml` at the clone's root. The fake target's harness is one
text file; the fake proposer writes the two arms listed, so the rehearsal is the same every
time.

```yaml climb
id: quickstart
target: fake
benchmark: fake
proposer: fake
reward_id: criterion_pass_rate
arms_per_epoch: 2

surface:
  kind: prompt
  root: examples/fake_harness
  include: ["prompt.txt"]
  max_files_changed: 1

budget:
  cap_usd: 1.00
  max_epochs: 1
  case_timeout_s: 5
  trials: 2
  concurrency: 4
  cell_estimate_usd: 0.011

benchmark_options:
  path: examples/fake_bench/cases.yaml

proposer_options:
  epochs:
    - - append: {prompt.txt: "Always cite sources."}
        manifest: {changes: "Ask for citations", provenance: "quickstart"}
      - append: {prompt.txt: "Be concise."}
        manifest: {changes: "Ask for brevity", provenance: "quickstart"}
```

Then run the loop. Each line's comment is the exit code it gives here.
`tests/docs/test_docs.py` runs this block, in order, on every change.

```bash offline
uv run auto-hillclimb doctor                                   # exit 0|8
uv run auto-hillclimb interactive climb.yaml --runs-dir runs   # exit 6
uv run auto-hillclimb status runs/quickstart --wait --timeout 60  # exit 6
uv run auto-hillclimb asks runs/quickstart --json              # exit 0
uv run auto-hillclimb decide runs/quickstart epoch-1.e1-a1=approve "epoch-1.e1-a2=refuse:shorter loses the citations" --request-id review-1  # exit 0
uv run auto-hillclimb decide runs/quickstart epoch-1.e1-a1=approve "epoch-1.e1-a2=refuse:shorter loses the citations" --request-id review-1  # exit 0
uv run auto-hillclimb interactive runs/quickstart              # exit 6
uv run auto-hillclimb status runs/quickstart --json            # exit 0
uv run auto-hillclimb decide runs/quickstart release=approve --request-id release-1  # exit 0
uv run auto-hillclimb release runs/quickstart                  # exit 0
uv run auto-hillclimb report runs/quickstart --json            # exit 0
```

What each step is for:

1. `doctor` reads the machine: Python, uv and free disk here; a target's environment, Node
   and key with `--target`. Exit 8 means a line says `FAIL`, and the line after it is the
   command that fixes it.
2. `interactive` runs the baseline, the noise reading and the first epoch's proposer call,
   then stops before running any arm: exit 6, two arms to review.
3. `status --wait` is what to call while a climb runs in the background: it returns when the
   climb ends, waits on a person, or stops; its `next` line is the command that moves it on.
4. `asks --json` lists what waits, each ask with its `summary`; the diffs are under
   `runs/quickstart/arms/<arm>/patch.diff`.
5. `decide` answers. Several answers are all recorded or none; with `--request-id`, a retry of the
   same call (the next line) writes nothing and says so.
6. `interactive runs/quickstart` resumes from the run directory alone, runs the approved arm,
   selects and confirms the winner on the held-out set, and asks whether to release it: exit 6,
   because only a person answers that ask.
7. A person approves the release; `approve` then writes `release/<arm>.patch` and prints
   the command that applies it (`git -C <surface root> apply <patch>`: the patch's paths are
   relative to the surface root; a climb on hermes's own source applies otherwise,
   [section 7](#7-climb-hermess-own-source)). Applying it stays a person's act. In this rehearsal the
   surface is the repository's shared `examples/fake_harness`: read the patch, do not apply
   it, or the README's example no longer starts from its documented base.
8. `report --json` is the record: the declaration, the state, every attempt and the spend by
   role against the cap.

## 2. Fetch hermes

hermes's version is a fact about this machine, never written in a declaration. `target fetch`
exports hermes at a ref into `~/.cache/auto-hillclimb/targets/hermes/<ref>/` with its own
environment and test environment, and links the paths the hermes target looks for
([the command line](../reference/cli.md#auto-hillclimb-target-fetch)). It needs the network
and calls no model. The version the hermes adapter was proved on was not written down, so
`--ref` is required for hermes: give a tag or commit of hermes. Only that one commit is
fetched. Measured for `--ref e7111ebe0b`: the source is 372 MB at rest and its phase peaks at
about 0.45 GB, four minutes here, most of it resolving the short commit id from the history's
commits (a tag or a full commit id skips that step); the two environments add about 350 MB
(the [hermes target's notes](../../src/auto_hillclimb/adapters/targets/hermes/CLAUDE.md)), so
about 0.7 GB at rest. Each phase (source, environment, test environment) is said on standard
error as it starts.

Export the three lines the fetch prints before anything else, as its `next` line says:

```bash
uv run auto-hillclimb target fetch hermes --ref REF
export AUTO_HILLCLIMB_HERMES_PYTHON=...        # the three export lines the fetch printed
export AUTO_HILLCLIMB_HERMES_EXPORT=...
export AUTO_HILLCLIMB_HERMES_TEST_PYTHON=...
uv run auto-hillclimb doctor --target hermes --benchmark fake --proposer claude_code
```

`target fetch` links the default paths under the cache to what it fetched only where no real
folder is there already. With an earlier install, or after you fetch a second ref, the
defaults are not this ref, so export the three lines it printed, in every shell that runs,
resumes or releases this climb (`run`, `interactive`, `release-check`, `release`, `widen`):
each then reads the hermes the climb ran on. They are paths on this machine, never a secret
and never written in a declaration.

Run `doctor` until it exits 0. With `--proposer claude_code` it also checks that the `claude`
program the proposer runs is on PATH; log in to it once yourself (`claude`), because doctor
never starts it. It checks the key variable by name (`ANTHROPIC_API_KEY`, or
`OPENAI_API_KEY` with `--provider openai`) and never prints a value. Set the key in the
shell yourself (`export ANTHROPIC_API_KEY=...`, typed by the person who owns it); never write
it in a file in this repository.

What else a live climb needs on this machine: [uv](https://docs.astral.sh/uv/) (the fetch
installs Python 3.14 for hermes's own environment through it), the network for the fetch and
the model calls, about 1 GB free where the export goes (`doctor` reads it there), and the `claude` program on PATH, logged in. hermes
runs under the macOS sandbox; on Linux `sandbox: auto` runs it unconfined
([security](../../SECURITY.md)), so declare `sandbox: seatbelt` there to refuse instead.

## 3. Declare the climb

Four things go in one folder (the clone's root here): the harness's starting files, the
cases, a brief for the proposer and the declaration. A first climb is small: one epoch, two
arms, a cap you can afford to lose.

- `home/`: hermes's `SOUL.md` and `config.yaml` as the hermes target pins them
  ([bundled adapters](../reference/adapters.md#hermes-target)). Copy them:
  `cp -r examples/lab_hermes/home home`. The declaration's `target_options.model` (and
  `provider`) overrides the `model` section of `home/config.yaml`: this climb runs on
  `claude-haiku-5-5` whatever the home says.
- `cases.yaml`: the tasks the harness should get better at, as a fake benchmark file. A
  criterion passes when its keyword is in the answer, ignoring case
  ([the fake benchmark](../reference/adapters.md#fake-benchmark);
  `examples/fake_bench/cases.yaml` is a whole one). Keep at least one `held_out` case.
  The three below are **placeholders that cannot score**: a fake benchmark case stages no
  file, and this home's `SOUL.md` works from documents in the working folder and answers in
  two or three sentences, so there is no notice to summarise and no reason for `source:` to
  appear. Replace them with your own tasks, each with its material in the prompt and a
  keyword a good answer contains, before the first paid climb:

  ```yaml
  cases:
    - {id: c1, split: full, prompt: "Summarise the notice period.", criteria: [{id: cites, keyword: "source:"}]}
    - {id: c2, split: full, prompt: "List the deadlines.", criteria: [{id: cites, keyword: "source:"}]}
    - {id: h1, split: held_out, prompt: "Explain the cure period.", criteria: [{id: cites, keyword: "source:"}]}
  ```

- `brief.md`: what the proposer is to try, and the output contract it must keep
  ([write a proposer brief](proposer.md#write-a-proposer-brief)). One for a `SOUL.md`
  surface sits beside the home: `cp examples/lab_hermes/soul-brief.md brief.md`.
- `climb-hermes.yaml`: the declaration below.

```yaml climb
id: hermes-quickstart
target: hermes
benchmark: fake
proposer: claude_code
reward_id: criterion_pass_rate
arms_per_epoch: 2

surface:
  kind: hermes_home
  root: home
  include: [SOUL.md]
  max_files_changed: 1

budget:
  cap_usd: 2.00
  max_epochs: 1
  case_timeout_s: 300
  trials: 2
  concurrency: 2
  cell_estimate_usd: 0.05
  cell_ceiling_usd: 0.10
  proposer_estimate_usd: 0.50

target_options:
  model: claude-haiku-5-5
  max_agent_cost_usd: 0.08

benchmark_options:
  path: cases.yaml

proposer_options:
  model: sonnet
  max_budget_usd: 0.50
  prompt_path: brief.md
```

## 4. Look before you spend

Two cheap looks first, in their own runs folder, so the climb below starts clean:

```bash
uv run auto-hillclimb run climb-hermes.yaml --max-cells 0 --runs-dir looks  # free: declares, builds the base, no cell, no key used
uv run auto-hillclimb run looks/hermes-quickstart --max-cells 1             # one cell: about 0.02 USD on sonnet, less on haiku
uv run auto-hillclimb report looks/hermes-quickstart
```

The first is refused (exit 2, one line on why) if the declaration, the home or the cases do
not hold up, and spends nothing. The second runs one baseline cell and pauses: read its
answer and score under `looks/hermes-quickstart/` and check that a case can pass at all.

## 5. Run, wait, answer, resume

These spend money, under the cap. Start the climb in the background (its output goes to
`interactive.log`) and wait on it:

```bash
uv run auto-hillclimb interactive climb-hermes.yaml --runs-dir runs > interactive.log 2>&1 &
uv run auto-hillclimb status runs/hermes-quickstart --wait --timeout 3600
uv run auto-hillclimb asks runs/hermes-quickstart --json
uv run auto-hillclimb decide runs/hermes-quickstart epoch-1.e1-a1=approve --request-id review-1
uv run auto-hillclimb interactive runs/hermes-quickstart > interactive.log 2>&1 &
uv run auto-hillclimb status runs/hermes-quickstart --wait --timeout 3600
```

On exit 6, show the person the asks (`asks --json`) and the diffs, and record their answers
with `decide`; never answer a review or a release for them. On exit 7, wait again. To stop
everything under the runs folder, `uv run auto-hillclimb halt --runs-dir runs --reason TEXT`: a
paused climb then does not resume until a person runs
`uv run auto-hillclimb halt --runs-dir runs --clear`.

This climb needs no extra: `uv run --extra anthropic` is needed only with the LAB benchmark,
whose judge calls the model through the `anthropic` client.

## 6. Read the result

```bash
uv run auto-hillclimb report runs/hermes-quickstart
uv run auto-hillclimb report runs/hermes-quickstart --json
```

The scoreboard names the terminal and the winner, if one cleared the noise reading and the
held-out set. A winner's change is released only when a person answers the release ask and
`release` writes its patch:

```bash
uv run auto-hillclimb release-check runs/hermes-quickstart
uv run auto-hillclimb decide runs/hermes-quickstart release=approve --request-id release-1
uv run auto-hillclimb release runs/hermes-quickstart
```

`decide` only on the person's yes, after they read the ask's summary and the patch. This
climb's surface is `home/`, so the line `release` prints (`git -C home apply ...`) applies it.

## 7. Climb hermes's own source

A change to your own `SOUL.md` helps you; a change to hermes's own source can be offered to
its maintainers. `examples/finish_the_work/hermes-upstream.yaml` is that climb, run live in
[pre-flight 1](../notes/preflight-1.md): the arms may edit one constant in hermes's
`agent/prompt_builder.py`, hermes is pinned to one upstream commit, and its own tests gate each
arm. Its page is [from a climb to a hermes pull request](../../examples/finish_the_work/upstream-pr.md).

```bash
uv run auto-hillclimb target fetch hermes --ref e7111ebe0b
export AUTO_HILLCLIMB_HERMES_PYTHON=...        # the three lines this fetch printed
export AUTO_HILLCLIMB_HERMES_EXPORT=...
export AUTO_HILLCLIMB_HERMES_TEST_PYTHON=...
uv run auto-hillclimb run examples/finish_the_work/hermes-upstream.yaml --max-cells 0 --runs-dir /tmp/ftw
uv run auto-hillclimb run examples/finish_the_work/hermes-upstream.yaml --review
uv run auto-hillclimb run runs/finish-the-work-hermes-upstream
uv run auto-hillclimb report runs/finish-the-work-hermes-upstream
```

The `--max-cells 0` line declares the climb and builds its base from the export, with no cell
and no key; the next three spend (about 7 USD is the declared estimate, under its 8 USD cap).
Keep the three variables set through the release: `release-check`, `release` and `widen` on
this run directory read the same hermes. Then:

- **The printed apply line does not fit.** `release` prints `git -C <surface root> apply`, but
  this surface root is the climb's home folder and holds no `hermes-src/`. Apply the patch to a
  fresh hermes clone at the fetched commit (the `commit` in `fetched.json` under the fetch's
  folder), from the clone's root: `git apply -p2 <run_dir>/release/<arm>.patch`, where `-p2`
  drops `a/hermes-src/`.
- **A pull request is a public act.** The [upstream-pr](../../.claude/skills/upstream-pr/SKILL.md)
  skill is the path: hermes's own tests and lint in that clone, a duplicate search, a
  description that quotes every added sentence and reads the lead against the base, a draft,
  and nothing posted without the person's yes to the full text.
