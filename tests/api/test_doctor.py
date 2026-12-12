"""``doctor``: each prerequisite read from a stand-in machine, each failure with its fix."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from auto_hillclimb.api import doctor
from auto_hillclimb.api.cli import main
from auto_hillclimb.api.targets import NodeRange, node_version

SECRET = "sk-ant-api03-" + "NOTAREALVALUE" * 3


def _machine(
    tmp_path: Path,
    *,
    environ: dict[str, str] | None = None,
    node: str = "v22.20.0",
    docker: bool = True,
    free: int = 5_000_000_000,
) -> doctor.Machine:
    def said(argv: Sequence[str]) -> str | None:
        return {"uv": "uv 0.12.3"}.get(argv[0], node)

    return doctor.Machine(
        environ=environ or {},
        python=(3, 12, 9),
        which=lambda name: f"/bin/{name}",
        said=said,
        docker_up=lambda: docker,
        free_bytes=lambda path: free,
        importable=lambda name: True,
        cache=tmp_path,
    )


def _record_free(machine: doctor.Machine) -> list[Path]:
    """Every folder whose free space the doctor reads; each has 5 GB."""
    read: list[Path] = []

    def free(path: Path) -> int:
        read.append(path)
        return 5_000_000_000

    machine.free_bytes = free
    return read


def _hermes_home(tmp_path: Path) -> dict[str, str]:
    python = tmp_path / "hermes-env" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", "utf-8")
    (tmp_path / "hermes-src").mkdir()
    return {
        "AUTO_HILLCLIMB_HERMES_PYTHON": str(python),
        "AUTO_HILLCLIMB_HERMES_EXPORT": str(tmp_path / "hermes-src"),
        "AUTO_HILLCLIMB_HERMES_TEST_PYTHON": str(tmp_path / "none" / "python"),
        "ANTHROPIC_API_KEY": SECRET,
    }


def _run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    machine: doctor.Machine,
    *argv: str,
) -> tuple[int, str]:
    monkeypatch.setattr(doctor, "MACHINE", lambda: machine)
    code = main(["doctor", *argv])
    return code, capsys.readouterr().out


class TestDoctor:
    def test_given_a_ready_machine_for_hermes_when_checked_then_every_line_passes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        machine = _machine(tmp_path, environ=_hermes_home(tmp_path))
        code, out = _run(monkeypatch, capsys, machine, "--target", "hermes")
        assert (code, out) == (
            0,
            "ok    python: 3.12.9 (3.12 or later)\n"
            "ok    uv: uv 0.12.3\n"
            "ok    git: found\n"
            f"ok    hermes: the hermes environment's interpreter: "
            f"{tmp_path / 'hermes-env' / 'bin' / 'python'}\n"
            f"ok    hermes: the export of hermes's source: {tmp_path / 'hermes-src'}\n"
            f"note  hermes: the hermes test environment's interpreter: none at "
            f"{tmp_path / 'none' / 'python'}; needed only for a surface that holds hermes source"
            " (uv run auto-hillclimb target fetch hermes --ref REF   (or set "
            "AUTO_HILLCLIMB_HERMES_TEST_PYTHON to where it is))\n"
            "ok    key ANTHROPIC_API_KEY: set (the hermes agent on anthropic; the value is never "
            "read here)\n"
            f"ok    disk: 5.0 GB free under {tmp_path / 'hermes-src'} (1.0 GB or more)\n"
            "ready\n",
        )
        assert SECRET not in out

    def test_given_no_hermes_environment_when_checked_then_it_fails_with_the_fetch_command(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        environ = _hermes_home(tmp_path)
        environ["AUTO_HILLCLIMB_HERMES_PYTHON"] = str(tmp_path / "missing" / "python")
        del environ["ANTHROPIC_API_KEY"]
        code, out = _run(
            monkeypatch, capsys, _machine(tmp_path, environ=environ), "--target", "hermes"
        )
        assert code == 8
        assert (
            f"FAIL  hermes: the hermes environment's interpreter: none at "
            f"{tmp_path / 'missing' / 'python'}\n"
            "      fix: uv run auto-hillclimb target fetch hermes --ref REF   (or set "
            "AUTO_HILLCLIMB_HERMES_PYTHON to where it is)\n"
        ) in out
        assert (
            "FAIL  key ANTHROPIC_API_KEY: not set (the hermes agent on anthropic; the value is "
            "never read here)\n"
            "      fix: export ANTHROPIC_API_KEY=<your anthropic key>\n"
        ) in out
        assert out.endswith("not ready: run each fix above, then again\n")

    def test_given_a_node_too_old_for_pi_when_checked_then_it_fails_naming_the_versions(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        node = tmp_path / "pi-node" / "bin" / "node"
        node.parent.mkdir(parents=True)
        node.write_text("", "utf-8")
        (tmp_path / "pi-src").mkdir()
        environ = {
            "AUTO_HILLCLIMB_PI_NODE": str(node),
            "AUTO_HILLCLIMB_PI_EXPORT": str(tmp_path / "pi-src"),
            "OPENAI_API_KEY": SECRET,
        }
        machine = _machine(tmp_path, environ=environ, node="v20.11.1")
        code, out = _run(
            monkeypatch, capsys, machine, "--target", "pi", "--provider", "openai", "--json"
        )
        document = json.loads(out)
        assert (code, document["ok"]) == (8, False)
        failed = [c for c in document["checks"] if not c["ok"]]
        assert failed == [
            {
                "name": "pi: Node",
                "ok": False,
                "detail": f"v20.11.1 at {node} (22.19 or later)",
                "fix": f"unpack a Node 22.19 or later to {tmp_path / 'pi-node'}   (or set "
                "AUTO_HILLCLIMB_PI_NODE to a Node of that version)",
                "note": False,
            }
        ]
        assert SECRET not in out

    def test_given_terminal_bench_with_docker_down_and_little_disk_when_checked_then_both_fail(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        machine = _machine(tmp_path, docker=False, free=200_000_000)
        monkeypatch.setattr(doctor, "tb_cache", lambda: tmp_path / "tb")
        code, out = _run(monkeypatch, capsys, machine, "--benchmark", "terminal_bench", "--json")
        failed = {c["name"]: c["fix"] for c in json.loads(out)["checks"] if not c["ok"]}
        assert code == 8
        assert set(failed) == {"docker", "terminal_bench tasks", "disk"}
        assert failed["terminal_bench tasks"] == "uv run auto-hillclimb bench fetch terminal-bench"

    @pytest.mark.parametrize("named", [True, False])
    def test_given_a_target_when_disk_is_checked_then_it_reads_where_the_export_lives(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        named: bool,
    ) -> None:
        # The export may live on another volume than the cache: its free space is what a
        # fetch or a climb's variants spend.
        environ = _hermes_home(tmp_path / "elsewhere") if named else {}
        cache = tmp_path / "cache"
        cache.mkdir()
        machine = _machine(cache, environ=environ)
        read = _record_free(machine)
        _run(monkeypatch, capsys, machine, "--target", "hermes", "--json")
        where = tmp_path / "elsewhere" / "hermes-src" if named else cache
        assert read == [where]

    def test_given_an_export_named_but_not_made_when_disk_is_checked_then_its_parent_is_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        environ = {"AUTO_HILLCLIMB_HERMES_EXPORT": str(tmp_path / "volume" / "not-yet" / "src")}
        (tmp_path / "volume").mkdir()
        machine = _machine(tmp_path / "cache", environ=environ)
        read = _record_free(machine)
        _run(monkeypatch, capsys, machine, "--target", "hermes", "--json")
        assert read == [tmp_path / "volume"]

    def test_given_no_target_when_checked_then_only_the_machine_is_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        code, out = _run(monkeypatch, capsys, _machine(tmp_path), "--json")
        assert (code, [c["name"] for c in json.loads(out)["checks"]]) == (
            0,
            ["python", "uv", "disk"],
        )


class TestNodeRange:
    @pytest.mark.parametrize(
        ("said", "holds"),
        [("v24.16.0", True), ("v24.15.9", False), ("v25.2.0", False), ("v26.1.0", True)],
    )
    def test_given_openclaws_range_when_a_version_is_read_then_it_holds_or_not(
        self, said: str, holds: bool
    ) -> None:
        version = node_version(said)
        assert version is not None
        assert NodeRange((24, 16), below=(25, 0), also=(26, 1)).holds(version) is holds


class TestDoctorProposer:
    def test_given_claude_code_on_path_when_checked_then_it_passes_and_is_never_started(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        started: list[str] = []
        machine = _machine(tmp_path)
        said = machine.said
        machine.said = lambda argv: started.append(argv[0]) or said(argv)  # type: ignore[func-returns-value]
        code, out = _run(monkeypatch, capsys, machine, "--proposer", "claude_code")
        assert code == 0
        assert "ok    claude_code: claude: /bin/claude (its login is not checked here)\n" in out
        assert "claude" not in started

    def test_given_no_claude_on_path_when_checked_then_it_fails_with_the_install_command(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        machine = _machine(tmp_path)
        machine.which = lambda name: None if name == "claude" else f"/bin/{name}"
        code, out = _run(monkeypatch, capsys, machine, "--proposer", "claude_code")
        assert code == 8
        assert (
            "FAIL  claude_code: claude: not found on PATH (the proposer runs it)\n"
            "      fix: npm install -g @anthropic-ai/claude-code   "
            "(then run claude once to log in)\n"
        ) in out

    def test_given_a_proposer_that_runs_no_program_when_checked_then_nothing_is_added(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        machine = _machine(tmp_path)
        plain = _run(monkeypatch, capsys, machine)
        assert _run(monkeypatch, capsys, machine, "--proposer", "fake") == plain
