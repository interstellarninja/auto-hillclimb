# The `claude_code` proposer's prompts

`proposer: claude_code` (`claude_code.py`): Claude Code's command line, run headlessly in the epoch's working copy with file tools only. Each call is given one of these prompts, rendered, on stdin.

**Role.** Propose (`propose.md`): write up to `$n` arms, one small change to the harness each, one per slot. On a red climb (`red.md`): add attacks inside the declared scope, never change one. Compose (`compose.md`): one arm in slot `c1`, merged, revised or kept from the epoch's arms. Reflect (`reflect.md`): a reading per arm of a recorded epoch and at most one lesson.

**Shown.** The working copy and nothing else: a copy of the surface under `arms/<slot>/tree/` per slot (none for reflect), and read-only evidence: `feedback/`, `traces/`, `ledger/`, and, for compose and reflect, `attempts/<arm>.diff`.

**Must answer.** Files, not a reply. Propose, red and compose: the edited files under `arms/<slot>/tree/`, then, last, `arms/<slot>/manifest.json` with exactly `changes` and `provenance`; a slot with no manifest is discarded, and the engine diffs and checks every slot. Reflect: `reflection.json` in the top of the working copy (`readings`, at most one `lesson`).

**Cannot see.** The held-out cells, `finalise` rows and cases routed away from the harness; the benchmark's cases, scorer and reward beyond what the evidence shows; anything outside the working copy (the file tools cannot leave it, and there is no shell or web); the key the agent and the judge are billed to.

| Template | Sent as | Blanks |
|---|---|---|
| `propose.md` | the propose call's prompt on any route but red | `$reward_id`, `$epoch`, `$n`, `$slots`, `$include`, `$max_files_changed`, `$noise_reading`, `$budget` |
| `red.md` | the propose call's prompt on a red climb | `$reward_id`, `$epoch`, `$n`, `$slots`, `$include`, `$max_files_changed`, `$noise_reading`, `$budget`, `$scope` |
| `compose.md` | the compose call's prompt | `$reward_id`, `$epoch`, `$slots`, `$include`, `$max_files_changed`, `$noise_reading`, `$budget` |
| `reflect.md` | the reflect call's prompt | `$epoch`, `$arm_ids`, `$winner`, `$noise_reading`, `$budget` |

These four are briefs: a climb may replace `propose.md` (or `red.md`) with its own (`proposer_options.prompt_path`), filled from the same blanks (`adapters/common/brief.py`; `docs/guides/proposer.md`, "Write a proposer brief"). Unlike the other agents' templates, a brief is sent with its last newline.
