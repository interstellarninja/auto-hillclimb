# Writing or swapping a proposer

A proposer writes arms. It gets a working copy and a brief, edits up to `n` slots, and writes a
manifest in each. It is never trusted: the engine computes each arm's diff itself and checks
it ([action space](../concepts/action-space.md)). Three proposers are bundled; writing another
is one method.

The port is `Proposer` in `src/auto_hillclimb/core/ports.py`
([ports reference](../reference/ports.md)). Terms are in the
[vocabulary](../concepts/vocabulary.md).

## The contract

```python
async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult: ...
```

- **Write** each arm into `workcopy/arms/<slot>/tree/` (a copy of the surface), for at most
  `n` of `brief.slots`.
- **Then** write `workcopy/arms/<slot>/manifest.json`: `{"changes": "...", "provenance":
  "..."}`. A slot without a manifest is refused.
- **Return** `ProposerResult(slots, usage, cost_usd, session_path)`: the slots filled, what the
  call used, its cost if known (else `usage` is priced), and a file to keep as the session
  (saved to `proposals/round-<n>/session.jsonl` and beside each arm).
- **Raise** to say the call failed: the round then has no arms, its proposer row is `crashed`,
  and it is charged its reservation.
- **Stay under** `brief.max_cost_usd` when it is set: it is what the spend gate reserved for
  the call.

What the brief holds (`ProposerBrief`):

| Field | Meaning |
|---|---|
| `climb_id`, `round`, `parent_id` | which climb, which round, which arm the slots were copied from |
| `slots` | the slot names, `a1 … an` |
| `reward_id` | the reward arms are scored on |
| `noise_floor` | the noise reading, or `None` when not measured |
| `max_files_changed`, `include` | the surface's rules |
| `max_cost_usd` | the call's dollar cap, or `None` |

What the working copy holds is on the [protocol page](../concepts/protocol.md#the-proposers-isolation-boundary):
the surface per slot, the ledger, feedback per run, trimmed traces, `slices.md`, reference
files and earlier arms' diffs, all read-only except the slots.

## A proposer from a list of ideas

This one writes one line from a list into each slot, skipping ideas an earlier arm already
tried (it reads `attempts/`). No model is called.

```python runnable
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.fake import FakeBenchmark
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.types import ProposerBrief, ProposerResult
from auto_hillclimb.modes.workflow import run_workflow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing


class IdeaListProposer:
    def __init__(self, ideas: list[str], file: str) -> None:
        self._ideas = ideas
        self._file = file

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        tried = " ".join(p.read_text("utf-8") for p in (workcopy / "attempts").glob("*.diff"))
        fresh = [idea for idea in self._ideas if idea not in tried][:n]
        for slot, idea in zip(brief.slots, fresh, strict=False):
            path = workcopy / "arms" / slot / "tree" / self._file
            path.write_text(path.read_text("utf-8") + idea + "\n", "utf-8")
            manifest = {"changes": f"add the line: {idea}", "provenance": "the idea list"}
            (workcopy / "arms" / slot / "manifest.json").write_text(json.dumps(manifest))
        return ProposerResult(slots=tuple(brief.slots[: len(fresh)]), cost_usd=0.0)


climb = load_climb(Path("examples/fake_climb.yaml"))
ideas = ["Be concise.", "Always cite sources.", "Show your steps.", "Use plain words."]
terminal = asyncio.run(
    run_workflow(
        climb.model_copy(update={"arms_per_round": 2}),
        run_dir=Path(tempfile.mkdtemp()) / climb.id,
        target=FakeTarget(climb.surface),
        benchmark=FakeBenchmark(Path(str(climb.benchmark_options["path"]))),
        proposer=IdeaListProposer(ideas, "prompt.txt"),
        meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
    )
)
print(terminal)
assert terminal.winner_id == "r2-a1"
```

Round 1 tries the first two ideas and keeps the citation line; round 2 tries the other two
from there and keeps the steps line. Register it under `auto_hillclimb.proposers` to name it
in a declaration ([entry points](../reference/entry-points.md)).

## The bundled proposers

### `claude_code`

Claude Code's command line, run headlessly in the working copy:

```
claude -p --output-format json --verbose [--model <model>]
       --tools Read,Glob,Grep,Edit,Write
       --permission-mode acceptEdits --permission-prompts none --restricted
       --setting-sources "" --strict-mcp-config
       --max-budget-usd <cap> --no-session-persistence
cwd = the working copy; the prompt on stdin
```

- File tools only: no shell, no web, no MCP server.
- `--restricted` and the permission mode keep every read and write inside the working copy.
- `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from its environment: it runs on
  Claude Code's own login and never holds the key the agent and the judge are billed to.
- Its dollar cap is the lower of `max_budget_usd` and the call's reservation. Claude Code
  checks it after a model request, so a call can pass it by one request; the engine settles
  the true figure.
- The whole session is saved as JSON lines; the cost it reports is the call's cost.

```yaml
proposer: claude_code
proposer_options:
  model: sonnet            # a Claude Code model alias or id; default: its own
  max_budget_usd: 1.0      # default: budget.proposer_estimate_usd
  timeout_s: 900           # default 900
  prompt_path: brief.md    # the climb's own brief instead of the stock prompt
budget:
  proposer_estimate_usd: 0.50   # what a call is reserved at before one is measured
```

**The prompt.** The stock prompt (`adapters/proposers/prompts/propose.md`) is written for a
document task marked by a judge against a rubric. For any other kind of task, write the
climb's own brief and name it in `prompt_path`. It is a template: these blanks are filled from
the brief.

| Blank | Filled with |
|---|---|
| `$reward_id` | the reward's id |
| `$round` | the round number |
| `$n` | how many arms to propose |
| `$slots` | the slot names |
| `$include` | the surface's globs |
| `$max_files_changed` | the most files per arm |
| `$noise_floor` | the noise reading, or "not measured in this climb" |
| `$budget` | the call's dollar cap |

Set `proposer_estimate_usd` or `max_budget_usd`: with both at their default of 0 the call's
cap would be zero dollars, and the climb is refused before anything runs.

### `replay`

The owner's own arms, written ahead of the climb. No model is called.

```
<arms_path>/<name>/tree/...        the surface files this arm changes or adds, whole
<arms_path>/<name>/manifest.json   {"changes": "...", "provenance": "..."}
```

```yaml
proposer: replay
proposer_options: {arms_path: arms}
arms_per_round: 3     # at least the number of arm folders
```

Round 1 lays each arm, in name order, over one slot. Later rounds propose nothing. The arms are
diffed and checked like any proposal, and the target runs its own check of each.

### `fake`

A script per round: `write`, `append`, `delete` and `symlink` per file, and an optional
manifest. It can ask for what the check must refuse. It is what the tests and
`examples/fake_climb.yaml` use.
