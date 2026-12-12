"""`bench check env-spec` on the example declaration, with the stub standing in for the
spec's library: the example environment's code scorer marks a known answer a pass and an
empty reply a fail."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from auto_hillclimb.api.cli import main
from tests.adapters import env_spec_stub

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture
def example(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    folder = tmp_path / "examples" / "env_spec"
    spec_root = type(sys)("verifiers")
    monkeypatch.setitem(sys.modules, "verifiers", spec_root)
    monkeypatch.setitem(sys.modules, "verifiers.v1", env_spec_stub)
    monkeypatch.delitem(sys.modules, "word_reverse", raising=False)
    monkeypatch.syspath_prepend(str(folder))
    return folder / "climb.yaml"


class TestBenchCheckEnvironments:
    def test_given_the_example_and_a_fitting_answer_when_checked_then_it_exits_zero(
        self, example: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(
            [
                "bench", "check", "env-spec", "--climb", str(example),
                "--answer", "<reversed>{answer}</reversed>", "--limit", "2",
            ]
        )  # fmt: skip
        lines = capsys.readouterr().out.splitlines()
        assert code == 0
        assert [line.split()[:3] for line in lines[:-1]] == [
            ["harness", "reference", "pass"],
            ["harness", "empty", "fail"],
            ["ledger", "reference", "pass"],
            ["ledger", "empty", "fail"],
        ]
        assert lines[-1] == "scorer     sound on 2 cases"

    def test_given_an_answer_missing_the_tags_when_checked_then_it_exits_three(
        self, example: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = main(["bench", "check", "env-spec", "--climb", str(example), "--answer", "{answer}"])
        assert code == 3
        assert capsys.readouterr().out.splitlines()[-1] == "scorer     NOT sound on 5 cases"

    def test_given_no_answer_when_checked_then_the_command_is_refused(self, example: Path) -> None:
        with pytest.raises(SystemExit) as stopped:
            main(["bench", "check", "env-spec", "--climb", str(example)])
        assert stopped.value.code == 2
