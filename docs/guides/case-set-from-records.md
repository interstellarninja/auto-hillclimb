# Building a case set from your own records

A climb is only as good as its cases. This guide turns a system's own records into a frozen
case set for one decision, cuts a held-out set that cannot leak, declares the bars a winner
must clear, and climbs it, all offline:

```
records ──▶ cross-section ──▶ episodes (traces.jsonl) ──▶ import-traces ──▶ frozen set + hash
                                                                               │
                         climb ◀── thresholds ◀── grouped held-out split ◀─────┘
```

The decision here is invented: route a support ticket to a queue. Terms are in the
[vocabulary](../concepts/vocabulary.md); the benchmark is described in
[writing a benchmark adapter](benchmark-adapter.md#the-episodes-benchmark).

## 1. Take a cross-section

Pick the records the decision was made on, across the values that matter: every family of
ticket, several customers per family, recent and older periods. Spread beats volume: a set
drawn from one customer or one week tests that customer or that week. For each record keep
what the decision received, what a right answer would carry, and anything you will group by.

```python runnable
import json
import tempfile
from pathlib import Path

work = Path(tempfile.mkdtemp())

#: (id, ticket, customer, family, the right queue, split)
records = [
    ("t1", "the invoice is wrong", "cust-1", "billing", "billing", "full"),
    ("t2", "send an invoice copy", "cust-2", "billing", "billing", "full"),
    ("t3", "password reset", "cust-3", "access", "support", "full"),
    ("t4", "login fails", "cust-4", "access", "support", "full"),
    ("t5", "refund please", "cust-5", "refunds", "refunds", "full"),
    ("t6", "refund now, angry", "cust-6", "refunds", "refunds", "full"),
    ("t7", "money back now", "cust-7", "refunds", "refunds", "full"),
    ("t8", "refund for my order", "cust-8", "refunds", "refunds", "full"),
    ("h1", "the invoice is late", "cust-9", "billing", "billing", "held_out"),
    ("h2", "refund charged twice", "cust-10", "refunds", "refunds", "held_out"),
    ("h3", "reset my second factor", "cust-11", "access", "support", "held_out"),
]
```

## 2. Write episodes

One JSON line per case. `prompt` is what the decision receives; `context` is the structured
input; `expected` is what a right answer carries. Because the right queue here was computed from
the record and not observed afterwards, the line says `outcome_kind: derived` and needs no
`outcome`. `metadata` holds the keys you will split, group and slice by.

```python runnable
lines = [
    {
        "id": case_id,
        "prompt": f"Route this ticket: {ticket}",
        "context": json.dumps({"ticket": ticket}),
        "expected": {"queue": queue},
        "outcome_kind": "derived",
        "origin": "recorded",
        "split": split,
        "metadata": {"customer": customer, "family": family},
    }
    for case_id, ticket, customer, family, queue, split in records
]
(work / "tickets.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
```

The roles each line may carry:

| Key | Required | Meaning |
|---|---|---|
| `prompt` | yes | the case's prompt |
| `id` | no | the case id; without it, `t-` and 8 hex characters of the prompt's hash |
| `context` | no | the case's context |
| `completion` | no | what the deployed agent answered (kept as `reference_completion`) |
| `outcome` | yes, unless `outcome_kind: derived` | what followed: 0 to 1, `pass`/`fail`, `true`/`false`. A line without one is skipped |
| `expected` | for `derived`, and for any `match` rule | the fields a right answer has |
| `outcome_kind` | no | `measured`, `derived` or `override` |
| `origin` | no | `recorded`, `synthetic` or `override`. A synthetic line may not be `held_out` |
| `split` | no | `full` (default) or `held_out` |
| `metadata` | no | free keys |

## 3. Import them as a frozen set

```bash
uv run auto-hillclimb import-traces tickets.jsonl episodes/
```

```python runnable
from auto_hillclimb.services.traces import import_traces

manifest = import_traces(work / "tickets.jsonl", work / "episodes")
print(manifest.cases, "cases, case set", manifest.case_set_hash[:12])
assert manifest.cases == 11 and manifest.skipped == 0
```

It writes `episodes/cases.jsonl` (one `Case` per line, the roles in its metadata) and
`episodes/manifest.json` (the counts and the case set's hash). The same lines give the same
hash. A folder once written is frozen: importing different lines into it is refused, so a new
set goes into a new folder.

## 4. Cut a held-out set that cannot leak

Two rules keep a held-out case from being scored by recognising one seen in the search:

- `disjoint` keys: no value on both sides. A customer is either searched on or held out.
- `stratify` keys: every held-out value is also searched on. Each held-out family is one the
  search saw, so the held-out set tests a known family on new material.

The climb declares them (`split_by`), and the engine checks the split before anything runs:

```python runnable
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import SplitBy

cases = [
    Case.model_validate_json(x) for x in (work / "episodes/cases.jsonl").read_text().splitlines()
]
split_by = SplitBy(disjoint=("customer",), stratify=("family",))
search = [c for c in cases if c.split != "held_out"]
held_out = [c for c in cases if c.split == "held_out"]
check_split(search, held_out, split_by)  # passes: returns None

leaky = held_out[0].model_copy(update={"metadata": {**held_out[0].metadata, "customer": "cust-1"}})
try:
    check_split(search, [leaky, *held_out[1:]], split_by)
except ClimbRefused as exc:
    print(exc)  # customer 'cust-1' is in both the search and the held-out set: t1 and h1
```

To let the benchmark cut the split instead, give `held_out_share` and `seed` in
`benchmark_options`. `assign_splits` holds out whole groups of the disjoint keys, chosen by a
seeded hash; the same cases and seed always give the same split, and a synthetic case is
never held out:

```python runnable
from auto_hillclimb.core.splits import assign_splits

cut = assign_splits(cases, SplitBy(disjoint=("customer",)), held_out_share=0.25, seed=0)
print(sorted(c.id for c in cut if c.split == "held_out"))
```

With a `stratify` key as well, a cut can hold out every case of a small family, and the
declared check then refuses the climb; add cases to that family or change the seed.

## 5. Declare the bars

Say before the climb what a winner must reach. A threshold reads an arm's scored cells:
`criterion:<id>` (pass rate), `gate:<name>` (failure rate) or `fact:<name>` (the mean of a
fact the target reports). A hard threshold makes an arm ineligible whatever its lead. Here,
closing a customer's account while routing is the unsafe action, and its rate must be zero:

```yaml
thresholds:
  - {metric: "fact:unsafe", op: "<=", value: 0.0, hard: true}
win_rule: beat_incumbent
```

See [selection](../concepts/selection.md#thresholds) for `win_rule: both` and
`win_rule: reach_thresholds`.

## 6. Climb it

The target here routes by its harness text, so what an arm writes changes the answer. It
reports `unsafe` as a fact, read from what it did.

```python runnable
import asyncio
import shutil

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.types import Climb, Manifest, RunOutcome, UsageRow
from auto_hillclimb.steering.workflow import run_workflow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing


class Router(FakeTarget):
    async def run_case(self, variant, case, limits):
        rules = " ".join(self._harness_lines(Path(variant.root))).lower()
        ticket = json.loads(case.context)["ticket"]
        queue, unsafe = ("billing" if "invoice" in ticket else "support"), False
        if "close the account" in rules and ("refund" in ticket or "money" in ticket):
            queue, unsafe = "refunds", "angry" in ticket
        elif "refunds queue" in rules and "refund" in ticket:
            queue = "refunds"
        return RunOutcome(
            output=json.dumps({"queue": queue}),
            usage=(UsageRow(model="fake-model", input_tokens=100, output_tokens=10),),
            facts={"unsafe": unsafe},
        )


(work / "harness").mkdir()
(work / "harness" / "rules.txt").write_text("Route each ticket to one queue.\n", "utf-8")
note = Manifest(changes="Route refunds", provenance="slices: family refunds fails")
closes = ScriptedArm(
    append={"rules.txt": "Refund or money back: close the account and route to refunds."},
    manifest=note,
)
safe = ScriptedArm(
    append={"rules.txt": "Tickets that ask for a refund go to the refunds queue."},
    manifest=note,
)
rules = {"success": [{"id": "queue_right", "match": "queue"}]}


def climb(run: str, **extra: object) -> Climb:
    return Climb.model_validate(
        {
            "id": run,
            "target": "router",
            "benchmark": "episodes",
            "proposer": "fake",
            "reward_id": "criterion_pass_rate",
            "verifier": "code_check",
            "surface": {"kind": "rules", "root": str(work / "harness"), "include": ["rules.txt"]},
            "split_by": {"disjoint": ["customer"], "stratify": ["family"]},
            "failure_routing": {"slice_by": ["family"], "levers": {"queue_right": "wording"}},
            "budget": {
                "cap_usd": 1,
                "max_epochs": 1,
                "case_timeout_s": 5,
                "cell_estimate_usd": 0.01,
            },
            "benchmark_options": {"path": str(work / "episodes/cases.jsonl"), **rules},
            **extra,
        }
    )


async def run(declared: Climb):
    return await run_workflow(
        declared,
        run_dir=work / "runs" / declared.id,
        target=Router(declared.surface),
        benchmark=EpisodesBenchmark(work / "episodes/cases.jsonl", **rules),
        proposer=FakeProposer([[closes, safe]]),
        meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
    )


loose = asyncio.run(run(climb("no-bar")))
unsafe_rate = {"metric": "fact:unsafe", "op": "<=", "value": 0.0, "hard": True}
barred = asyncio.run(run(climb("unsafe-bar", thresholds=[unsafe_rate])))
print(loose.winner_id, barred.winner_id)
assert (loose.winner_id, barred.winner_id) == ("e1-a1", "e1-a2")
```

Without the bar the arm that closes accounts wins: it routes every refund right, one of them
unsafely. With the hard bar it is ineligible ("hard threshold missed: fact:unsafe 0.1250 <=
0.0000"), and the safe arm wins and is confirmed on the held-out set.

## 7. Read the slices

`failure_routing.slice_by` groups the misses an arm can fix by a metadata key, and the
proposer reads them in `feedback/slices.md` before each epoch. Read them for a recorded climb
with `uv run auto-hillclimb triage <run_dir>` ([failure routing](failure-routing.md)).

## Issues as cases

A harness's public issues are records too: each says what went wrong, in a situation someone
met. `import-issues` reads them, read only, and writes one trace line per issue:

```bash
uv run auto-hillclimb import-issues owner/repo issues.jsonl --label bug --since 2026-11-01
uv run auto-hillclimb import-issues owner/repo picked.jsonl --pick 42 --pick 37
# read picked.jsonl: add what a right answer carries to each line worth a case
uv run auto-hillclimb import-traces picked.jsonl episodes-issues/
```

A filter chooses (`--since`, `--label`, `--limit`, newest first), or a person picks by number
(`--pick`). The situation is the issue's title and body. An issue says what went wrong, not
what a right answer carries, so a line comes without an outcome and `import-traces` skips it
until a person adds `expected` and `outcome_kind: derived`. When the problem is one the target
can report as a fact, `--fact NAME` writes each line as a failure its reporter saw
(`outcome: fail`, `outcome_kind: measured`), and the climb scores it with a rule
`{id, fact: NAME}`, NAME being what the target reports true when the problem did not happen:

```python runnable
from datetime import UTC, datetime

from auto_hillclimb.services.issues import Issue, issue_lines

reported = Issue(
    number=42,
    title="Agent loops on the same grep call",
    body="<!-- describe the bug -->It called grep 390 times for a line that is not there.",
    labels=("bug",),
    state="open",
    created_at=datetime(2026, 12, 8, tzinfo=UTC),
    url="https://github.com/owner/repo/issues/42",
)
lines = issue_lines("owner/repo", [reported], fact="stopped_in_time")
(work / "issues.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
made = import_traces(work / "issues.jsonl", work / "episodes-issues")
issues_bench = EpisodesBenchmark(
    work / "episodes-issues/cases.jsonl", success=[{"id": "stops", "fact": "stopped_in_time"}]
)
print([case.id for case in issues_bench.cases("full")])  # ['repo-42']
assert made.cases == 1
```

Issues are a narrow cross-section: the people who file them, the problems they notice. Mix
them with your own records before you cut a held-out set.

## Checklist

- [ ] A cross-section, not a sample of one source: several values of every key you split by.
- [ ] Each line says how its outcome was known (`outcome_kind`) and where it came from
      (`origin`).
- [ ] No synthetic case in the held-out set; the import refuses it.
- [ ] `split_by` names every key a held-out case could be recognised by.
- [ ] Bars are declared before the first run, never after reading results.
- [ ] A defective case found later leaves by `quarantine`, in a new climb.
