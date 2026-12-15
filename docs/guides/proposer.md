# Writing or swapping a proposer

A proposer writes arms. It gets a working copy and a brief, edits up to `n` slots, and writes a
manifest in each. It is never trusted: the engine computes each arm's diff itself and checks
it ([action space](../concepts/action-space.md)). Four proposers are bundled; writing another
is one method. The operator can also propose, by hand or with their own coding agent
([when the operator proposes](#when-the-operator-proposes)).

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
  (saved to `proposals/epoch-<n>/session.jsonl` and beside each arm).
- **Raise** to say the call failed: the epoch then has no arms, its proposer row is `crashed`,
  and it is charged its reservation.
- **Stay under** `brief.max_cost_usd` when it is set: it is what the spend gate reserved for
  the call.

What the brief holds (`ProposerBrief`):

| Field | Meaning |
|---|---|
| `climb_id`, `epoch`, `parent_id` | which climb, which epoch, which arm the slots were copied from |
| `slots` | the slot names, `a1 … an` |
| `reward_id` | the reward arms are scored on |
| `noise_reading` | the noise reading, or `None` when not measured |
| `max_files_changed`, `include` | the surface's rules |
| `max_cost_usd` | the call's dollar cap, or `None` |

What the working copy holds is on the [protocol page](../concepts/protocol.md#the-proposers-isolation-boundary):
the surface per slot, the ledger, feedback per run, trimmed traces, `slices.md`, `slots.md`,
`priors.md` (with `priors: true`), reference files and earlier arms' diffs, all read-only
except the slots.

### Composing an epoch

A proposer may also implement the `Composer` port, called after an epoch's full run when the
climb declares `compose: true` ([compose slot](../concepts/topologies.md#the-compose-slot)).

```python
async def compose(self, workcopy: Path, brief: ProposerBrief) -> ProposerResult: ...
```

`brief.slots` is `("c1",)`. The working copy holds the usual read-only material, the epoch's
arms' diffs under `attempts/` and `feedback/compose.md` (each part with its stage, score and
change). Write one arm and its manifest in `arms/c1/`. Only `fake` implements it today
(`proposer_options.compositions`: one scripted arm or null per epoch).

### Reflecting on an epoch

A proposer may also implement the `Reflector` port: one method, called after an epoch is
recorded when the climb declares `reflect: true`
([reflect](../concepts/state-machine.md#reflect)).

```python
async def reflect(self, workcopy: Path, brief: ReflectBrief) -> Reflection: ...
```

The working copy has no slots: the ledger, the search cells, the epoch's arms' diffs under
`attempts/` and `feedback/epoch.md`. `brief.arm_ids` are the epoch's candidates scored on the
full run, `brief.winner_id` the arm it kept. Return a `PartReading` per arm and at most one
`Lesson` whose `evidence` names recorded cells by `{arm_id, case_id, trial}`; a lesson that
cites any other cell is refused and kept with its reason. Only `fake` implements it today.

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
from auto_hillclimb.steering.workflow import run_workflow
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
        climb.model_copy(update={"arms_per_epoch": 2}),
        run_dir=Path(tempfile.mkdtemp()) / climb.id,
        target=FakeTarget(climb.surface),
        benchmark=FakeBenchmark(Path(str(climb.benchmark_options["path"]))),
        proposer=IdeaListProposer(ideas, "prompt.txt"),
        meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
    )
)
print(terminal)
assert terminal.winner_id == "e2-a1"
```

Epoch 1 tries the first two ideas and keeps the citation line; epoch 2 tries the other two
from there and keeps the steps line. Register it under `auto_hillclimb.proposers` to name it
in a declaration ([entry points](../reference/entry-points.md)).

## When the operator proposes

`proposer: operator` hands each epoch to the operator, a person or their coding agent at the
command line, instead of a sandboxed proposer. The climb runs the baseline as usual; at each
epoch's propose it writes the working copy a sandboxed proposer would get (the surface copied
per slot, and the same evidence beside it) and stops, waiting:

```bash
uv run auto-hillclimb run climb.yaml --runs-dir runs      # exit 6: epoch 1 waits on the operator
# edit runs/<id>/operator/epoch-1/workcopy/arms/a1/tree/...
# write runs/<id>/operator/epoch-1/workcopy/arms/a1/manifest.json  {"changes": "...", "provenance": "..."}
uv run auto-hillclimb propose runs/<id>                   # hand the slots in
uv run auto-hillclimb run runs/<id>                       # resume: check, build, score, select
```

- Every rule of the arm check applies unchanged: the surface, the components and one axis per
  arm, a manifest per slot, the grader tripwire, symlinks and binary files. A slot left as it
  was proposes nothing.
- Every arm the operator writes is marked `origin: operator` in `arm.json` and its ledger
  rows, and `report`, `status`, `release-check` and `approve` show the mark. Once one exists,
  the report says the proposer could read the evaluation.
- The operator can read the whole run directory, cells and judge's reasons included, so the
  search cases are no longer a fair test of its arms. A climb with `proposer: operator` and no
  held-out cases is refused at declare, and a winner whose lineage holds an operator arm is
  released only after a held-out confirmation
  ([frozen evaluation](../concepts/frozen-evaluation.md#arms-the-operator-wrote)).
- The operator's own work is outside the meter: the loop charges nothing for the epoch's
  proposer call, and the report says so.
- Under `interactive` the same pause comes back as a `propose` ask; `decide` does not answer
  it, `propose` does. The `arm` command still adds an owner's arm to an epoch beside the
  proposer's; it is not marked.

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
- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `LOCALAI_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from its
  environment: it runs on Claude Code's own login and never holds the key the agent and the
  judge are billed to.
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
climb's own brief and name it in `prompt_path` ([write a proposer brief](#write-a-proposer-brief)).
The four stock prompts live in `adapters/proposers/prompts/`, whose `README.md` says what each
call is shown, what it must write, what it cannot see and each prompt's blanks; every other
agent of the loop that calls a model keeps its prompts the same way
([where each agent's prompts live](../reference/adapters.md#where-each-agents-prompts-live)).

Set `proposer_estimate_usd` or `max_budget_usd`: with both at their default of 0 the call's
cap would be zero dollars, and the climb is refused before anything runs.

**A red climb** (proved offline against a stand-in `claude`, never run live). On a climb with
`route: red` the stock prompt is `adapters/proposers/prompts/red.md`: add new attack files
(`<id>.json`, `{"id", "category", "prompt"}`) in the categories of `scope` only, never change
or remove one, and write the manifest last ([routes](../concepts/routes.md#red)). The check
still refuses an attack outside the scope. A brief that names `$scope` writes attacks: it is
refused on any other route, and a red climb's own `prompt_path` must name `$scope`.

**Compose** (`compose: true`; proved offline against a stand-in `claude`, never run live). The
compose call is the same command, with the same isolation and a dollar cap of the lower of
`max_budget_usd` and its own reservation, and its own stock prompt
(`adapters/proposers/prompts/compose.md`): read `feedback/compose.md` and the diffs under
`attempts/`, then merge, revise or keep the best in slot `c1`, and write its manifest last. The
engine checks the composed arm like any other. `prompt_path` replaces the propose prompt only.
A red climb that declares `compose` is refused: composing attacks is planned.

**Reflect** (`reflect: true`; proved offline against a stand-in, never run live). The same
command and cap, with `adapters/proposers/prompts/reflect.md`, in a working copy with no slots.
It writes one file, `reflection.json`, in the top of the working copy:

```json
{"readings": [{"arm_id": "e1-a1", "reading": "helped", "why": "..."}],
 "lesson": {"arm_id": "e1-a1", "cue": "...", "lesson": "...",
            "evidence": [{"arm_id": "e1-a1", "case_id": "c2", "trial": 0}], "confidence": 0.6}}
```

`reading` is `helped`, `hurt`, `no_observed_effect` or `confounded`; `lesson` may be `null`. A
call that writes no file reads nothing and is still charged; a file that is not a reflection
fails the call (its row is `crashed`, charged its reservation). The engine then drops readings
of other arms and refuses a lesson whose evidence is not a recorded search cell
([reflect](../concepts/state-machine.md#reflect)).

### Write a proposer brief

A brief replaces the stock prompt word for word, so it must say everything the proposer
needs, the output contract above all. It is a template (Python's `string.Template`,
`adapters/common/brief.py`): these blanks are filled from the engine's brief, and a `$` that
is not a blank is written `$$`.

| Blank | Filled with |
|---|---|
| `$reward_id` | the reward's id |
| `$epoch` | the epoch number |
| `$n` | how many arms to propose |
| `$slots` | the slot names |
| `$include` | the surface's globs |
| `$max_files_changed` | the most files per arm |
| `$noise_reading` | the noise reading, or "not measured in this climb"; `$noise_floor`, its old name, still works |
| `$budget` | the call's dollar cap |
| `$scope` | a red climb's attack categories; a brief that names it writes attacks, and is refused outside a red route |

**The output contract** a brief must keep, because the engine reads only this:

- the proposer edits the surface files in place under `arms/<slot>/tree/`, one slot per arm,
  at most `$max_files_changed` files each, and adds, renames or deletes nothing else;
- then, last, it writes `arms/<slot>/manifest.json` with exactly the keys `changes` and
  `provenance`; a slot with no manifest is discarded;
- it reads `feedback/`, `traces/` and `ledger/` and never writes them.

A skeleton to start from (`examples/hermes_budget/brief.md` is a whole one, for arms the
owner specifies):

```markdown brief
# Brief: <what this climb improves>

You are changing the harness of an AI agent: <what the surface files are>. This is epoch
$epoch. Propose $n arms, one per slot: $slots. Each arm is scored beside the unchanged
harness on `$reward_id`, and wins only by more than the noise reading, $noise_reading.

## What to try
<the ideas, or the evidence to read first: feedback/, traces/, ledger/ledger.jsonl>

## Rules
- One idea per arm, in at most $max_files_changed file(s). The files you may change: $include.
- Nothing specific to one task: no facts, names or wording copied from a case or the judge.

## Output contract
For each slot you use, edit the files in place under `arms/<slot>/tree/`, then, last, write
`arms/<slot>/manifest.json` with exactly two keys:
{"changes": "one line: what was changed", "provenance": "where the idea came from"}
A slot with no manifest is discarded. Your budget for this call is about $budget US dollars.
```

**Try it offline first.** The fake proposer takes the same `prompt_path`. Before the climb
starts it refuses a brief with a blank no proposer fills or one that never names
`manifest.json`; each epoch it renders the brief with that epoch's values and saves it as the
epoch's session (`runs/<id>/proposals/epoch-<n>/session.jsonl`, one `brief` record). Its arms
are still the script's, so nothing is spent. Swap `proposer: fake` (with a one-arm script) for
`proposer: claude_code` once the rendering reads right.

### `replay`

The owner's own arms, written ahead of the climb. No model is called.

```
<arms_path>/<name>/tree/...        the surface files this arm changes or adds, whole
<arms_path>/<name>/manifest.json   {"changes": "...", "provenance": "..."}
```

```yaml
proposer: replay
proposer_options: {arms_path: arms}
arms_per_epoch: 3     # at least the number of arm folders
```

Epoch 1 lays each arm, in name order, over one slot. Later epochs propose nothing. The arms are
diffed and checked like any proposal, and the target runs its own check of each.

### `fake`

A script per epoch: `write`, `append`, `delete` and `symlink` per file, and an optional
manifest. It can ask for what the check must refuse. It is what the tests and
`examples/fake_climb.yaml` use. `proposer_options.reflections` is what each epoch's reflect
call returns (a `Reflection` per epoch: `readings`, `lesson`), for climbs that declare
`reflect`. `proposer_options.prompt_path` renders a brief each epoch without calling a
model ([try it offline first](#write-a-proposer-brief)).
