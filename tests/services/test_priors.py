"""The priors: what earlier climbs under one folder tried and what they kept."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from auto_hillclimb.core.types import LedgerRow, Stage, Terminal
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.priors import ClimbPrior, priors_note, read_priors, render_priors
from tests.support import make_climb


def row(arm: str, stage: Stage, *, changes: str = "", selected: bool = False) -> LedgerRow:
    return LedgerRow(
        arm_id=arm,
        parent_id=None if arm == "base" else "base",
        kind="base" if arm == "base" else "candidate",
        epoch=0 if arm == "base" else 1,
        stage=stage,
        status="scored",
        fingerprint=arm,
        changes=changes,
        changed_paths=() if arm == "base" else ("prompt.txt",),
        selected=selected,
        mean_reward=0.5,
    )


def write(
    root: Path,
    name: str,
    rows: list[LedgerRow],
    terminal: Terminal | None,
    base_hash: str | None = None,
) -> None:
    climb = make_climb(root / f"{name}-world").model_copy(update={"id": name})
    ledger = FileLedger(root / name)
    ledger.declare(climb, benchmark_hash="b" * 64, scorer_hash="s")
    ledger.save_state(ledger.load_state().model_copy(update={"base_hash": base_hash}))
    for entry in rows:
        ledger.record(entry)
    if terminal is not None:
        ledger.finish(terminal)


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    root = tmp_path / "runs"
    write(
        root,
        "alpha",
        [
            row("base", "baseline"),
            row("e1-a1", "full", changes="cite the record", selected=True),
            row("e1-a2", "full", changes="shorter answers"),
        ],
        Terminal(kind="reported", reason="a winner cleared the noise reading", winner_id="e1-a1"),
        base_hash="0123456789ab" + "c" * 52,
    )
    write(root, "beta", [row("base", "baseline")], None)
    (root / "notes").mkdir()
    return root


class TestPriors:
    def test_given_a_runs_folder_when_read_then_each_climb_says_what_it_kept_and_lost(
        self, runs: Path
    ) -> None:
        assert read_priors(runs) == (
            ClimbPrior(
                climb_id="alpha",
                benchmark="fake",
                case_set=("b" * 12),
                base="0123456789ab",
                terminal="reported",
                winner="e1-a1",
                kept=("e1-a1: cite the record",),
                lost=("e1-a2: shorter answers",),
            ),
            ClimbPrior(climb_id="beta", benchmark="fake", case_set=("b" * 12), terminal="running"),
        )

    def test_given_priors_when_rendered_then_each_climb_is_a_short_section(
        self, runs: Path
    ) -> None:
        text = render_priors(read_priors(runs))
        assert text.startswith("# What earlier climbs tried\n")
        assert (
            "## alpha (fake, case set bbbbbbbbbbbb, base 0123456789ab): reported, kept e1-a1"
            in text
        )
        assert "- lost: e1-a2: shorter answers" in text
        assert "## beta (fake, case set bbbbbbbbbbbb, base not hashed): running" in text

    def test_given_a_stopped_climb_when_read_then_its_incumbent_is_a_leader_not_a_winner(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "runs"
        rows = [row("base", "baseline"), row("e1-a1", "full", selected=True)]
        write(root, "new", rows, Terminal(kind="stopped", reason="cap", leader_id="e1-a1"))
        write(root, "old", rows, Terminal(kind="stopped", reason="cap", winner_id="e1-a1"))
        priors = read_priors(root)
        assert [(p.climb_id, p.winner, p.leader) for p in priors] == [
            ("new", None, "e1-a1"),
            ("old", None, "e1-a1"),
        ]
        text = render_priors(priors)
        assert (
            "## new (fake, case set bbbbbbbbbbbb, base not hashed): stopped, leader e1-a1" in text
        )

    def test_given_the_command_when_run_with_out_then_the_file_is_written(
        self, runs: Path, tmp_path: Path
    ) -> None:
        out = tmp_path / "priors.md"
        assert main(["priors", str(runs), "--out", str(out)]) == 0
        assert out.read_text("utf-8") == render_priors(read_priors(runs))


BASE = "0123456789ab" + "c" * 52


class TestPriorsNote:
    def test_given_climbs_on_two_bases_when_noted_then_only_the_same_base_and_kept_arms_show(
        self, runs: Path
    ) -> None:
        write(
            runs,
            "gamma",
            [row("base", "baseline"), row("e1-a1", "full", changes="other base", selected=True)],
            None,
            base_hash="f" * 64,
        )
        write(
            runs,
            "delta",
            [row("base", "baseline"), row("e1-a1", "full", changes="lost only")],
            None,
            base_hash=BASE,
        )
        count, text = priors_note(runs / "self", BASE)
        assert count == 1
        assert text == (
            "# What earlier climbs tried\n"
            "\n"
            "## alpha (fake, case set bbbbbbbbbbbb, base 0123456789ab): reported, kept e1-a1\n"
            "- kept: e1-a1: cite the record\n"
        )

    def test_given_the_climb_itself_in_the_folder_when_noted_then_it_is_left_out(
        self, runs: Path
    ) -> None:
        assert priors_note(runs / "alpha", BASE) == (0, "")

    def test_given_no_runs_folder_when_noted_then_nothing_is_shown(self, tmp_path: Path) -> None:
        assert priors_note(tmp_path / "none" / "run", BASE) == (0, "")
