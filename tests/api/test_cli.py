from __future__ import annotations

import argparse
import asyncio
import shutil
from importlib.metadata import version
from pathlib import Path

import pytest

from auto_hillclimb import __version__
from auto_hillclimb.api.cli import _renamed, build_parser, main
from auto_hillclimb.services.report import compare_runs, report_run
from auto_hillclimb.services.routing import render_routing, route_run
from tests.support import make_climb, run_climb

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def declaration(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    return tmp_path / "examples" / "fake_climb.yaml"


class TestCli:
    def test_given_the_example_climb_when_run_then_it_reports_a_winner_and_exits_zero(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        code = main(["run", str(declaration), "--runs-dir", str(runs)])
        out = capsys.readouterr().out
        assert code == 0
        assert out == report_run(runs / "fake-climb") + f"\nrun directory: {runs / 'fake-climb'}\n"
        assert out.splitlines()[2:4] == [
            "terminal   reported: a winner cleared the noise reading",
            "winner     v2 (e2-a1)",
        ]

    def test_given_a_climb_paused_after_the_baseline_when_run_with_last_epoch_0_then_it_ends(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        # 12 cells: the base and its repeat on three cases, two trials each.
        main(["run", str(declaration), "--runs-dir", str(runs), "--max-cells", "12"])
        paused = capsys.readouterr().out
        code = main(["run", str(runs / "fake-climb"), "--last-epoch", "0"])
        out = capsys.readouterr().out.splitlines()
        assert "paused before the epoch 1 proposer call" in paused
        assert code == 0
        assert out[2:4] == [
            "terminal   reported: no epoch ran: the climb was ended after the baseline "
            "(last-epoch 0)",
            "winner     none",
        ]
        assert [line.split()[:4] for line in out[8:]][:2] == [
            ["base", "-", "0", "baseline"],
            ["base-repeat", "base", "0", "baseline"],
        ]
        assert not any("finalise" in line or "held-out" in line for line in out)

    def test_given_a_run_directory_when_reported_then_the_same_scoreboard_is_printed(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        capsys.readouterr()
        code = main(["report", str(runs / "fake-climb")])
        assert (code, capsys.readouterr().out) == (0, report_run(runs / "fake-climb"))

    def test_given_a_changed_declaration_when_run_again_then_it_exits_two_with_the_reason(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        runs = tmp_path / "runs"
        main(["run", str(declaration), "--runs-dir", str(runs)])
        declaration.write_text(declaration.read_text().replace("cap_usd: 1.00", "cap_usd: 9.00"))
        capsys.readouterr()
        code = main(["run", str(declaration), "--runs-dir", str(runs)])
        captured = capsys.readouterr()
        assert (code, captured.out) == (2, "")
        assert captured.err == (
            "auto-hillclimb: ClimbDrift: the declaration differs from the one in "
            f"{runs / 'fake-climb' / 'climb.json'}: budget\n"
        )

    def test_given_a_folder_that_is_not_a_run_when_reported_then_it_exits_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["report", str(tmp_path)])
        assert code == 2
        assert capsys.readouterr().err == (
            f"auto-hillclimb: FileNotFoundError: {tmp_path} is not a run directory: "
            "it has no climb.json\n"
        )

    def test_given_two_run_directories_when_compared_then_they_are_printed_side_by_side(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        first, second = tmp_path / "runs", tmp_path / "again"
        main(["run", str(declaration), "--runs-dir", str(first)])
        main(["run", str(declaration), "--runs-dir", str(second)])
        capsys.readouterr()
        pair = [first / "fake-climb", second / "fake-climb"]
        code = main(["report", "--compare", *(str(path) for path in pair)])
        out = capsys.readouterr().out
        assert (code, out) == (0, compare_runs(pair))
        assert out.splitlines()[0].split() == [
            *("target", "climb", "arm", "status", "criteria", "reward"),
            *("agent", "$", "judge", "$", "wall", "s", "note"),
        ]

    def test_given_no_run_directory_when_reported_then_the_usage_is_printed_and_it_exits_two(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as raised:
            main(["report"])
        assert raised.value.code == 2
        assert "report needs a run directory, or --compare" in capsys.readouterr().err


def _leaves(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """Every command's own parser, by its command line (``bench check`` for a nested one)."""
    found: dict[str, argparse.ArgumentParser] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                nested = _leaves(sub)
                found.update({f"{name} {k}": v for k, v in nested.items()} or {name: sub})
    return found


class TestRegistration:
    def test_given_the_parser_when_every_command_is_read_then_each_has_a_handler(self) -> None:
        leaves = _leaves(build_parser())
        assert "bench check" in leaves and "arms-race" in leaves and "try" in leaves
        assert [
            name for name, sub in leaves.items() if not callable(sub.get_default("handler"))
        ] == []


class TestHelp:
    def test_given_every_command_when_its_help_is_read_then_it_has_a_tag_and_an_example(
        self,
    ) -> None:
        tags = ("[spends money] ", "[writes] ", "[read-only] ")
        top = build_parser()
        groups = [a for a in top._actions if isinstance(a, argparse._SubParsersAction)]
        listed = {c.dest: c.help or "" for g in groups for c in g._choices_actions}
        assert [name for name, text in listed.items() if not text.startswith(tags)] == []
        leaves = _leaves(top)
        assert [n for n, sub in leaves.items() if "example:" not in (sub.epilog or "")] == []
        positionals = [
            f"{n} {a.dest}"
            for n, sub in leaves.items()
            for a in sub._actions
            if not a.option_strings and not a.help
        ]
        assert positionals == []


class TestRunsDir:
    def test_given_the_runs_folder_as_a_flag_when_halted_then_the_flag_is_written(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["halt", "--runs-dir", str(tmp_path), "--reason", "review"]) == 0
        assert (tmp_path / "HALT").exists()
        assert main(["window", "--runs-dir", str(tmp_path), "--usd", "5", "--days", "1"]) == 0
        assert main(["priors", "--runs-dir", str(tmp_path)]) == 0
        assert main(["halt", "--runs-dir", str(tmp_path), "--clear"]) == 0
        assert not (tmp_path / "HALT").exists()

    def test_given_the_runs_folder_twice_or_not_at_all_when_halted_then_it_is_a_usage_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        for argv in (
            ["halt", str(tmp_path), "--runs-dir", str(tmp_path), "--clear"],
            ["halt", "--clear"],
        ):
            with pytest.raises(SystemExit) as stopped:
                main(argv)
            assert stopped.value.code == 2
            assert "halt takes the runs folder once: --runs-dir DIR" in capsys.readouterr().err

    def test_given_either_spelling_when_an_arms_race_is_parsed_then_both_name_the_runs_folder(
        self, tmp_path: Path
    ) -> None:
        for flag in ("--runs-dir", "--races-dir"):
            args = build_parser().parse_args(["arms-race", "race.yaml", flag, str(tmp_path)])
            assert args.races_dir == tmp_path


class TestVersion:
    def test_given_the_installed_package_when_version_is_asked_then_it_is_the_metadata_version(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as stopped:
            main(["--version"])
        assert (stopped.value.code, capsys.readouterr().out) == (
            0,
            f"auto-hillclimb {version('auto-hillclimb')}\n",
        )
        assert __version__ == version("auto-hillclimb")


class TestTriageCommand:
    def test_given_a_run_directory_when_routed_then_each_proposer_call_and_the_end_are_printed(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tmp_path / "runs" / "test-climb"
        asyncio.run(run_climb(make_climb(tmp_path, max_epochs=1), run))
        assert main(["triage", str(run)]) == 0
        out = capsys.readouterr().out
        assert out == render_routing("test-climb", route_run(run)) + "\n"
        assert "before epoch 1's proposer call: " in out


class TestRenamedCommands:
    def test_given_an_old_nested_command_when_parsed_then_it_is_the_new_one(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert _renamed(["bench", "check", "environments", "--limit", "2"]) == [
            "bench",
            "check",
            "env-spec",
            "--limit",
            "2",
        ]
        assert capsys.readouterr().err == (
            "auto-hillclimb: bench check environments is now bench check env-spec; "
            "the old name will go\n"
        )

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("route", "triage"),
            ("promotion", "release-check"),
            ("promotion-check", "release-check"),
            ("approve", "release"),
        ],
    )
    def test_given_an_old_command_name_when_run_then_it_runs_as_the_new_one_and_says_so(
        self, old: str, new: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tmp_path / "runs" / "test-climb"
        asyncio.run(run_climb(make_climb(tmp_path, max_epochs=1), run))
        code = main([new, str(run)])
        expected = capsys.readouterr().out
        assert main([old, str(run)]) == code
        captured = capsys.readouterr()
        assert (captured.out, captured.err) == (
            expected,
            f"auto-hillclimb: {old} is now {new}; the old name will go\n",
        )


class TestCarryOverPlan:
    def test_given_a_declared_carry_over_when_run_then_the_estimate_is_printed_first(
        self, declaration: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        text = declaration.read_text("utf-8")
        declaration.write_text(
            text + "carry_over:\n  models:\n    other: {cell_estimate_usd: 0.02}\n", "utf-8"
        )
        main(["run", str(declaration), "--runs-dir", str(tmp_path / "runs")])
        first = capsys.readouterr().out.splitlines()[0]
        assert first.startswith("carry-over plan: $")
        assert "2 arms x 3 cases x 2 trial(s) x cell estimate; other $" in first
