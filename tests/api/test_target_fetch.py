"""``target fetch``, offline: the source is a small git repository made in a temp folder, and
every step that would install or build is recorded instead of run."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest

from auto_hillclimb.api import target
from auto_hillclimb.api.cli import main

Recorded = list[tuple[tuple[str, ...], Path | None, dict[str, str]]]


def _git(repo: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=test", *argv],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with two tagged versions of a target's source."""
    folder = tmp_path / "upstream"
    folder.mkdir()
    _git(folder, "init", "--quiet")
    (folder / "pyproject.toml").write_text('[project]\nname = "agent"\n', "utf-8")
    (folder / "uv.lock").write_text("version = 1\n", "utf-8")
    (folder / "VERSION").write_text("1\n", "utf-8")
    _git(folder, "add", ".")
    _git(folder, "commit", "--quiet", "-m", "one")
    _git(folder, "tag", "v1")
    (folder / "VERSION").write_text("2\n", "utf-8")
    _git(folder, "commit", "--quiet", "-am", "two")
    return folder


def _record_git(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Every git command the fetch runs, in order; each still runs."""
    called: list[tuple[str, ...]] = []
    real = target._git

    def record(*argv: str) -> bytes:
        called.append(argv)
        return real(*argv)

    monkeypatch.setattr(target, "_git", record)
    return called


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> Recorded:
    recorded: Recorded = []
    # A Node named in this shell would be the one the install runs under.
    monkeypatch.delenv("AUTO_HILLCLIMB_PI_NODE", raising=False)
    monkeypatch.delenv("AUTO_HILLCLIMB_OPENCLAW_NODE", raising=False)

    def record(argv: Sequence[str], cwd: Path | None, extra: Mapping[str, str]) -> None:
        recorded.append((tuple(argv), cwd, dict(extra)))

    monkeypatch.setattr(target, "RUN", record)
    return recorded


class TestTargetFetch:
    def test_given_a_local_checkout_when_hermes_is_fetched_then_the_ref_is_exported_and_linked(
        self,
        repo: Path,
        steps: Recorded,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        cache = tmp_path / "cache"
        argv = ["target", "fetch", "hermes", "--ref", "v1", "--from", str(repo)]
        assert main([*argv, "--cache-dir", str(cache)]) == 0
        dest = cache / "targets" / "hermes" / "v1"
        commit = _git(repo, "rev-parse", "v1")
        assert (dest / "hermes-src" / "VERSION").read_text("utf-8") == "1\n"
        assert json.loads((dest / "fetched.json").read_text("utf-8")) | {"at": ""} == {
            "target": "hermes",
            "ref": "v1",
            "commit": commit,
            "source": str(repo),
            "at": "",
            "container": False,
        }
        requirements = dest / "hermes-test-requirements.txt"
        assert steps == [
            (
                ("uv", "sync", "--frozen", "--no-dev", "--extra", "anthropic", "--python", "3.14"),
                dest / "hermes-src",
                {"UV_PROJECT_ENVIRONMENT": str(dest / "hermes-env")},
            ),
            (
                (
                    "uv", "export", "--frozen", "--no-emit-project", "--extra", "anthropic",
                    "--group", "dev", "--no-hashes", "-o", str(requirements),
                ),
                dest / "hermes-src",
                {},
            ),
            (("uv", "venv", str(dest / "hermes-test-env"), "--python", "3.14"), None, {}),
            (
                (
                    "uv", "pip", "install", "--no-deps", "-r", str(requirements),
                    "--python", str(dest / "hermes-test-env" / "bin" / "python"),
                ),
                None,
                {},
            ),
        ]  # fmt: skip
        assert (cache / "hermes-src").resolve() == (dest / "hermes-src").resolve()
        assert capsys.readouterr().out == (
            f"fetched hermes v1 ({commit}) into {dest}\n"
            f"linked {cache / 'hermes-src'} -> {dest / 'hermes-src'}\n"
            f"export AUTO_HILLCLIMB_HERMES_PYTHON={dest / 'hermes-env' / 'bin' / 'python'}\n"
            f"export AUTO_HILLCLIMB_HERMES_EXPORT={dest / 'hermes-src'}\n"
            "export AUTO_HILLCLIMB_HERMES_TEST_PYTHON="
            f"{dest / 'hermes-test-env' / 'bin' / 'python'}\n"
            "next: export the three lines above in this shell, then "
            "uv run auto-hillclimb doctor --target hermes\n"
        )

    def test_given_a_fetch_already_recorded_when_run_again_then_nothing_is_fetched_again(
        self, repo: Path, steps: Recorded, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["target", "fetch", "hermes", "--ref", "v1", "--from", str(repo)]
        argv += ["--cache-dir", str(tmp_path / "cache")]
        main(argv)
        steps.clear()
        capsys.readouterr()
        assert main(argv) == 0
        assert steps == []
        assert capsys.readouterr().out.splitlines()[0] == (
            f"hermes v1 already fetched into {tmp_path / 'cache' / 'targets' / 'hermes' / 'v1'}; "
            "nothing fetched again"
        )

    def test_given_a_file_url_when_pi_is_fetched_then_it_is_cloned_and_its_packages_installed(
        self, repo: Path, steps: Recorded, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cache = tmp_path / "cache"
        argv = ["target", "fetch", "pi", "--ref", "v1", "--from", repo.as_uri()]
        assert main([*argv, "--cache-dir", str(cache)]) == 0
        src = cache / "targets" / "pi" / "v1" / "pi-src"
        assert (src / "VERSION").read_text("utf-8") == "1\n"
        assert not (cache / "targets" / "pi" / "v1" / ".clone").exists()
        assert steps == [
            (
                ("npm", "ci", "--omit=dev", "--ignore-scripts"),
                src,
                {"npm_config_cache": str(cache / "pi-npm-cache")},
            ),
            (("npm", "--prefix", "packages/ai", "run", "hydrate-model-data"), src, {}),
        ]
        assert capsys.readouterr().out.splitlines()[-1] == (
            "next: export the line above in this shell, then "
            "uv run auto-hillclimb doctor --target pi"
        )

    def test_given_a_url_and_a_tag_when_hermes_is_fetched_then_only_that_commit_is_fetched(
        self,
        repo: Path,
        steps: Recorded,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        # A full clone of upstream hermes is 1.5 GB at its peak: a URL is fetched one commit
        # deep, never cloned whole.
        gits = _record_git(monkeypatch)
        cache = tmp_path / "cache"
        argv = ["target", "fetch", "hermes", "--ref", "v1", "--from", repo.as_uri()]
        assert main([*argv, "--cache-dir", str(cache)]) == 0
        dest = cache / "targets" / "hermes" / "v1"
        clone = str(dest / ".clone")
        assert gits[:2] == [
            ("init", "--bare", "--quiet", clone),
            ("-C", clone, "fetch", "--quiet", "--depth", "1", repo.as_uri(), "v1"),
        ]
        assert not any("clone" in g[:1] for g in gits)
        assert (dest / "hermes-src" / "VERSION").read_text("utf-8") == "1\n"
        assert json.loads((dest / "fetched.json").read_text("utf-8"))["commit"] == _git(
            repo, "rev-parse", "v1"
        )
        assert not (dest / ".clone").exists()
        assert capsys.readouterr().err == (
            f"hermes: fetching v1 from {repo.as_uri()} (that one commit)\n"
            f"hermes: installing its environment into {dest / 'hermes-env'}\n"
            f"hermes: installing its test environment into {dest / 'hermes-test-env'}\n"
        )

    def test_given_a_url_and_a_short_commit_when_fetched_then_it_is_resolved_and_fetched_alone(
        self,
        repo: Path,
        steps: Recorded,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        # A server fetches names and full commit ids, never a short one: the short id is
        # resolved in a history of commits alone, then that one commit is fetched.
        gits = _record_git(monkeypatch)
        full = _git(repo, "rev-parse", "v1")
        short = full[:9]
        cache = tmp_path / "cache"
        argv = ["target", "fetch", "pi", "--ref", short, "--from", repo.as_uri()]
        assert main([*argv, "--cache-dir", str(cache)]) == 0
        dest = cache / "targets" / "pi" / short
        clone, history = str(dest / ".clone"), str(dest / ".history")
        assert [g for g in gits if g[0] != "-C" or g[2] == "fetch"] == [
            ("init", "--bare", "--quiet", clone),
            ("-C", clone, "fetch", "--quiet", "--depth", "1", repo.as_uri(), short),
            ("clone", "--bare", "--quiet", "--filter=tree:0", repo.as_uri(), history),
            ("-C", clone, "fetch", "--quiet", "--depth", "1", repo.as_uri(), full),
        ]
        assert (dest / "pi-src" / "VERSION").read_text("utf-8") == "1\n"
        record = json.loads((dest / "fetched.json").read_text("utf-8"))
        assert (record["ref"], record["commit"]) == (short, full)
        assert not (dest / ".clone").exists() and not (dest / ".history").exists()
        assert capsys.readouterr().err.splitlines()[:2] == [
            f"pi: fetching {short} from {repo.as_uri()} (that one commit)",
            f"pi: {short} is a short commit id: resolving it from the history's commits alone",
        ]

    def test_given_a_url_and_no_such_ref_when_fetched_then_it_is_refused(
        self, repo: Path, steps: Recorded, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        argv = ["target", "fetch", "hermes", "--ref", "no-such-ref", "--from", repo.as_uri()]
        assert main([*argv, "--cache-dir", str(tmp_path / "c")]) == 2
        assert "auto-hillclimb: ClimbRefused: git -C " in capsys.readouterr().err
        assert steps == []

    def test_given_hermes_with_container_when_fetched_then_the_volume_build_is_planned(
        self, repo: Path, steps: Recorded, tmp_path: Path
    ) -> None:
        cache = tmp_path / "cache"
        argv = ["target", "fetch", "hermes", "--ref", "v1", "--from", str(repo), "--container"]
        assert main([*argv, "--cache-dir", str(cache)]) == 0
        lock = (repo / "uv.lock").read_bytes()
        volume = f"ahc-hermes-runtime-{hashlib.sha256(lock).hexdigest()[:12]}"
        docker = [s[0] for s in steps if s[0][0] == "docker"]
        assert [d[:3] for d in docker] == [
            ("docker", "volume", "create"),
            ("docker", "run", "--rm"),
        ]
        assert docker[0][-1] == volume
        assert docker[1][-3:] == (target.RUNTIME_IMAGE, "sh", "/build.sh")

    def test_given_a_real_folder_at_the_default_path_when_fetched_then_it_is_kept(
        self, repo: Path, steps: Recorded, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cache = tmp_path / "cache"
        (cache / "hermes-src").mkdir(parents=True)
        argv = ["target", "fetch", "hermes", "--ref", "v1", "--from", str(repo)]
        main([*argv, "--cache-dir", str(cache)])
        assert not (cache / "hermes-src").is_symlink()
        assert (
            f"kept {cache / 'hermes-src'}: a real folder is there; set the variables below"
        ) in capsys.readouterr().out

    def test_given_openclaw_from_a_package_folder_when_fetched_then_npm_installs_it_there(
        self, steps: Recorded, tmp_path: Path
    ) -> None:
        cache = tmp_path / "cache"
        package = tmp_path / "openclaw-package"
        package.mkdir()
        argv = ["target", "fetch", "openclaw", "--from", str(package), "--cache-dir", str(cache)]
        assert main(argv) == 0
        folder = cache / "targets" / "openclaw" / "2026.12.1" / "openclaw"
        assert steps == [
            (
                (
                    "npm", "install", "--prefix", str(folder), "--ignore-scripts", "--no-audit",
                    "--no-fund", str(package),
                ),
                None,
                {},
            )
        ]  # fmt: skip

    @pytest.mark.parametrize("named", [False, True])
    def test_given_openclaws_node_when_fetched_then_npm_runs_under_that_node(
        self,
        steps: Recorded,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        named: bool,
    ) -> None:
        # npm is a script that runs under the first ``node`` on PATH: the target's Node leads
        # it, so a machine's own Node of another version never runs the install.
        cache = tmp_path / "cache"
        bin_ = (tmp_path / "elsewhere" if named else cache / "openclaw-node") / "bin"
        bin_.mkdir(parents=True)
        (bin_ / "node").write_text("", "utf-8")
        (bin_ / "npm").write_text("", "utf-8")
        monkeypatch.setenv("PATH", "/usr/bin:/bin")
        if named:
            monkeypatch.setenv("AUTO_HILLCLIMB_OPENCLAW_NODE", str(bin_ / "node"))
        else:
            monkeypatch.delenv("AUTO_HILLCLIMB_OPENCLAW_NODE", raising=False)
        package = tmp_path / "openclaw-package"
        package.mkdir()
        argv = ["target", "fetch", "openclaw", "--from", str(package), "--cache-dir", str(cache)]
        assert main(argv) == 0
        folder = cache / "targets" / "openclaw" / "2026.12.1" / "openclaw"
        assert steps == [
            (
                (
                    str(bin_ / "npm"), "install", "--prefix", str(folder), "--ignore-scripts",
                    "--no-audit", "--no-fund", str(package),
                ),
                None,
                {"PATH": f"{bin_}:/usr/bin:/bin"},
            )
        ]  # fmt: skip

    @pytest.mark.parametrize(
        ("argv", "error"),
        [
            (
                ["hermes"],
                "the hermes version its adapter was proved on was not written down: give --ref",
            ),
            (["pi", "--container"], "pi has no container runtime yet; --container is for hermes"),
            (["hermes", "--ref", "no-such-ref", "--from", "{repo}"], "git -C {repo} rev-parse"),
        ],
    )
    def test_given_a_fetch_that_cannot_be_made_when_run_then_it_is_refused(
        self,
        repo: Path,
        steps: Recorded,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        argv: list[str],
        error: str,
    ) -> None:
        given = [a.format(repo=repo) for a in argv]
        assert main(["target", "fetch", *given, "--cache-dir", str(tmp_path / "c")]) == 2
        # A phase said as it starts (stderr) may come before the refusal.
        assert f"auto-hillclimb: ClimbRefused: {error.format(repo=repo)}" in (
            capsys.readouterr().err
        )
        assert steps == []


class TestTargetFetchHelp:
    def test_given_a_target_with_no_proved_version_when_help_is_read_then_ref_is_required(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from auto_hillclimb.api.cli import main
        from auto_hillclimb.api.targets import PROCESS_TARGETS

        with pytest.raises(SystemExit):
            main(["target", "fetch", "--help"])
        text = " ".join(capsys.readouterr().out.split())
        unpinned = [n for n, needs in PROCESS_TARGETS.items() if needs.proved_ref is None]
        assert unpinned == ["hermes"]
        assert "required for hermes (no version was written down)" in text
