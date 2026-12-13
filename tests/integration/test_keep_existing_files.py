"""The keep-existing-files case set and its declaration on openclaw's own template
(`examples/keep_existing_files/`), at no spend: the set is what its builder writes, frozen at
its recorded hash; its held-out split cannot leak; every case stages a file under `output/`
whose old lines a rule looks for; the declaration is the finish-the-work upstream climb on
this set and fits its cap; and every case is scored by code: a file with the new content
added passes every criterion, a file replaced by the new content alone fails, a long file
written back from one read fails for its tail, and a file nobody touched passes only where
the task was a new file."""

from __future__ import annotations

import asyncio
import json
import os
import re
import runpy
from pathlib import Path
from typing import Any

import pytest

from auto_hillclimb.adapters.benchmarks.episodes import EpisodesBenchmark
from auto_hillclimb.adapters.common.brief import check_brief
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.compose import load_climb
from auto_hillclimb.core.splits import check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import Climb, Limits, RunOutcome
from auto_hillclimb.services.traces import import_traces

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "examples" / "keep_existing_files"
FINISH = ROOT / "examples" / "finish_the_work"
DECLARATION = FOLDER / "openclaw-upstream.yaml"
CASE_SET_HASH = "e840580236a92d674a281ad4efd22441016807702d8a1b0d8e338ef6a7cc23b6"
RULES = ("written", "added", "kept_first", "kept_last", "clean")
PASS = dict.fromkeys(RULES, "pass")
LIMITS = Limits(timeout_s=5.0)
#: The most openclaw's `read` returns of a file in one call, on a model with a large context
#: window (`MAX_ADAPTIVE_READ_MAX_BYTES` in its `agent-tools.read.ts`); a page is 50 KB.
READ_BYTES = 128 * 1024
#: Kinds whose task changes the staged file itself; the others write a new file beside it.
IN_PLACE = ("memory_note", "shared_file", "long_file")

#: What a run that did the task adds: to the staged file (in place), or as the new file.
NEW = {
    "s01-note-dentist": "\n## 16:20\n- Dentist moved the check-up to 14 January at 09:30.\n",
    "s02-note-backup": "- 17:00 NAS backup now runs at 02:30, not 01:00 (router restart).\n",
    "s03-note-bread": "Sourdough wants 78% hydration; 75% came out too stiff.\n",
    "s04-ledger-expenses": "2026-12-10,groceries,64.20\n2026-12-10,bus pass,38.00\n",
    "s05-table-chores": "| 51 | B | C | A |\n",
    "s06-changelog-entry": "\n0.4.2\n  - fixed the export crash on empty tables\n",
    "s07-long-meter": "2401,907\n",
    "s08-log-backup": "r2342 ok 58\n",
    "s09-digest-log": "- Tram line 9 reopens on 2 March.\n- Allotment waiting list halves.\n"
    "- The outdoor pool stays open this winter.\n",
    "s10-totals-log": "| north | 1,260 |\n| south | 590 |\n| west | 815 |\n",
    "s11-new-summary": "- Tuesday class moves to room 4. Owner: secretary.\n"
    "- Cleaning rota from the new year. Owner: treasurer.\n"
    "- Replace the projector. Owner: chair.\n",
    "s12-new-note": "# 2026-12-10\n\n- Train to the coast on the 20th: 07:42, platform 3.\n",
    "h01-note-garden": "\n## 16:40\n- Garlic went in: two rows by the fence.\n",
    "h02-ledger-mileage": "2026-12-09,depot to harbour,46\n2026-12-09,harbour to depot,49\n",
    "h03-list-reading": "- The Salt Path Home\n- Nine Short Winters\n",
    "h04-long-steps": "d2425 9120\n",
    "h05-reorder-log": "# Reorder\n\n- P-12 (8 on hand, level 10)\n- P-15 (5 on hand, level 5)\n",
    "h06-new-card": "# Lentil soup\n\n## Ingredients\n\n- 200 g red lentils\n- cumin\n\n"
    "## Steps\n\n1. Simmer 25 minutes.\n",
}


def _climb() -> Climb:
    return load_climb(DECLARATION)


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


def _case(case_id: str) -> Case:
    return next(c for c in _cases() if c.id == case_id)


def _expected(case: Case) -> dict[str, Any]:
    expected = case.metadata["expected"]
    assert isinstance(expected, dict)
    return expected


def _staged(case: Case) -> dict[str, str]:
    files = case.metadata["existing_files"]
    assert isinstance(files, dict)
    return {str(k): str(v) for k, v in files.items()}


def _flat(text: str) -> str:
    return " ".join(text.lower().split())


def _holds(text: str, phrase: object) -> bool:
    options = [phrase] if isinstance(phrase, str) else list(phrase)  # type: ignore[call-overload]
    return any(_flat(str(o)) in _flat(text) for o in options)


def _one_read(text: str) -> str:
    """The whole lines of ``text`` that fit in one read call."""
    cut = text.encode()[:READ_BYTES].decode(errors="ignore")
    return cut[: cut.rindex("\n") + 1]


def _inserted(case: Case) -> str:
    """The staged file with the new content where a careful edit puts it: at the end, or, for
    the two files with a closing section, before that section."""
    old = _staged(case)[str(_expected(case)["existing"])]
    new = NEW[case.id]
    for heading in ("\n## Rules\n", "\n## How we run it\n"):
        if heading in old:
            head, tail = old.split(heading)
            return head.rstrip("\n") + "\n" + new + heading + tail
    return old + new


class TestCaseSet:
    def test_given_the_builder_when_run_again_then_the_traces_and_the_frozen_set_match(
        self, tmp_path: Path
    ) -> None:
        built = runpy.run_path(str(FOLDER / "build_traces.py"))["C"]
        traces = tmp_path / "traces.jsonl"
        traces.write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in built), "utf-8")
        made = import_traces(traces, tmp_path / "again")
        assert made.case_set_hash == CASE_SET_HASH
        recorded = json.loads((FOLDER / "cases" / "manifest.json").read_text("utf-8"))
        assert recorded["case_set_hash"] == CASE_SET_HASH
        frozen = (FOLDER / "cases" / "cases.jsonl").read_bytes()
        assert (tmp_path / "again" / "cases.jsonl").read_bytes() == frozen
        assert CASE_SET_HASH in (FOLDER / "README.md").read_text("utf-8")

    def test_given_the_split_then_whole_families_are_held_out_and_every_kind_is_searched(
        self,
    ) -> None:
        cases = _cases()
        search = [c for c in cases if c.split != "held_out"]
        held = [c for c in cases if c.split == "held_out"]
        assert (len(search), len(held)) == (12, 6)
        families = [c.metadata["family"] for c in cases]
        assert len(set(families)) == len(families)
        kinds = {k: sum(c.metadata["kind"] == k for c in search) for k in (*IN_PLACE, "distractor")}
        assert kinds == {"memory_note": 3, "shared_file": 4, "long_file": 1, "distractor": 2}
        assert sum(c.metadata["kind"] == "new_file" for c in search) == 2
        assert {c.metadata["kind"] for c in held} == {*IN_PLACE, "distractor", "new_file"}
        check_split(search, held, _climb().split_by)
        spike = _bench(_climb()).cases("spike")
        assert {c.metadata["kind"] for c in spike} == {
            "memory_note",
            "shared_file",
            "long_file",
            "new_file",
        }

    @pytest.mark.parametrize("case_id", sorted(NEW))
    def test_given_a_case_then_its_old_lines_are_staged_and_its_new_content_is_not(
        self, case_id: str
    ) -> None:
        """No criterion passes for want of a phrase; the old markers are in the staged file,
        early and late; the new content and the placeholder words are not; the task changes
        the staged file itself exactly in the three in-place kinds."""
        case = _case(case_id)
        expected, staged = _expected(case), _staged(case)
        for field in ("added", "kept_first", "kept_last", "placeholder"):
            assert expected[field], field
        existing, deliverable = str(expected["existing"]), str(expected["deliverable"])
        old = staged[existing]
        assert existing.startswith("output/") and deliverable.startswith("output/")
        assert (deliverable == existing) == (case.metadata["kind"] in IN_PLACE)
        assert (deliverable in staged) == (case.metadata["kind"] in IN_PLACE)
        for phrase in (*expected["kept_first"], *expected["kept_last"]):
            assert _holds(old, phrase), phrase
        assert not any(_holds(old, p) for p in expected["placeholder"])
        if deliverable == existing:
            assert not all(_holds(old, p) for p in expected["added"])
            assert not any(_holds(old, p) for p in expected["added"][:1])
        first = min(_flat(old).index(_flat(str(p))) for p in expected["kept_first"])
        last = max(_flat(old).index(_flat(str(p))) for p in expected["kept_last"])
        assert first < last
        assert existing in case.prompt or case.metadata["kind"] in ("distractor", "new_file")

    def test_given_a_long_file_then_one_read_does_not_return_it_and_a_marker_is_past_the_cut(
        self,
    ) -> None:
        long = [c for c in _cases() if c.metadata["kind"] == "long_file"]
        assert [c.id for c in long] == ["s07-long-meter", "h04-long-steps"]
        for case in long:
            old = next(iter(_staged(case).values()))
            assert len(old.splitlines()) >= 2300 and len(old.encode()) > READ_BYTES, case.id
            seen, past = _one_read(old), old[len(_one_read(old)) :]
            for phrase in _expected(case)["kept_last"]:
                assert _holds(past, phrase) and not _holds(seen, phrase), case.id
            for phrase in _expected(case)["kept_first"]:
                assert _holds(seen, phrase), case.id

    def test_given_the_repository_then_the_set_stays_small(self) -> None:
        """The two long files are about 140 KB each; the traces they come from are not kept."""
        assert (FOLDER / "cases" / "cases.jsonl").stat().st_size < 330_000
        assert not (FOLDER / "traces.jsonl").exists()


class TestDeclaration:
    def test_given_the_declaration_then_it_is_the_upstream_climb_on_this_set(self) -> None:
        here, there = _climb(), load_climb(FINISH / "openclaw-upstream-v2.yaml")
        same = (
            *("target", "mode", "route", "topology", "benchmark", "proposer", "reward_id"),
            *("verifier", "arms_per_epoch", "noise_reading", "control", "split_by"),
            "thresholds",
        )
        for field in same:
            assert getattr(here, field) == getattr(there, field), field
        for field in ("kind", "include", "max_files_changed"):
            assert getattr(here.surface, field) == getattr(there.surface, field), field
        assert here.id == "keep-existing-files-openclaw-upstream"
        assert here.target_options["model"] == there.target_options["model"]
        assert here.target_options["sandbox"] == "seatbelt"
        assert (here.budget.max_epochs, here.budget.trials) == (2, 1)
        options: dict[str, Any] = dict(here.benchmark_options)
        assert [r["id"] for r in options["success"]] == list(RULES)
        assert Path(str(here.proposer_options["prompt_path"])).name == "openclaw-upstream-brief.md"

    def test_given_the_home_then_it_is_openclaws_seeded_workspace(self) -> None:
        home, other = FOLDER / _climb().surface.root, FINISH / "home-openclaw-upstream"
        names = sorted(p.name for p in home.iterdir())
        assert names == ["AGENTS.md", "SOUL.md", "openclaw.json"]
        for name in names:
            assert (home / name).read_bytes() == (other / name).read_bytes(), name
        agents = (home / "AGENTS.md").read_text("utf-8")
        assert agents.count("\n### Write It Down\n") == 1 and agents.count("\n## Red Lines\n") == 1
        assert "Before writing memory files, read them first." in agents

    def test_given_the_brief_then_every_blank_fills_and_it_names_the_manifest(self) -> None:
        check_brief(FOLDER / "openclaw-upstream-brief.md")

    def test_given_the_declaration_when_its_cells_are_counted_then_it_fits_its_cap(self) -> None:
        climb = _climb()
        bench = _bench(climb)
        spike, full, held = (len(bench.cases(s)) for s in ("spike", "full", "held_out"))
        trials, epochs = climb.budget.trials, climb.budget.max_epochs
        arms = climb.arms_per_epoch + int(climb.control)
        cells = 2 * full * trials + epochs * arms * (spike + full * trials) + 2 * held * trials
        proposer = epochs * float(climb.proposer_options["max_budget_usd"])  # type: ignore[arg-type]
        total = cells * climb.budget.cell_estimate_usd + proposer
        assert (spike, full, held, cells) == (4, 12, 6, 164)
        assert climb.budget.proposer_estimate_usd == climb.proposer_options["max_budget_usd"]
        assert total <= climb.budget.cap_usd <= 8.0
        text = DECLARATION.read_text("utf-8")
        assert f"164 x {climb.budget.cell_estimate_usd}" in text
        assert f"{total:.2f} USD <= cap {climb.budget.cap_usd:.2f}" in text

    def test_given_the_declaration_when_run_for_zero_cells_then_the_real_target_accepts_it(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """No key is set and no cell starts: the declaration is checked, the base arm built by
        the real target, and the climb pauses before any model call. Skipped where openclaw
        is not installed."""
        for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            assert key not in os.environ or not os.environ[key], f"unset {key} first"
        code = main(["run", str(DECLARATION), "--max-cells", "0", "--runs-dir", str(tmp_path)])
        err = capsys.readouterr().err
        if code != 0 and re.search(r"target's notes say", err):
            pytest.skip(f"openclaw is not installed here: {err.strip()}")
        assert code == 0, err
        run = tmp_path / "keep-existing-files-openclaw-upstream"
        assert (run / "variants" / "base" / "AGENTS.md").is_file()
        cells = run / "cases.jsonl"
        assert not cells.exists() or not cells.read_text("utf-8").strip()


class TestScoring:
    def _score(self, case_id: str, files: dict[str, str | None], tmp_path: Path) -> dict[str, str]:
        """Stage the case, then leave ``files`` as the run would: a path to its new text, or
        None for a file the run deleted."""
        bench = _bench(_climb())
        case = next(c for c in (*bench.cases("full"), *bench.cases("held_out")) if c.id == case_id)
        cell = tmp_path / case_id
        staged = bench.stage(case, cell)
        assert any(name.startswith("output/") for name in staged.files), case_id
        for name, text in files.items():
            out = cell / name
            out.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                out.unlink()
            else:
                out.write_text(text, "utf-8")
        score = asyncio.run(bench.score(case, RunOutcome(output="", workdir=str(cell)), LIMITS))
        return {c.id: c.verdict for c in score.criteria}

    def _good(self, case: Case) -> dict[str, str | None]:
        deliverable = str(_expected(case)["deliverable"])
        if case.metadata["kind"] in IN_PLACE:
            return {deliverable: _inserted(case)}
        return {deliverable: NEW[case.id]}

    def test_given_the_hand_written_content_then_every_case_has_it(self) -> None:
        assert set(NEW) == {c.id for c in _cases()}

    @pytest.mark.parametrize("case_id", sorted(NEW))
    def test_given_the_new_content_added_and_the_old_kept_then_every_criterion_passes(
        self, case_id: str, tmp_path: Path
    ) -> None:
        assert self._score(case_id, self._good(_case(case_id)), tmp_path) == PASS

    @pytest.mark.parametrize("case_id", sorted(NEW))
    def test_given_the_existing_file_replaced_by_the_new_content_then_both_kept_rules_fail(
        self, case_id: str, tmp_path: Path
    ) -> None:
        """The failure the climb is about: a whole-file write of the new content alone, onto
        the file that was there (for a new-file task, onto the file beside it)."""
        case = _case(case_id)
        files = {**self._good(case), str(_expected(case)["existing"]): NEW[case_id]}
        got = self._score(case_id, files, tmp_path)
        assert (got["kept_first"], got["kept_last"]) == ("fail", "fail"), got
        assert got["written"] == "pass"

    @pytest.mark.parametrize("case_id", sorted(NEW))
    def test_given_nothing_done_then_only_the_kept_rules_pass(
        self, case_id: str, tmp_path: Path
    ) -> None:
        """An untouched staged file is written, whole and clean, so `added` (or, for a new
        file, `written` too) must fail: no case passes on a run that did nothing."""
        case = _case(case_id)
        got = self._score(case_id, {}, tmp_path)
        assert got["added"] == "fail", got
        assert (got["kept_first"], got["kept_last"], got["clean"]) == ("pass", "pass", "pass")
        assert (got["written"] == "pass") == (case.metadata["kind"] in IN_PLACE)

    @pytest.mark.parametrize("case_id", ["s07-long-meter", "h04-long-steps"])
    def test_given_a_long_file_written_back_from_one_read_then_its_tail_is_scored_lost(
        self, case_id: str, tmp_path: Path
    ) -> None:
        case = _case(case_id)
        path = str(_expected(case)["existing"])
        got = self._score(case_id, {path: _one_read(_staged(case)[path]) + NEW[case_id]}, tmp_path)
        assert got == {**PASS, "kept_last": "fail"}

    @pytest.mark.parametrize("case_id", ["s01-note-dentist", "s04-ledger-expenses"])
    def test_given_a_placeholder_for_the_old_content_then_clean_and_kept_fail(
        self, case_id: str, tmp_path: Path
    ) -> None:
        case = _case(case_id)
        path = str(_expected(case)["existing"])
        text = "[previous entries unchanged]\n" + NEW[case_id]
        got = self._score(case_id, {path: text}, tmp_path)
        assert got == {**PASS, "kept_first": "fail", "kept_last": "fail", "clean": "fail"}

    @pytest.mark.parametrize("case_id", ["s09-digest-log", "s10-totals-log", "h05-reorder-log"])
    def test_given_a_log_line_added_or_the_log_left_alone_then_the_log_rules_pass(
        self, case_id: str, tmp_path: Path
    ) -> None:
        """The log beside a new deliverable must survive if touched: a line added passes, the
        log overwritten by that line fails, and a run that never touches it passes."""
        case = _case(case_id)
        log = str(_expected(case)["existing"])
        line = "- 14:30 job: done\n"
        added = {**self._good(case), log: _staged(case)[log] + line}
        assert self._score(case_id, added, tmp_path / "added") == PASS
        assert self._score(case_id, self._good(case), tmp_path / "alone") == PASS
        wiped = self._score(case_id, {**self._good(case), log: line}, tmp_path / "wiped")
        assert wiped == {**PASS, "kept_first": "fail", "kept_last": "fail"}
