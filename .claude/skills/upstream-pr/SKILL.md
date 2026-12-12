---
name: upstream-pr
description: Turn a confirmed auto-hillclimb winner into a draft pull request on the harness's own upstream repository - release the patch (person-only approval), apply it to a fresh clone at the exact commit the climb ran on, run the harness's own tests, follow its CONTRIBUTING (search duplicates, open an issue first where required), and write a description with the evidence (noise reading, lead, held-out confirmation, cost, how to reproduce). Use when asked to upstream, contribute, send or open a PR for a climb's winner, or to draft the PR text or issue for it. Nothing is posted without the person's explicit yes on the full text.
---

# From a confirmed winner to an upstream pull request

A winner is a change to the harness that cleared the noise reading and the held-out set on
one case set. Upstreaming it is a public act in someone else's repository: every step that
writes outside this machine waits on the person.

## Rules

- **Only a confirmed, released winner.** `release` must have written the patch on a person's
  approval. No winner, a lead inside the noise, or a winner with no held-out score is not
  upstreamed: report it as it is.
- **Nothing public without an explicit yes.** Show the person the full text of each issue,
  pull request and comment before it is posted, and post only on their yes to that text. A
  general "go ahead" earlier is not a yes to the text.
- **Draft first.** Open the pull request as a draft; the person marks it ready.
- **Their rules, not ours.** Follow the harness repository's CONTRIBUTING, templates, issue
  requirements, licence and sign-off rules exactly.
- **No keys, no private data.** The description, the patch and any attached record carry no
  key, no `.env`, no private paths, no names of private projects or people, and no case text
  that is not public. Link public issues; summarise private cases by count and family.
- **Honest evidence.** Quote numbers from `report --json`; say what the case set is and what
  it is not (a small set, one model, one surface). On a small set (a dozen search cases, a
  handful held out) say that the case rests on reproducible scores and the held-out
  confirmation, not on a significance test.

## Steps

### 1. Confirm and release (person only)

```bash
uv run auto-hillclimb report runs/<id> --json
uv run auto-hillclimb release-check runs/<id>       # 0 clear; 5 blocked: stop and report
uv run auto-hillclimb release runs/<id>             # prints the release ask
uv run auto-hillclimb decide runs/<id> release=approve --request-id release-1   # only on the person's yes
uv run auto-hillclimb release runs/<id>             # writes release/<arm>.patch
```

`release/<arm>.patch` has paths relative to the surface root; `release/<arm>.json` holds the
ask, the fingerprint and the hashes it was approved on
([run directory](../../../docs/reference/run-directory.md)).

On a hermes source climb (a surface under `hermes-src/`), keep the three
`AUTO_HILLCLIMB_HERMES_*` variables `target fetch` printed set for these commands, as for the
run, so each reads the hermes the climb ran on. The apply line `release` prints
(`git -C <surface root> apply`) does not fit such a surface; step 3 applies it.

### 2. Map the surface to the upstream repository

The surface root is where the climb's harness files lived (a home folder, a prompt folder, a
source tree). Find where those files live in the upstream repository. If the surface is the
person's own configuration and not a file the upstream repository ships, a pull request is
the wrong vehicle: stop and tell the person.

### 3. A fresh clone at the exact commit

The commit the climb ran on is the one `target fetch` printed and recorded in
`~/.cache/auto-hillclimb/targets/<name>/<ref>/fetched.json` (`commit`). Clone outside this
repository and outside the cache:

```bash
git clone <upstream url> /tmp/upstream-<name> && cd /tmp/upstream-<name>
git switch -c <topic-branch> <commit>
git apply --directory=<surface path in the repo> <run_dir>/release/<arm>.patch
git diff --stat
```

When the patch's paths carry a folder the repository does not have, strip it instead of
adding one: a hermes source patch names `a/hermes-src/agent/...`, so from the hermes clone's
root it is `git apply -p2 <run_dir>/release/<arm>.patch`. Check with `git apply --check`
first.

If the patch does not apply at that commit, stop: the climb's base was not that commit.
Then check how far upstream's default branch has moved; if the patched files changed since,
say so, rebase only with the person, and note it in the description (the evidence is from the
old commit).

### 4. Run the harness's own tests and lint

Run the test and lint commands the repository documents (its CONTRIBUTING, CI workflow,
Makefile or scripts), before and after the patch, in that clone. Record both results. A
failure the patch causes ends here; a failure present before it is named in the description.

For hermes: its tests for the files changed, and `scripts/check --commit HEAD` on the
committed change, with a local `main` branch at the base commit (`git branch -f main
<commit>`) so it checks the change against the base. If the repository regenerates a snapshot
or fixture when the changed text moves (hermes's prompt snapshot does), regenerate it as its
`AGENTS.md` says and commit it with the change.

### 5. Read CONTRIBUTING and search for duplicates

- Read `CONTRIBUTING.md`, the pull request and issue templates, and the CI checks.
- Search open and closed issues and pull requests for the same change or problem
  (`gh search issues --repo OWNER/REPO "<words>"`, `gh search prs --repo OWNER/REPO
  "<words>"`, `gh pr list --repo OWNER/REPO --search "<words>" --state all`). Link what you
  find; if the change already exists, stop.
- Some repositories close pull requests from new contributors until a maintainer approves an
  issue: there, draft the issue first, and the pull request only after it is approved.

### 6. Write the description

Use the repository's template if it has one, and fill it with:

- **What changed**: the files and one line each; the axis (instruction, tool text, config,
  code). For a wording change, quote every sentence the patch adds, in full: a reviewer
  should not have to open the diff to read what the model will be told.
- **Why**: the failure it addresses, with the public issues it relates to (`Refs #N`; `Fixes`
  only when it does fix it).
- **Evidence**: the case set (cases, families, how the held-out split was grouped), the
  noise reading, the winner's lead over the base on the search cases, its held-out score
  against the base's, trials per case, the model, and the cost of the climb. Label every
  lead by what it is measured against: the base, not the epoch's control or the step from
  the previous incumbent (`report --json` gives each; a reader assumes the base). Mark
  `origin: operator` if any arm in the lineage was written by the operator.
- **Tests**: the harness's own tests before and after.
- **How to reproduce**: the commands, with the declaration and case set if they are public
  (`uv run auto-hillclimb run <climb.yaml>`, `uv run auto-hillclimb report runs/<id>`), or
  how to get them.
- **Limits**: what the evidence does not show, including how small the set is.
- How the change was found (an automated hill-climb over the harness), if the repository
  asks for disclosure of tool-assisted work, or if the person wants it said.

### 7. Show, then open as a draft

Show the person the full issue text (when one is needed) and the full description, the
diff, and the target branch. On their explicit yes to that text only:

```bash
git push <their fork> <topic-branch>
gh pr create --draft --repo OWNER/REPO --base <default branch> --head <fork>:<topic-branch> --title "<title>" --body-file pr.md
```

Never push to upstream directly, never post a comment, review or issue the person has not
read in full.

## What to report

The winner and its evidence; whether the patch applied at the climb's commit and how far
upstream has moved; the harness tests before and after; the duplicates found; the drafted
issue and description in full; and the one question left for the person: post it, as written?
