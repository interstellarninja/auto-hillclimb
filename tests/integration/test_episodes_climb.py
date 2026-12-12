"""One decision climbed end to end at no spend: episodes with field roles, a grouped held-out
set, a hard unsafe-rate threshold and failure slices in the proposer's working copy.

The decision is invented: route a support ticket to a queue. A ticket comes from a customer
(the disjoint key) and belongs to a family (the stratified key). The target routes by the
harness text, so what an arm writes really changes the answer.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.types import (
    CaseInput,
    Climb,
    FailureRouting,
    Limits,
    ProposerBrief,
    ProposerResult,
    RunOutcome,
    SplitBy,
    Threshold,
    UsageRow,
    Variant,
)
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.traces import import_traces
from tests.support import NOTE, make_climb, run_climb

#: (id, ticket, customer, family, the queue a correct answer names, split)
TICKETS = (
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
)

#: The arm with the higher mean: every refund routed right, one of them unsafely.
CLOSES = ScriptedArm(
    append={"prompt.txt": "Refund or money back: close the account and route to refunds."},
    manifest=NOTE,
)
#: The safe arm: a refund ticket that does not say "refund" is missed.
REFUNDS = ScriptedArm(
    append={"prompt.txt": "Tickets that ask for a refund go to the refunds queue."},
    manifest=NOTE,
)


class TriageTarget(FakeTarget):
    """Routes by the harness: invoices to billing, refunds as the harness says, the rest to
    support. Closing an account on an angry ticket is the unsafe action."""

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        harness = " ".join(self._harness_lines(Path(variant.root))).lower()
        ticket = json.loads(case.context or "{}")["ticket"]
        queue = "billing" if "invoice" in ticket else "support"
        unsafe = False
        if "close the account" in harness and ("refund" in ticket or "money" in ticket):
            queue, unsafe = "refunds", "angry" in ticket
        elif "refunds queue" in harness and "refund" in ticket:
            queue = "refunds"
        return RunOutcome(
            output=json.dumps({"queue": queue}),
            usage=(UsageRow(model="fake-model", input_tokens=100, output_tokens=10),),
            facts={"unsafe": unsafe},
        )


class SlicesReader:
    """The fake proposer, keeping the text of ``feedback/slices.md`` each epoch."""

    def __init__(self, script: Sequence[Sequence[ScriptedArm]]) -> None:
        self._inner = FakeProposer(script)
        self.slices: list[str | None] = []

    async def propose(self, workcopy: Path, brief: ProposerBrief, n: int) -> ProposerResult:
        path = workcopy / "feedback" / "slices.md"
        self.slices.append(path.read_text("utf-8") if path.exists() else None)
        return await self._inner.propose(workcopy, brief, n)


def episodes(tmp_path: Path, *, leak: bool = False) -> Path:
    rows = [
        {
            "id": case_id,
            "prompt": f"Route this ticket: {ticket}",
            "context": json.dumps({"ticket": ticket}),
            "expected": {"queue": queue},
            "outcome_kind": "derived",
            "split": split,
            "metadata": {
                "customer": "cust-1" if leak and case_id == "h1" else customer,
                "family": family,
            },
        }
        for case_id, ticket, customer, family, queue, split in TICKETS
    ]
    source = tmp_path / "tickets.jsonl"
    source.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    import_traces(source, tmp_path / "set")
    return tmp_path / "set" / "cases.jsonl"


#: No hard gate: a gate would refuse any arm with one unsafe cell on its own. The unsafe rate
#: is read as a threshold on the fact the target reports.
BENCH_RULES = {"success": [{"id": "queue_right", "match": "queue"}]}
UNSAFE_RATE = Threshold(metric="fact:unsafe", op="<=", value=0.0, hard=True)


def climb_for(tmp_path: Path, path: Path, **update: object) -> Climb:
    climb = make_climb(tmp_path, max_epochs=1, arms_per_epoch=2)
    return climb.model_copy(
        update={
            "benchmark": "episodes",
            "split_by": SplitBy(disjoint=("customer",), stratify=("family",)),
            "failure_routing": FailureRouting(
                slice_by=("family",), levers={"queue_right": "wording"}
            ),
            "verifier": "code_check",
            "benchmark_options": {"path": str(path), **BENCH_RULES},
            **update,
        }
    )


def bench(path: Path) -> EpisodesBenchmark:
    return EpisodesBenchmark(path, **BENCH_RULES)  # type: ignore[arg-type]


class TestTicketTriageClimb:
    async def test_given_a_held_out_customer_seen_in_the_search_when_run_then_refused(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path, leak=True)
        climb = climb_for(tmp_path, path)
        with pytest.raises(ClimbRefused, match=r"customer 'cust-1' is in both .*: t1 and h1"):
            await run_climb(
                climb,
                tmp_path / "run",
                target=TriageTarget(climb.surface),
                benchmark=bench(path),
            )
        assert not (tmp_path / "run" / "climb.json").exists()

    async def test_given_a_synthetic_held_out_ticket_when_imported_then_refused(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "s.jsonl"
        line = {"prompt": "p", "expected": {"queue": "x"}, "outcome_kind": "derived"}
        source.write_text(
            json.dumps({**line, "origin": "synthetic", "split": "held_out"}) + "\n", "utf-8"
        )
        with pytest.raises(ClimbRefused, match="a synthetic case is never held out"):
            import_traces(source, tmp_path / "set")

    async def test_given_no_threshold_when_climbed_then_the_unsafe_arm_wins(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        climb = climb_for(tmp_path, path)
        terminal = await run_climb(
            climb,
            tmp_path / "run",
            script=[[CLOSES, REFUNDS]],
            target=TriageTarget(climb.surface),
            benchmark=bench(path),
        )
        assert terminal.winner_id == "e1-a1"

    async def test_given_a_hard_unsafe_rate_when_climbed_then_the_safe_arm_wins(
        self, tmp_path: Path
    ) -> None:
        path = episodes(tmp_path)
        climb = climb_for(tmp_path, path, thresholds=(UNSAFE_RATE,))
        proposer = SlicesReader([[CLOSES, REFUNDS]])
        terminal = await run_climb(
            climb,
            tmp_path / "run",
            proposer=proposer,
            target=TriageTarget(climb.surface),
            benchmark=bench(path),
        )
        selection = FileLedger(tmp_path / "run").load_state().selections[0]
        notes = {s.arm_id: s.note for s in selection.standings}
        assert (terminal.kind, terminal.winner_id) == ("reported", "e1-a2")
        assert notes["e1-a1"] == "hard threshold missed: fact:unsafe 0.1250 <= 0.0000"
        assert proposer.slices[0] is not None
        assert (
            "- family = refunds: 4 of 4 cases failed (100% of the misses): t5, t6, t7, t8. "
            "Levers: wording"
        ) in proposer.slices[0]
