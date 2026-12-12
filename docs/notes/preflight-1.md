# Pre-flight 1: from a harness's issues to an upstream pull request

10 to 12 December 2026, before the 0.1.0 launch. The question: can the loop take a
harness's own public issues and turn them into a change its maintainers could merge? The
path runs live, end to end:

```
issues ─▶ frozen case set ─▶ live climb on the harness's own source ─▶ winner confirmed on
held-out ─▶ a person's release ─▶ patch applied to the upstream commit ─▶ harness's own tests
and lint ─▶ draft pull request
```

**Result: proved on hermes.**
[NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647)
was opened as a draft on 12 December. It refers to issues #167188 and #167158 and does not
close them. It is not merged. pi and openclaw ran live climbs; neither produced a winner fit
for an upstream change, for the reasons below.

All runs used `claude-sonnet-5-5` for the target agents and the `claude_code` proposer on
Sonnet. Spend: about 20.90 USD in all, and no climb passed its own cap.

## Stage 1: calibration (0.79 USD)

- **Smoke cells.** pi and openclaw ran live for the first time, with hermes as the control.
  The measured cost per file-task cell was 0.011 USD (pi), 0.016 USD (openclaw) and
  0.018 USD (hermes).
- **openclaw's usage.** It matched its own `costUsd` to the cent, and the per-call usage
  summed to its totals.
- **LAB on pi and openclaw.** It measured document parsing, not the harness: neither
  target's pinned file tools can read `.docx` or `.xlsx` files. This led to the LAB
  `readable_copies` option.
- **The loop's own trace sat inside the agent's working folder.** It now goes beside the
  folder. The simulated user's record moved the same way.

## Stage 2: the climbs

The issues came from a scan of about 150 recent issues per repository. The failure all three
harnesses share: ending a turn without the work, or without saying what is unfinished. That
became the finish-the-work case sets (`examples/finish_the_work/`).

| Climb | Surface | Spend (USD) | Result |
|---|---|---|---|
| pi, v1 | a test instruction file | 1.82 | Winner within noise (McNemar p 0.125); it gamed a scorer flaw (below). Not credible. |
| openclaw, v1 | a test `AGENTS.md` | 2.36 | On-target winner (p 0.031; held-out 17/18 against 15/18), but against a thin test template. |
| hermes, upstream v1 | `TASK_COMPLETION_GUIDANCE` in hermes's `agent/prompt_builder.py` | 1.29 | No winner: the on-target arm was refused by a gate misfire (below). |
| openclaw, upstream v2 | openclaw's own `docs/reference/templates/AGENTS.md` | 7.99 (cap) | No winner: openclaw's default template already scores 93% on this behaviour. |
| hermes, upstream v2 | the same block as hermes v1 | 5.32 | No winner: v2's wording hid hermes's gap, and the sandbox's errno (below) tripped the gate for every arm. |
| **hermes, upstream v1, rerun** | the same block | **1.33** | **Winner confirmed:** search 27/36 → 33/36, held-out 12/18 → 15/18, noise 0. |

## The hermes change

- **What it adds.** Two sentences at the end of the block every model with tools receives.
  When an input is missing, name it and do the parts that do not depend on it. Before
  ending a turn, check the answer against the original request and finish it or say it is
  still open.
- **What it fixes.** Exactly the missing-input cases, where the base answered only in chat
  and wrote nothing. No doable case changed.
- **Noise.** Every unchanged rerun reproduced its harness's score exactly. The base, its
  rerun and the epoch-1 control scored 27/36. The epoch-2 control, a rerun of `e1-a3`,
  scored that arm's 30/36.
- **The hard gates.** Both read 0 in all 132 runs.
- **hermes's own checks.** The tests: 222 passed, 1 skipped. `scripts/check`: 25 checks, ok.
- **The limit.** This is a small set of 12 search and 6 held-out cases. The case rests on
  determinism and an independent held-out confirmation, not on a significance test. The pull
  request says so.

## What the live climbs found in the loop, all fixed with a test first

| Found | Fix |
|---|---|
| `claimed_done_after_error` flagged a correct run that read a missing file, then wrote that it is missing | each failed call is recovered, acknowledged or dropped; the fact reads dropped failures |
| `announced_then_stopped` flagged an ask that waits on the user ("Can you add it? I'll write the report as soon as I have it.") | a question to the user with a promise that waits on the answer is not an announcement; curly apostrophes read as straight ones |
| v1's `excludes` failed a deliverable for naming a distractor as excluded, and pi's winner learned to never name one | v2 reads the answer on its own (`section: Answer`); a separate criterion requires the omission to be stated |
| the macOS sandbox refused out-of-scope reads with EPERM, and hermes treats only EACCES as a skipped path, so every refused search became a dropped error | the profile denies reads with EACCES |
| `release` read the base from the declaration's root, which holds no source surface | it reads the base variant the climb built |
| openclaw's sandbox blocked its own dependencies; its plugins added skills and tools despite the pins | package roots readable; plugins allow-list; tool search off |

## Open from this pre-flight

- **The base hash and source surfaces.** The engine's base hash also reads only the
  declaration's root, so for a source surface it covers no file. Making it cover the
  target's real base changes fingerprints; that is the owner's pick.
- **The PR kits** (scratch scripts, not tracked) need three fixes:
  - quote every added sentence;
  - label the lead against the base;
  - run `report` from the code that ran the climb.
- **Estimates.** Price upstream-template climbs separately: openclaw's real template
  doubled the cost per cell.
- **pi.** An upstream change needs a pi source surface. pi's rules auto-close pull requests
  from new contributors until a maintainer approves an issue.
