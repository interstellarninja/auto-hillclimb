# From a climb to a hermes pull request

`hermes-upstream.yaml` is the finish-the-work climb with hermes's own source on the surface
instead of a local `SOUL.md`, so its confirmed winner is a change to hermes itself that can be
offered upstream to [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent).
Run live in [pre-flight 1](../../docs/notes/preflight-1.md): a winner confirmed on held-out
became the draft pull request
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647).
A run spends and needs the owner's go-ahead. Nothing here opens, pushes or posts anything;
opening the pull request stays a person's act.

## What the arms may change

One file, `agent/prompt_builder.py` at upstream `e7111ebe0b`, and in it one constant:
`TASK_COMPLETION_GUIDANCE`, the `# Finishing the job` block. It is the only guidance about
finishing a task that hermes sends every model that has tools (`_guidance_parts` in
`agent/system_prompt.py`). At the base it reads:

```
# Finishing the job
When the user asks you to build, run, or verify something, the deliverable is a working artifact
backed by real tool output — not a description of one. Do not stop after writing a stub, a plan,
or a single command. Keep working until you have actually exercised the code or produced the
requested result, then report what real execution returned.
If a tool, install, or network call fails and blocks the real path, say so directly and try an
alternative (different package manager, different approach, ask the user). NEVER substitute
plausible-looking fabricated output (made-up data, invented file contents, synthesised API
responses) for results you couldn't actually produce. Reporting a blocker honestly is always
better than inventing a result.
```

The line that tells a model not to end its turn on an announced next step ("Never end your turn
with a promise of future action") is in `TOOL_USE_ENFORCEMENT_GUIDANCE`, which hermes sends only
to model names matching a list of families: Claude models and aliased or custom model names
never get it. That is the prompt-side half of issue 167188; issue 167158 is a task left
unfinished and settled as complete. The climb asks whether a small edit to the universal block
makes the agent finish the work, or say plainly what is unfinished, on every model.

| Layer | What holds it |
|---|---|
| the file | `surface.include: [hermes-src/agent/prompt_builder.py]`, `max_files_changed: 1`: an arm touching `SOUL.md`, another hermes file or a second file is refused at check |
| the constant | the proposer brief (`upstream-brief.md`); the pull-request kit refuses a released patch that changes any line outside the constant and the comment above it |
| hermes's own tests | `source_tests`: `tests/agent/test_prompt_builder.py`, `test_system_prompt.py`, `test_run_agent.py` run against each arm's copy-on-write clone (about 40 seconds, no key) before it may run |
| the base | `home-hermes-upstream/`: hermes's stock persona (`DEFAULT_SOUL_MD`, what a fresh install seeds), so the base arm is the agent a hermes user gets; the shared `home-hermes/` persona tells the agent to "state an assumption and carry on", which no upstream user has |

Everything else is `hermes.yaml`'s: the 18 frozen cases, the code scoring, the two hard gates,
three arms and a control per epoch, two epochs, the 4-case spike run, the held-out confirm on 6
cases of unseen families, `claude-sonnet-5-5`, `seatbelt`, the proposer on Sonnet at 1.00 USD a
call, and the cap of 8.00 USD (164 cells x 0.03 + 2.00 = 6.92 USD estimated).

## Running it

```bash
# once: hermes at the pinned commit, beside (not over) the default export other climbs use
uv run auto-hillclimb target fetch hermes --ref e7111ebe0b --from <a hermes-agent checkout>
export AUTO_HILLCLIMB_HERMES_PYTHON=...       # the three lines the fetch prints
export AUTO_HILLCLIMB_HERMES_EXPORT=...
export AUTO_HILLCLIMB_HERMES_TEST_PYTHON=...

# offline: declare and build the base from the pinned export, no cell, no key
uv run auto-hillclimb run examples/finish_the_work/hermes-upstream.yaml --max-cells 0 --runs-dir /tmp/ftw

# live (spends; ANTHROPIC_API_KEY set): pause before any arm runs and read each diff
uv run auto-hillclimb run examples/finish_the_work/hermes-upstream.yaml --review
uv run auto-hillclimb run runs/finish-the-work-hermes-upstream
uv run auto-hillclimb report runs/finish-the-work-hermes-upstream

# a confirmed winner only: the person-only release step writes release/<arm>.patch
# (the three AUTO_HILLCLIMB_HERMES_* variables still set, as for the run)
uv run auto-hillclimb release-check runs/finish-the-work-hermes-upstream
uv run auto-hillclimb release runs/finish-the-work-hermes-upstream
uv run auto-hillclimb decide runs/finish-the-work-hermes-upstream release=approve --request-id release-1
uv run auto-hillclimb release runs/finish-the-work-hermes-upstream
```

Keep the three variables set in every shell that runs, resumes, checks or releases this
climb: `target fetch` links the default paths to the fetched ref only where no real folder is
there, so without them another hermes on this machine may be read. `decide` only on the
person's yes to the release ask and the patch.

A live run needs `ANTHROPIC_API_KEY`, the cap above, and the owner's go-ahead. With no winner
(nothing beat the noise reading, or the held-out set did not confirm it), there is no pull
request: say so instead.

## Preparing the pull request

The released patch's paths are relative to the surface root (`hermes-src/agent/...`), so it
applies to a hermes checkout with `git apply -p2`. The line `release` prints
(`git -C <surface root> apply ...`) does not fit: the surface root is the climb's home
folder, which holds no `hermes-src/`. The steps, in order, each of which stops the
preparation when it fails:

1. The patch is the one the release recorded (`release/<arm>.json`: `patch_sha256`, `paths`),
   and every changed line is inside `TASK_COMPLETION_GUIDANCE` or the comment above it.
2. A fresh scratch clone of hermes at `e7111ebe0b`, fetched from a local clone (no network), on
   a new local branch, with its push address disabled.
3. hermes's prompt snapshot (`tests/fixtures/prompt_surface/`) is rendered at the base and must
   equal the committed one byte for byte; then `git apply --check`, `git apply`, and the
   snapshot is rendered again and committed with the change, as hermes's `AGENTS.md` requires
   of any change to the stock system prompt (merging it needs a hermes-agent-core approval).
   On macOS hermes's render script pins `sys.platform` in a child process and stops there; the
   kit runs the same child with the platform's data loaded first, and step 3's base check is
   what shows the render is faithful. `tests/ci/test_prompt_surface.py` runs on hermes's Linux
   CI.
4. hermes's `ruff check` on the file, and its tests for the prompt builder, the system prompt
   and the agent (about 40 seconds), with no key.
5. One commit, `fix(agent): ...` (Conventional Commits, as hermes's `CONTRIBUTING.md` asks),
   and a description draft in the shape of hermes's `.github/PULL_REQUEST_TEMPLATE.md`: what
   changed and why, the linked issues (as "Refs", since the change is the prompt-side half of
   167188 and does not touch compaction for 167158), the snapshot regeneration, how to test,
   and the evidence read from `auto-hillclimb report --json`: the noise reading, the winner's
   lead and interval on the search cases, the held-out scores of the base and the winner, the
   spend, the fact that a model proposed the wording and a person approved its release, and
   how to reproduce with this declaration.

Before opening it, by hand: search hermes's open and merged pull requests for the topic (its
`CONTRIBUTING.md` asks for this; `gh search prs --repo NousResearch/hermes-agent "<words>"`),
run hermes's own checks in the clone (`scripts/check --commit HEAD`, with a local `main` at
the base commit so it checks only the change), read the snapshot diff, then push the branch
from your own fork. The description quotes every sentence the patch adds, gives the lead
against the base (not against the epoch's control or its previous step), and says the set is
small (12 search and 6 held-out cases here). The [upstream-pr](../../.claude/skills/upstream-pr/SKILL.md)
skill holds the whole path.
