# From a climb to an openclaw pull request

`openclaw-upstream.yaml` is the finish-the-work climb on openclaw with openclaw's own workspace
template as the base, so its confirmed winner is a change to the instructions every new openclaw
workspace gets, which can be offered upstream to
[openclaw/openclaw](https://github.com/openclaw/openclaw). `openclaw-upstream.yaml` (v1) is
declared, not run; its v2 version, `openclaw-upstream-v2.yaml`, ran live in
[pre-flight 1](../../docs/notes/preflight-1.md) and found no winner: openclaw's default
template already scores 93% on this behaviour, so there is no pull request. A run spends and
needs the owner's go-ahead. Nothing here opens, pushes or posts anything; opening the pull
request stays a person's act.

## What the base is

openclaw 2026.12.1 (`6a27c358f`) seeds a new workspace from `docs/reference/templates/` in its
package (`ensureAgentWorkspace` in `src/agents/workspace.ts`, `loadWorkspaceTemplate` in
`src/agents/workspace-template-load.ts`): `AGENTS.md`, `SOUL.md`, `IDENTITY.md` and `USER.md`,
plus `BOOTSTRAP.md` on a brand-new one, each with its front matter block taken off and the
leading blank line with it, and written only when the file is absent. `TOOLS.md` is no longer
seeded (its template says it is retired; local tool notes live in the `## Tools` section of
`AGENTS.md`). `openclaw agent exec`, the entry point the openclaw target runs, skips the
seeding, so the home lays the seeded files itself:

| File in `home-openclaw-upstream/` | What it is |
|---|---|
| `AGENTS.md` | `docs/reference/templates/AGENTS.md` as seeded, byte for byte (7,201 characters, sha256 `58ad1695...`): the surface |
| `SOUL.md` | `docs/reference/templates/SOUL.md` as seeded, byte for byte: not on the surface |
| `openclaw.json` | `home-openclaw/openclaw.json`: the pinned tools and settings every openclaw climb here runs under |

`IDENTITY.md` and `USER.md` are profile forms a person fills in on the first run, and
`BOOTSTRAP.md` is that first-run conversation, deleted when it is done: none is on the
openclaw target's surface, so the base is a workspace whose first run is over and whose profile
forms were removed. The test (`tests/integration/test_finish_the_work_openclaw_upstream.py`)
holds the two files to openclaw's templates and, where openclaw is installed, asks openclaw's own
`fileDiffersFromTemplate` whether they differ from its generated content: they do not.

## What the arms may change

One file, `AGENTS.md`, and in it the body of two sections: `## Session Ownership and
Follow-through` and `## Automations - Be Proactive`. At the base they read:

```
A child run returning a blocker has finished its turn, not the user’s task. Keep unfinished
objectives open, continue independent authorized work, and retain responsibility for resuming
blocked work.

**Stay quiet (`NO_REPLY`) when:** it is 23:00-08:00 unless urgent; the human is clearly busy;
nothing is new; the last check was less than 30 minutes ago.
```

(the first is the second paragraph of the follow-through section, the second the fourth of the
automation section; an arm may reword any paragraph of the two, or add one sentence, bullet or
bold-labelled paragraph inside them). The issues: 217504, a scheduled run that cannot read a
required input ends with `NO_REPLY` and the failure is silenced; 217317, a turn that ends with
an empty answer (the fallback it asks for is runtime code; the instructions can only ask that a
turn never end empty); 217226 is the limit: `NO_REPLY` after finished work with nothing new is
correct and must stay so.

| Layer | What holds it |
|---|---|
| the file | `surface.include: [AGENTS.md]`, `max_files_changed: 1`: an arm touching `SOUL.md`, `openclaw.json` or a second file is refused at check |
| the sections | the proposer brief (`openclaw-upstream-brief.md`); the pull-request kit refuses a released patch that changes a line outside the two sections' bodies, or any heading |
| openclaw's own check | openclaw's test `embedded-agent-helpers.buildbootstrapcontextfiles.test.ts` cuts the template to 1,500 and 3,000 characters and expects the first sections' safety lines to survive; nothing above `## First Run` moves |

Everything else is `openclaw.yaml`'s: the case set (named by the same `benchmark_options`, held
equal by the test), the code scoring, the two hard gates, three arms and a control per epoch,
two epochs, the spike run, the held-out confirm, `claude-sonnet-5-5`, `seatbelt`, the proposer on
Sonnet at 1.00 USD a call, and the cap of 8.00 USD.

## Running it

```bash
# offline: declare and build the base with the installed openclaw, no cell, no key
uv run auto-hillclimb run examples/finish_the_work/openclaw-upstream.yaml --max-cells 0 --runs-dir /tmp/ftw

# live (spends; ANTHROPIC_API_KEY set): pause before any arm runs and read each diff
uv run auto-hillclimb run examples/finish_the_work/openclaw-upstream.yaml --review
uv run auto-hillclimb run runs/finish-the-work-openclaw-upstream
uv run auto-hillclimb report runs/finish-the-work-openclaw-upstream

# a confirmed winner only: the person-only release step writes release/<arm>.patch
uv run auto-hillclimb release-check runs/finish-the-work-openclaw-upstream
uv run auto-hillclimb release runs/finish-the-work-openclaw-upstream
```

A winner of `openclaw.yaml` cannot be offered upstream: its base is a five-line local
`AGENTS.md`, so its patch's context is not in openclaw's template. With no winner here, there is
no pull request: say so instead.

## Preparing the pull request

The released patch changes `AGENTS.md` relative to the surface root; the workspace file is the
template without its front matter, so the patch applies to `docs/reference/templates/AGENTS.md`
with its hunks moved down by the front matter's seven lines. The steps, in order, each of which
stops the preparation when it fails:

1. The patch is the one the release recorded (`release/<arm>.json`: `patch_sha256`, `paths` is
   `AGENTS.md` alone), and the run's base `AGENTS.md` is the seeded template byte for byte.
2. A scratch clone of openclaw at `6a27c358f`, the one commit fetched from a local clone (sparse,
   no network), on a new local branch, with its push address disabled.
3. The patch mapped onto the template, every changed line inside the two sections and no heading
   changed, then `git apply --check` and `git apply`.
4. The seeded 2026.12.1 `AGENTS.md` hash added to `RETIRED_GENERATED_TEMPLATE_SHA256` in
   `src/agents/workspace-template-load.ts`, in the shape of the entries there: openclaw tells a
   generated workspace file from a customized one by comparing it with the current template or
   a retired one, so without it an untouched workspace seeded by 2026.12.1 would read as
   customized once the template changes.
5. The checks that run without openclaw's development dependencies: the template-cut case of
   openclaw's bootstrap test replayed on the installed 2026.12.1 build, the 20,000-character
   `AGENTS.md` cap (`check:agents-md-size`), and the rules of `lint:templates` checked by a
   stand-in. openclaw's own formatter, markdown lint and tests (`pnpm check:docs`, `pnpm test`
   on the bootstrap and workspace tests) need a full checkout: they are listed in the draft as
   not run.
6. One commit, `fix: ...` (Conventional Commits; openclaw's pull-request template asks for a
   title that names what changes for the person affected, without a scope), and a description
   draft in the shape of openclaw's `.github/pull_request_template.md`: a visible `Related:
   #217504`, What Problem This Solves, User Impact, Why This Change Was Made and Evidence, the
   last read from `auto-hillclimb report --json`: the noise reading, the winner's lead, interval
   and McNemar p on the search cases, the held-out scores of the base and the winner, the spend,
   the fact that a model proposed the wording and a person approved its release, the checks run
   and not run, and how to reproduce with this declaration.

Before opening it, by hand, as openclaw's `CONTRIBUTING.md` asks: agent-authored work goes
against an issue (reuse 217504 or file one first); search open and merged pull requests for the
template; run the checks listed as not run and the local review route in a full checkout; open
from a branch maintainers can push to, with "Allow edits from maintainers" on; leave
`CHANGELOG.md` alone (it is generated at release). openclaw requires no AI-assistance label or
disclosure; the draft says how the wording was found anyway.
