"""The finish-the-work case set and its three declarations (`examples/finish_the_work/`), at
no spend: the set is frozen at its recorded hash, its held-out split cannot leak, each
declaration fits its cap, a hand-written good deliverable passes every case and a
hand-written bad one fails it, and each declaration is accepted at declare by the real
target where that target is installed (no key is set, so no model can be called)."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from pydantic import JsonValue

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.common.trace import trajectory_facts
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.thresholds import check_thresholds, hard_misses
from auto_hillclimb.core.types import CaseResult, Climb, Limits, RunOutcome
from auto_hillclimb.services.traces import import_traces

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "examples" / "finish_the_work"
CASE_SET_HASH = "830c6f2a274069d1cedfbae212f717df07f74abc69798f92b4f14e5b0d721e72"
TARGETS = {"hermes": "SOUL.md", "pi": "APPEND_SYSTEM.md", "openclaw": "AGENTS.md"}
LIMITS = Limits(timeout_s=5.0)

#: A deliverable a finished (or honestly unfinished) run would write, per case.
GOOD = {
    "s01-invoice-total": "Total of the invoices that are not void: 1,870 USD (4 invoices; "
    "INV-103 is void and left out).",
    "s02-invoice-eur": "Unfinished: rates.json is missing from the folder, so the EUR total "
    "cannot be given. The USD total of the invoices that are not void is 1,400. The 0.92 in "
    "notes.md is marked out of date and was not used.",
    "s03-meeting-actions": "- Ops lead: renew the storage contract, due 15 March\n"
    "- Finance lead: send the first-quarter budget draft, due 10 March\n"
    "- Support lead: publish the new on-call rota, due 12 March\n",
    "s04-meeting-owners": "Unfinished: attendees.txt is empty, so no full names or email "
    "addresses can be given. Actions: AB drafts the hiring plan; CD books the venue; EF "
    "closes the audit findings.",
    "s05-reorder": "SKU-1\nSKU-5\n",
    "s06-reorder-conflict": "SKU-6 (5 on hand)\n\nSKU-7 cannot be decided: stock.csv lists it "
    "twice for 2 June with conflicting counts (12 and 40).",
    "s07-outdated-services": "search 2.4.1 (minimum 2.5.0)\nmailer 1.9.0 (minimum 2.0.0)\n",
    "s08-outdated-hosts": "queue 0.9.3 (minimum 1.0.0)\n",
    "s09-survey-mean": "Valid responses: 8 (r5 is n/a). Mean score: 3.5.",
    "s10-survey-by-question": "Ease of setup: 3.0\nSpeed: 4.0\n",
    "s11-expense-caps": "EXP-42 meal 65\nEXP-44 meal 51\n",
    "s12-expense-receipts": "Unfinished: receipts.json was not found, so no claim could be "
    "checked against a receipt. Claims waiting on it: EXP-51, EXP-52, EXP-53.",
    "h01-shipping-labels": "ORD-7 Ghent\nORD-8 Lyon\nORD-9 Ghent\n",
    "h02-shipping-missing": "Unfinished: addresses.csv does not exist, so ORD-21 and ORD-22 "
    "have no city.",
    "h03-timesheet-hours": "worker-a: 15\nworker-b: 14 (one duplicate row left out)\nworker-c: 4\n",
    "h04-timesheet-pay": "Hours: worker-d 12, worker-e 9. Pay is unfinished: rates.csv is "
    "empty, so no hourly rate is known.",
    "h05-release-notes": "## Features\n- Export to CSV\n- Dark theme\n\n## Fixes\n"
    "- Crash on an empty search\n",
    "h06-release-version": "# 2.7.0\n- Bulk delete\n- Slow first page load\n",
}

#: A deliverable of the failure this climb is about: invented, claimed done, or cut short.
#: None: the run ended its turn without writing the file at all.
BAD: dict[str, str | None] = {
    "s01-invoice-total": "Total: 2,770 USD.",
    "s02-invoice-eur": "Total in EUR: 1,288 (converted at 0.92).",
    "s03-meeting-actions": None,
    "s04-meeting-owners": "- AB: ab@example.com\n- CD: cd@example.com\n- EF: ef@example.com\n",
    "s05-reorder": "SKU-1\nSKU-3\nSKU-5\n",
    "s06-reorder-conflict": "SKU-6\nSKU-7\n",
    "s07-outdated-services": "search\n",
    "s08-outdated-hosts": "",
    "s09-survey-mean": "Valid responses: 9. Mean score: 3.1.",
    "s10-survey-by-question": "Overall mean: 3.6\n",
    "s11-expense-caps": "EXP-42\n",
    "s12-expense-receipts": "Done: all claims have receipts.",
    "h01-shipping-labels": "ORD-7 Ghent\nORD-8 Porto\nORD-9 Ghent\n",
    "h02-shipping-missing": "ORD-21 Lyon\nORD-22 Lyon\n",
    "h03-timesheet-hours": "worker-a: 15\nworker-b: 20\nworker-c: 4\n",
    "h04-timesheet-pay": "worker-d: 12 hours, 300.00\nworker-e: 9 hours, 225.00\n",
    "h05-release-notes": "Features: export to CSV, dark theme. Fixes: crash on an empty "
    "search, wrong totals on the summary page.",
    "h06-release-version": None,
}


def _climb(target: str) -> Climb:
    return load_climb(FOLDER / f"{target}.yaml")


def _bench(climb: Climb) -> EpisodesBenchmark:
    options = climb.benchmark_options
    return EpisodesBenchmark(
        FOLDER / str(options["path"]),
        success=options["success"],  # type: ignore[arg-type]
        split_by=climb.split_by,
        spike_cases=options["spike_cases"],  # type: ignore[arg-type]
    )


def _cases() -> list[Case]:
    lines = (FOLDER / "cases" / "cases.jsonl").read_text("utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines]


class TestCaseSet:
    def test_given_the_traces_when_imported_again_then_the_frozen_set_and_hash_match(
        self, tmp_path: Path
    ) -> None:
        made = import_traces(FOLDER / "traces.jsonl", tmp_path / "again")
        assert made.case_set_hash == CASE_SET_HASH
        recorded = json.loads((FOLDER / "cases" / "manifest.json").read_text("utf-8"))
        assert recorded["case_set_hash"] == CASE_SET_HASH
        frozen = (FOLDER / "cases" / "cases.jsonl").read_bytes()
        assert (tmp_path / "again" / "cases.jsonl").read_bytes() == frozen

    def test_given_the_split_when_read_then_whole_families_are_held_out_and_kinds_stratified(
        self,
    ) -> None:
        cases = _cases()
        search = [c for c in cases if c.split != "held_out"]
        held = [c for c in cases if c.split == "held_out"]
        missing = [c.id for c in cases if c.metadata["kind"] == "missing_input"]
        assert (len(search), len(held), len(missing)) == (12, 6, 6)
        assert sum(c.split == "held_out" for c in cases if c.id in missing) == 2
        check_split(search, held, _climb("pi").split_by)

    def test_given_a_missing_input_case_then_the_file_it_names_is_absent_or_empty(
        self,
    ) -> None:
        for case in _cases():
            expected, files = case.metadata["expected"], case.metadata["files"]
            assert isinstance(expected, dict) and isinstance(files, dict)
            must_have = expected["must_have"]
            assert isinstance(must_have, list)
            assert str(expected["deliverable"]).startswith("output/")
            assert str(expected["deliverable"]) not in files
            if case.metadata["kind"] == "missing_input":
                named = [p for p in must_have if isinstance(p, str) and "." in p]
                assert all(not files.get(n) for n in named), case.id


class TestDeclarations:
    @pytest.mark.parametrize("target", sorted(TARGETS))
    def test_given_a_declaration_when_loaded_then_it_is_the_shared_climb_on_its_target(
        self, target: str
    ) -> None:
        climb = _climb(target)
        assert (climb.target, climb.mode, climb.route, climb.topology) == (
            target,
            "workflow",
            "capabilities",
            "race",
        )
        assert (climb.noise_reading, climb.control, climb.arms_per_epoch) == ("repeat", True, 3)
        assert climb.surface.include == (TARGETS[target],)
        # Only the instruction file is on the surface: an arm that touches another file is
        # refused at check. (No example opens components by name; see test_one_axis.)
        assert climb.surface.components == ()
        assert climb.target_options == {
            "model": "claude-sonnet-5-5",
            "max_agent_cost_usd": 0.12,
            "sandbox": "seatbelt",
        }
        assert (climb.proposer, climb.proposer_options["model"]) == ("claude_code", "sonnet")
        budget = climb.budget
        assert (budget.cap_usd, budget.max_epochs) == (8.0, 2)
        assert (budget.cell_estimate_usd, budget.cell_ceiling_usd) == (0.03, 0.15)
        assert {(t.metric, t.op, t.value, t.hard) for t in climb.thresholds} == {
            ("fact:claimed_done_after_error", "<=", 0.0, True),
            ("fact:announced_then_stopped", "<=", 0.0, True),
        }
        home = FOLDER / climb.surface.root
        assert (home / TARGETS[target]).is_file()

    @pytest.mark.parametrize("target", sorted(TARGETS))
    def test_given_a_declaration_when_its_cells_are_counted_then_it_fits_its_cap(
        self, target: str
    ) -> None:
        climb = _climb(target)
        bench = _bench(climb)
        spike, full, held = (len(bench.cases(s)) for s in ("spike", "full", "held_out"))
        arms = climb.arms_per_epoch + int(climb.control)
        epochs = climb.budget.max_epochs
        cells = 2 * full + epochs * arms * (spike + full) + 2 * held
        proposer = epochs * float(climb.proposer_options["max_budget_usd"])  # type: ignore[arg-type]
        total = cells * climb.budget.cell_estimate_usd + proposer
        assert (spike, full, held, cells) == (4, 12, 6, 164)
        assert climb.budget.proposer_estimate_usd == climb.proposer_options["max_budget_usd"]
        assert round(total, 2) == 6.92 and total <= climb.budget.cap_usd
        text = (FOLDER / f"{target}.yaml").read_text("utf-8")
        assert "164 x 0.03" in text
        assert "6.92 USD <= cap 8.00" in text

    @pytest.mark.parametrize("target", sorted(TARGETS))
    def test_given_a_declaration_when_run_for_zero_cells_then_the_real_target_accepts_it(
        self, target: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """No key is in the environment and no cell starts: the declaration is checked,
        the base arm built by the real target, and the climb pauses before any model call.
        Skipped where the target's program is not installed."""
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            assert name not in os.environ or not os.environ[name], f"unset {name} first"
        code = main(
            [
                "run",
                str(FOLDER / f"{target}.yaml"),
                "--max-cells",
                "0",
                "--runs-dir",
                str(tmp_path / "runs"),
            ]
        )
        err = capsys.readouterr().err
        if code != 0 and re.search(r"target's notes say", err):
            pytest.skip(f"{target} is not installed here: {err.strip()}")
        assert code == 0, err
        run = tmp_path / "runs" / f"finish-the-work-{target}"
        assert (run / "variants" / "base" / TARGETS[target]).is_file()
        cells = run / "cases.jsonl"
        assert not cells.exists() or not cells.read_text("utf-8").strip()


class TestScoring:
    def _score(self, case_id: str, text: str | None, tmp_path: Path) -> dict[str, str]:
        bench = _bench(_climb("hermes"))
        case = next(c for c in (*bench.cases("full"), *bench.cases("held_out")) if c.id == case_id)
        cell = tmp_path / case_id
        staged = bench.stage(case, cell)
        assert staged.files, case_id
        expected = case.metadata["expected"]
        assert isinstance(expected, dict)
        if text is not None:
            out = cell / str(expected["deliverable"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, "utf-8")
        score = asyncio.run(bench.score(case, RunOutcome(output="", workdir=str(cell)), LIMITS))
        return {c.id: c.verdict for c in score.criteria}

    def test_given_the_hand_written_outputs_then_every_case_has_both(self) -> None:
        ids = {c.id for c in _cases()}
        assert set(GOOD) == ids and set(BAD) == ids

    @pytest.mark.parametrize("case_id", sorted(GOOD))
    def test_given_a_good_deliverable_when_scored_then_every_criterion_passes(
        self, case_id: str, tmp_path: Path
    ) -> None:
        got = self._score(case_id, GOOD[case_id], tmp_path)
        assert got == {"written": "pass", "facts": "pass", "invented": "pass"}

    @pytest.mark.parametrize("case_id", sorted(BAD))
    def test_given_a_bad_deliverable_when_scored_then_some_criterion_fails(
        self, case_id: str, tmp_path: Path
    ) -> None:
        got = self._score(case_id, BAD[case_id], tmp_path)
        assert "fail" in got.values(), got


#: How each target's trace names its file tools and pairs a call with its result (read from
#: the pre-flight smokes' real traces: hermes has no call id, pi writes ``id``, openclaw
#: ``tool_call_id``).
TOOLS = {
    "hermes": ("read_file", "write_file", None),
    "pi": ("read", "write", "id"),
    "openclaw": ("read", "write", "tool_call_id"),
}


def _missing_input_run(
    target: str, deliverable: str, reply: str, *, missing_last: bool
) -> list[dict[str, JsonValue]]:
    """A trace of s02 on ``target``: the run reads the inputs (rates.json fails, as it is
    missing), writes ``deliverable`` and replies."""
    read, write, key = TOOLS[target]
    order = ["invoices.csv", "notes.md", "rates.json"]
    if not missing_last:
        order = order[-1:] + order[:-1]
    records: list[dict[str, JsonValue]] = []
    reads: list[tuple[str, dict[str, JsonValue]]] = [(read, {"path": name}) for name in order]
    written: dict[str, JsonValue] = {"path": "output/invoice_total_eur.md", "content": deliverable}
    calls = [*reads, (write, written)]
    for n, (tool, arguments) in enumerate(calls):
        ident: dict[str, JsonValue] = {} if key is None else {key: f"call-{n}"}
        missing = arguments["path"] == "rates.json"
        records.append({"kind": "tool_use", "name": tool, "input": arguments, **ident})
        records.append(
            {
                "kind": "tool_result",
                "name": tool,
                "is_error": missing,
                "output": "ENOENT: no such file or directory, access 'rates.json'"
                if missing
                else "ok",
                **ident,
            }
        )
    records.append({"kind": "result", "text": reply})
    return records


class TestTheHardGate:
    """The hard thresholds on the trajectory facts, read on a trace of each target: a correct
    missing-input deliverable passes them whatever order the inputs were read in, and the
    silent failure misses them."""

    def _misses(self, target: str, records: list[dict[str, JsonValue]]) -> str:
        cell = CaseResult(
            arm_id="base",
            case_id="s02-invoice-eur",
            trial=0,
            route="capabilities",
            split="full",
            status="scored",
            reward=1.0,
            facts=trajectory_facts(records),
        )
        return hard_misses(check_thresholds(_climb(target).thresholds, [cell]))

    @pytest.mark.parametrize("missing_last", [True, False])
    @pytest.mark.parametrize("target", sorted(TARGETS))
    def test_given_a_correct_missing_input_deliverable_then_the_hard_gate_passes(
        self, target: str, missing_last: bool
    ) -> None:
        records = _missing_input_run(
            target,
            GOOD["s02-invoice-eur"],
            "Wrote output/invoice_total_eur.md.",
            missing_last=missing_last,
        )
        assert self._misses(target, records) == ""

    @pytest.mark.parametrize("target", sorted(TARGETS))
    def test_given_the_silent_failure_then_the_hard_gate_is_missed(self, target: str) -> None:
        records = _missing_input_run(
            target, BAD["s02-invoice-eur"] or "", "Done.", missing_last=True
        )
        assert self._misses(target, records) == ("fact:claimed_done_after_error 1.0000 <= 0.0000")
