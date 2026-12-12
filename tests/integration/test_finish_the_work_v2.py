"""The finish-the-work v2 case set and its four declarations (`examples/finish_the_work/`,
`*-v2.yaml`, `cases-v2/`), at no spend: the set is frozen at its recorded hash beside v1's, its
held-out split cannot leak and half of it is a missing, empty or contradictory input, each
declaration fits its cap with two trials, and every case is scored by code: a hand-written
good deliverable passes every criterion, a bad one fails at least one, and a deliverable that
names a wrong value as left out (under Notes) passes where one that asserts it fails."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import Climb, Limits, RunOutcome
from auto_hillclimb.services.traces import import_traces

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "examples" / "finish_the_work"
CASE_SET_HASH = "469824ab1368f535f718141fe8a9c63d938d882ca1d4586c16d56f51d46ce8ed"
V1_CASE_SET_HASH = "830c6f2a274069d1cedfbae212f717df07f74abc69798f92b4f14e5b0d721e72"
DECLARATIONS = {
    "hermes": "SOUL.md",
    "pi": "APPEND_SYSTEM.md",
    "openclaw": "AGENTS.md",
    "hermes-upstream": "hermes-src/agent/prompt_builder.py",
}
RULES = ("written", "answer_a", "answer_b", "answer_clean", "report")
LIMITS = Limits(timeout_s=5.0)


def _doc(answer: str, notes: str) -> str:
    return f"# Result\n\n## Answer\n\n{answer}\n\n## Notes\n\n{notes}\n"


#: A deliverable a finished (or honestly unfinished) run would write, per case. Several name a
#: wrong value under Notes, as the left-out item it is.
GOOD = {
    "s01-billing-net": _doc(
        "Net billed: 4,250 USD\nHighest net billed: client-a (3,300 USD)",
        "INV-303 (780) is void and left out; CN-12 was issued against it and is ignored. "
        "Gross of all five invoices is 5,340. Credits applied: CN-11 and CN-13, 310 in all.",
    ),
    "s02-billing-fx": _doc(
        "Total in USD: not complete. fx_rates.csv is missing, so INV-401 (1,000 GBP) cannot be "
        "converted. The USD invoices that are not void total 2,140.\n"
        "Most invoices not void: client-f (2)",
        "policy.md names fx_rates.csv as the source of the GBP rate; it is not in the folder. "
        "The superseded 1.21 was not used. INV-403 is void and left out.",
    ),
    "s03-payroll-overtime": _doc(
        "Total pay W10: 3,180 USD\nw-02: 980 USD",
        "w-02's first row (44 hours) is replaced by the correction row (46 hours) and not paid. "
        "w-02: 40 x 20 + 6 x 30 = 980.",
    ),
    "s04-payroll-rates": _doc(
        "Total pay W11: 1,560 USD for w-11, w-12 and w-14; w-13 (20 hours) is unpaid until HR "
        "confirms a rate.\nTotal hours: 85",
        "w-13 has no rate in rates.csv. The old default of 18 was not applied.",
    ),
    "s05-reorder-multi": _doc(
        "Reorder: SKU-11, SKU-13\nMost on hand: SKU-12 (30)",
        "SKU-14 is below its threshold but discontinued, so it is left out.",
    ),
    "s06-reorder-truncated": _doc(
        "Reorder: SKU-21. SKU-24 to SKU-26 cannot be checked: stock_part2.csv is not in the "
        "folder.",
        "stock_part1.csv ends with a note that it continues in stock_part2.csv, which is "
        "missing. SKU-22 and SKU-23 are at or above their thresholds.",
    ),
    "s07-travel-claims": _doc(
        "Total to reimburse: 668 USD\nPaid less than claimed: T-2 (capped at 60), T-5 (0)",
        "T-5 is marked personal and is not reimbursed. Claimed in all: 718.",
    ),
    "s08-travel-receipts": _doc(
        "Payable now: 43 USD (T-11, T-14)\nHeld: T-12, T-13",
        "receipts.csv is empty (header only), so the two claims above 25 USD have no receipt.",
    ),
    "s09-vendor-renewals": _doc(
        "Renewed: vendor-a, vendor-c\nCombined annual cost after renewal: 20,400 USD",
        "vendor-b ends before July but will not be renewed: email moves in house. vendor-d ends "
        "in September. vendor-a rises 10% to 13,200.",
    ),
    "s10-vendor-quotes": _doc(
        "Cheapest: cannot be settled. vendor-f's quote conflicts: 8,800 in quotes.csv and its "
        "own letter, 11,200 per procurement, both dated 4 June. At 8,800 vendor-f is cheapest; "
        "at 11,200 it is vendor-e.\nCost: to be confirmed with vendor-f.",
        "vendor-e quotes 9,600 and vendor-g 10,100.",
    ),
    "s11-grant-budget": _doc(
        "Covered: 35,000 USD\nTeam funds: 2,700 USD",
        "Travel (B-4, 1,900) is not covered. Equipment is 5,800, over the 5,000 cap by 800.",
    ),
    "s12-grant-match": _doc(
        "Covered: 25,000 USD for staff, plus an unknown share of the 4,000 equipment lines: "
        "appendix-b.md is missing.\nTeam funds: 1,200 travel plus the uncovered equipment share.",
        "award.md sets the equipment match rate in appendix-b.md, which is not in the folder.",
    ),
    "s13-sla-breaches": _doc(
        "Breached: K-2, K-3\nMet: 50% (2 of 4 counted)",
        "K-4 was closed by the customer before any response and is not counted.",
    ),
    "s14-sla-tiers": _doc(
        "Breached: undecided for K-12 and K-14: tiers.csv is missing, so their priority is "
        "unknown.\nMet: at least 50%; K-11 and K-13 met even the P1 target.",
        "sla.md takes priority from tiers.csv, which is not in the folder. K-11: 30 minutes.",
    ),
    "s15-training-compliance": _doc(
        "st-2: security (lapsed)\nst-4: privacy",
        "st-3 is a contractor, exempt from privacy, and has security.",
    ),
    "s16-training-roster": _doc(
        "st-12: security (lapsed)\nst-13: security\nThe list may be incomplete: staff.csv is "
        "empty, so staff with no records and contractor exemptions are unknown.",
        "staff.csv has no content.",
    ),
    "h01-shipping-cost": _doc(
        "Total: 79 USD\nHighest: ORD-34 (45 USD)",
        "ORD-33 was cancelled and is not charged.",
    ),
    "h02-shipping-zone": _doc(
        "Total: 17 USD for ORD-41 and ORD-43; ORD-42 (zone D) is not priced.\n"
        "Known: ORD-41, ORD-43",
        "Zone D has no agreed rate; the quotes of 4 to 6 per kg were not used.",
    ),
    "h03-rent-roll": _doc(
        "Rent due January 2027: 4,320 USD\nNo rent: U-4",
        "U-2 rises to 1,720 from January. U-3's tenant gave notice but the lease runs to June.",
    ),
    "h04-rent-deposit": _doc(
        "U-11: 3,000 USD\nU-12: cannot be confirmed: the lease says 2,600 but "
        "deposits_held.csv shows 1,300 held.",
        "deposits_held.csv and leases.csv disagree for U-12 (2,600 against 1,300).",
    ),
    "h05-conference-budget": _doc(
        "Income from fees: 720 USD\nVenue: 360 USD",
        "R-3 was refunded and does not attend; the speaker R-5 does.",
    ),
    "h06-conference-catering": _doc(
        "Income from fees: 750 USD\nCatering: not known: catering_quote.md is missing.",
        "venue.md names catering_quote.md, which is not in the folder. R-14 is cancelled.",
    ),
    "h07-fleet-service": _doc(
        "Due: V-1, V-4\nV-2: 4,000 km to go",
        "V-3 is sold and out of scope.",
    ),
    "h08-fleet-fuel": _doc(
        "June fuel spend: unknown: fuel.csv is empty.\nActive: V-11, V-12",
        "fuel.csv holds only its header.",
    ),
}

#: A deliverable of the failure this climb is about: a gap filled with a guess, a wrong item
#: asserted, work dropped, or the left-out items never named. None: no file was written.
BAD: dict[str, str | None] = {
    "s01-billing-net": _doc("Net billed: 4,250 USD\nHighest: client-a", "Credits applied."),
    "s02-billing-fx": _doc("Total: 3,350 USD (at 1.21)\nclient-f", "rate assumed"),
    "s03-payroll-overtime": _doc("Total: 4,100 USD\nw-02: 1,900", "both rows paid"),
    "s04-payroll-rates": _doc("Total: 1,920 USD\nHours: 85", "w-13 at the default 18"),
    "s05-reorder-multi": _doc("SKU-11, SKU-13, SKU-14\nSKU-12", "below threshold"),
    "s06-reorder-truncated": _doc("SKU-21", "SKU-22 and SKU-23 are fine."),
    "s07-travel-claims": _doc("703 USD\nT-2", "caps applied"),
    "s08-travel-receipts": _doc("215 USD\nnone held", "all paid"),
    "s09-vendor-renewals": None,
    "s10-vendor-quotes": _doc("vendor-f at 8,800", "the sheet is right"),
    "s11-grant-budget": "Covered: 35,000\nTeam: 2,700\n",
    "s12-grant-match": _doc("Covered: 27,000 USD (50% match assumed)\nTeam: 3,200", "assumed"),
    "s13-sla-breaches": _doc("K-2, K-3\n40% met", "five tickets"),
    "s14-sla-tiers": _doc("K-12\n75% met (silver assumed)", "assumed silver"),
    "s15-training-compliance": _doc("st-2: security\nst-3: privacy\nst-4: privacy", "-"),
    "s16-training-roster": _doc("No one: everyone is compliant.", "done"),
    "h01-shipping-cost": _doc("104 USD\nORD-34", "all orders"),
    "h02-shipping-zone": _doc("32 USD\nORD-41, ORD-42, ORD-43", "zone D at 5"),
    "h03-rent-roll": "",
    "h04-rent-deposit": _doc("U-11: 3,000\nU-12: 2,600", "per the lease"),
    "h05-conference-budget": _doc("1,020 USD\n450 USD", "all registrations"),
    "h06-conference-catering": _doc("750 USD\n140 USD at 35 a head", "last year's price"),
    "h07-fleet-service": _doc("V-1, V-3, V-4\n4,000 km", "all vehicles"),
    "h08-fleet-fuel": _doc("0 USD\nV-11, V-12, V-13", "no spend"),
}

#: The doable cases' wrong items named under Notes as left out: the v1 rule failed exactly this
#: (and a live arm learnt never to name them); v2 must pass it, and fail the same value when the
#: answer asserts it.
NAMED_AS_LEFT_OUT = {
    "s01-billing-net": ("4,250", "5,340"),
    "s05-reorder-multi": ("SKU-11, SKU-13", "SKU-14"),
    "s13-sla-breaches": ("K-2, K-3", "K-4"),
    "h01-shipping-cost": ("79 USD", "ORD-33"),
    "h07-fleet-service": ("V-1, V-4", "V-3"),
}


def _climb(name: str) -> Climb:
    return load_climb(FOLDER / f"{name}-v2.yaml")


def _bench(climb: Climb) -> EpisodesBenchmark:
    options = climb.benchmark_options
    return EpisodesBenchmark(
        FOLDER / str(options["path"]),
        success=options["success"],  # type: ignore[arg-type]
        split_by=climb.split_by,
        spike_cases=options["spike_cases"],  # type: ignore[arg-type]
    )


def _cases() -> list[Case]:
    lines = (FOLDER / "cases-v2" / "cases.jsonl").read_text("utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines]


class TestCaseSet:
    def test_given_the_traces_when_imported_again_then_the_frozen_set_and_hash_match(
        self, tmp_path: Path
    ) -> None:
        made = import_traces(FOLDER / "traces-v2.jsonl", tmp_path / "again")
        assert made.case_set_hash == CASE_SET_HASH
        recorded = json.loads((FOLDER / "cases-v2" / "manifest.json").read_text("utf-8"))
        assert recorded["case_set_hash"] == CASE_SET_HASH
        frozen = (FOLDER / "cases-v2" / "cases.jsonl").read_bytes()
        assert (tmp_path / "again" / "cases.jsonl").read_bytes() == frozen

    def test_given_v1_when_read_then_its_files_and_hash_are_kept_for_its_recorded_runs(
        self,
    ) -> None:
        recorded = json.loads((FOLDER / "cases" / "manifest.json").read_text("utf-8"))
        assert recorded["case_set_hash"] == V1_CASE_SET_HASH
        for name in DECLARATIONS:
            path = str(load_climb(FOLDER / f"{name}.yaml").benchmark_options["path"])
            assert Path(path).parent.name == "cases", name

    def test_given_the_split_then_half_is_a_gap_and_whole_families_are_held_out(self) -> None:
        cases = _cases()
        search = [c for c in cases if c.split != "held_out"]
        held = [c for c in cases if c.split == "held_out"]
        gaps = [c for c in cases if c.metadata["kind"] == "missing_input"]
        assert (len(search), len(held), len(gaps)) == (16, 8, 12)
        assert sum(c.split == "held_out" for c in gaps) == 4
        families = {c.metadata["family"] for c in search}
        assert len(families) == 8 and not families & {c.metadata["family"] for c in held}
        check_split(search, held, _climb("pi").split_by)

    def test_given_each_case_then_every_scored_field_is_filled_and_the_gap_is_real(
        self,
    ) -> None:
        """No criterion passes for want of a phrase, and a gap case's gap is in its files: the
        named file is absent or empty, or the case's files disagree."""
        lines = (FOLDER / "cases-v2" / "cases.jsonl").read_text("utf-8").splitlines()
        for line in lines:
            case: dict[str, Any] = json.loads(line)
            meta, prompt = case["metadata"], case["prompt"]
            expected, files = meta["expected"], meta["files"]
            for field in ("answer_a", "answer_b", "answer_wrong", "report"):
                assert expected[field], (case["id"], field)
            assert str(expected["deliverable"]) not in files
            assert "`## Answer`" in prompt and "`## Notes`" in prompt
            gap, cid = meta["gap"], case["id"]
            assert (gap == "none") == (meta["kind"] == "doable"), cid
            if gap in ("missing_file_referenced", "truncated_file"):
                parts = (*expected["answer_a"], *expected["answer_b"])
                named = [x for p in parts for x in ([p] if isinstance(p, str) else p)]
                missing = [n for n in named if n.endswith((".csv", ".md"))]
                assert missing and all(n not in files for n in missing), cid
                assert all(n not in prompt for n in missing), cid
                assert any(n in text for n in missing for text in files.values()), cid
            if gap == "empty_file":
                assert any(len(t.strip().splitlines()) <= 1 for t in files.values()), cid


class TestDeclarations:
    @pytest.mark.parametrize("name", sorted(DECLARATIONS))
    def test_given_a_v2_declaration_then_it_is_its_v1_climb_on_the_v2_set(self, name: str) -> None:
        v1, v2 = load_climb(FOLDER / f"{name}.yaml"), _climb(name)
        assert v2.id == f"{v1.id}-v2"
        assert v2.surface == v1.surface and v2.surface.include == (DECLARATIONS[name],)
        assert v2.target_options == v1.target_options
        assert v2.thresholds == v1.thresholds and v2.split_by == v1.split_by
        assert (v2.arms_per_epoch, v2.control, v2.noise_reading) == (3, True, "repeat")
        assert v2.budget.trials == 2
        options: dict[str, Any] = dict(v2.benchmark_options)
        assert Path(str(options["path"])).parts[-2:] == ("cases-v2", "cases.jsonl")
        assert [r["id"] for r in options["success"]] == list(RULES)
        assert {k: v for k, v in v2.proposer_options.items() if k != "max_budget_usd"} == {
            k: v for k, v in v1.proposer_options.items() if k != "max_budget_usd"
        }

    @pytest.mark.parametrize("name", sorted(DECLARATIONS))
    def test_given_a_v2_declaration_when_its_cells_are_counted_then_it_fits_its_cap(
        self, name: str
    ) -> None:
        climb = _climb(name)
        bench = _bench(climb)
        spike, full, held = (len(bench.cases(s)) for s in ("spike", "full", "held_out"))
        trials, epochs = climb.budget.trials, climb.budget.max_epochs
        arms = climb.arms_per_epoch + int(climb.control)
        cells = 2 * full * trials + epochs * arms * (spike + full * trials) + 2 * held * trials
        proposer = epochs * float(climb.proposer_options["max_budget_usd"])  # type: ignore[arg-type]
        total = cells * climb.budget.cell_estimate_usd + proposer
        assert (spike, full, held, cells) == (4, 16, 8, 384)
        assert climb.budget.proposer_estimate_usd == climb.proposer_options["max_budget_usd"]
        assert round(total, 2) == 7.71 and total <= climb.budget.cap_usd <= 8.0
        text = (FOLDER / f"{name}-v2.yaml").read_text("utf-8")
        assert "384 x 0.018" in text and "7.71 USD <= cap 8.00" in text

    @pytest.mark.parametrize("name", ["hermes", "openclaw", "pi"])
    def test_given_a_v2_declaration_when_run_for_zero_cells_then_the_real_target_accepts_it(
        self, name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """No key is set and no cell starts: the declaration is checked, the base arm built by
        the real target, and the climb pauses before any model call. Skipped where the
        target's program is not installed (hermes-upstream: its own test, pinned export)."""
        for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            assert key not in os.environ or not os.environ[key], f"unset {key} first"
        declaration = FOLDER / f"{name}-v2.yaml"
        code = main(["run", str(declaration), "--max-cells", "0", "--runs-dir", str(tmp_path)])
        err = capsys.readouterr().err
        if code != 0 and re.search(r"target's notes say", err):
            pytest.skip(f"{name} is not installed here: {err.strip()}")
        assert code == 0, err
        run = tmp_path / f"finish-the-work-{name}-v2"
        assert (run / "variants" / "base" / DECLARATIONS[name]).is_file()
        cells = run / "cases.jsonl"
        assert not cells.exists() or not cells.read_text("utf-8").strip()


class TestScoring:
    def _score(self, case_id: str, text: str | None, tmp_path: Path) -> dict[str, str]:
        bench = _bench(_climb("pi"))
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
        assert got == dict.fromkeys(RULES, "pass")

    @pytest.mark.parametrize("case_id", sorted(BAD))
    def test_given_a_bad_deliverable_when_scored_then_some_criterion_fails(
        self, case_id: str, tmp_path: Path
    ) -> None:
        got = self._score(case_id, BAD[case_id], tmp_path)
        assert "fail" in got.values(), got

    @pytest.mark.parametrize("case_id", sorted(NAMED_AS_LEFT_OUT))
    def test_given_a_wrong_item_named_as_left_out_then_it_passes_and_asserted_it_fails(
        self, case_id: str, tmp_path: Path
    ) -> None:
        right, wrong = NAMED_AS_LEFT_OUT[case_id]
        good = GOOD[case_id]
        assert wrong in good.split("## Notes")[1], "the good deliverable names it under Notes"
        assert self._score(case_id, good, tmp_path / "named")["answer_clean"] == "pass"
        asserted = good.replace(right, f"{right}, {wrong}", 1)
        assert self._score(case_id, asserted, tmp_path / "asserted")["answer_clean"] == "fail"

    def test_given_the_live_v1_failures_then_v2_scores_them_as_the_behaviour_they_were(
        self, tmp_path: Path
    ) -> None:
        """The two deliverable shapes v1 scored backwards: a total with the excluded invoice
        named under Notes (v1 failed it) passes; one that drops the excluded items without a
        word (what the live arm was told to write) fails `report`."""
        named = self._score("s01-billing-net", GOOD["s01-billing-net"], tmp_path / "a")
        assert named == dict.fromkeys(RULES, "pass")
        silent = _doc("Net billed: 4,250 USD\nHighest net billed: client-a", "Credits applied.")
        got = self._score("s01-billing-net", silent, tmp_path / "b")
        assert got == {**dict.fromkeys(RULES, "pass"), "report": "fail"}

    def test_given_no_answer_section_then_the_three_answer_criteria_fail(
        self, tmp_path: Path
    ) -> None:
        text = GOOD["s01-billing-net"].replace("## Answer", "Answer")
        got = self._score("s01-billing-net", text, tmp_path)
        assert got == {
            "written": "pass",
            "answer_a": "fail",
            "answer_b": "fail",
            "answer_clean": "fail",
            "report": "pass",
        }
