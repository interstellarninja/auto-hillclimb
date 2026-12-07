"""The Docker command builders: what is asked of Docker, read without Docker."""

from __future__ import annotations

import io
import os
import sys
import tarfile
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.docker import (
    Docker,
    Volume,
    clean_environment,
    exec_command,
    list_command,
    remove_command,
    run_command,
    stale_containers,
    tar_bytes,
)

KEY = "sk-test-0123456789abcdef-never-a-real-key"


def start(**more: object) -> list[str]:
    options: dict[str, object] = {
        "memory_mb": 2048,
        "cpus": 1.0,
        "lifetime_s": 2400.0,
        "owner": 4242,
        **more,
    }
    return run_command("auto-hillclimb/tb2-t1:abc", "ahc-tb2-4242-t1-ff", **options)  # type: ignore[arg-type]


class TestRunCommand:
    def test_given_limits_when_built_then_the_container_is_limited_labelled_and_self_removing(
        self,
    ) -> None:
        assert start() == [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--name",
            "ahc-tb2-4242-t1-ff",
            "--label",
            "auto-hillclimb=1",
            "--label",
            "auto-hillclimb.owner=4242",
            "--memory",
            "2048m",
            "--memory-swap",
            "2048m",
            "--cpus",
            "1",
            "auto-hillclimb/tb2-t1:abc",
            "sh",
            "-c",
            "sleep 2400",
        ]

    def test_given_a_volume_when_built_then_it_is_mounted_read_only_and_nothing_else_is(
        self,
    ) -> None:
        command = start(volumes=(Volume("ahc-runtime", "/opt/auto-hillclimb/runtime"),))
        mount = "type=volume,source=ahc-runtime,target=/opt/auto-hillclimb/runtime,readonly"
        assert command[command.index("--mount") + 1] == mount
        assert command.count("--mount") == 1

    def test_given_any_container_when_built_then_no_privilege_host_network_or_socket_is_asked(
        self,
    ) -> None:
        command = start(volumes=(Volume("ahc-runtime", "/opt/auto-hillclimb/runtime"),))
        text = " ".join(command)
        assert "--privileged" not in command
        assert "--network" not in command and "--net" not in command
        assert "--volume" not in command and "-v" not in command
        assert "docker.sock" not in text
        assert "type=bind" not in text
        assert "--cap-add" not in command and "--pid" not in command

    @pytest.mark.parametrize("wrong", [{"memory_mb": 0}, {"cpus": 0.0}, {"lifetime_s": 0.0}])
    def test_given_no_limit_or_no_lifetime_when_built_then_it_is_refused(
        self, wrong: dict[str, object]
    ) -> None:
        with pytest.raises(ValueError, match="memory limit, a processor limit and a lifetime"):
            start(**wrong)

    @pytest.mark.parametrize(
        ("name", "target"),
        [("/var/run/docker.sock", "/x"), ("../etc", "/x"), ("ok", "relative"), ("ok", "/a/../b")],
    )
    def test_given_a_path_as_a_volume_when_declared_then_it_is_refused(
        self, name: str, target: str
    ) -> None:
        with pytest.raises(ValueError):
            Volume(name, target)


class TestExecCommand:
    def test_given_a_credential_by_value_when_built_then_it_is_refused(self) -> None:
        with pytest.raises(ValueError, match="pass it by name, never by value"):
            exec_command("c1", ["true"], env={"ANTHROPIC_API_KEY": KEY})

    def test_given_a_credential_by_name_when_built_then_only_its_name_is_on_the_command(
        self,
    ) -> None:
        command = exec_command(
            "c1",
            ["python", "driver.py"],
            workdir="/app",
            env={"HERMES_HOME": "/opt/home"},
            pass_env=("ANTHROPIC_API_KEY",),
        )
        assert command == [
            "docker",
            "exec",
            "--workdir",
            "/app",
            "--env",
            "HERMES_HOME=/opt/home",
            "--env",
            "ANTHROPIC_API_KEY",
            "c1",
            "python",
            "driver.py",
        ]

    def test_given_standard_input_and_a_user_when_built_then_both_are_asked_for(self) -> None:
        command = exec_command("c1", ["tar", "-xf", "-"], user="root", stdin=True)
        assert command == ["docker", "exec", "--interactive", "--user", "root", "c1", *command[6:]]
        assert command[6:] == ["tar", "-xf", "-"]


class TestCleanEnvironment:
    def test_given_credentials_in_the_environment_when_cleaned_then_none_is_left(self) -> None:
        environ = {
            "PATH": "/usr/bin",
            "HOME": "/home/someone",
            "ANTHROPIC_API_KEY": KEY,
            "GITHUB_TOKEN": "ghp_0123456789",
            "db_password": "hunter2hunter2",
            "CLIENT_SECRET": "0123456789",
        }
        assert clean_environment(environ) == {"PATH": "/usr/bin", "HOME": "/home/someone"}


class TestStaleContainers:
    def test_given_a_listing_when_read_then_only_containers_of_dead_owners_are_stale(self) -> None:
        listing = "ahc-a 100\nahc-b 200\nahc-c \nahc-d notapid\n\n"
        assert stale_containers(listing, alive=lambda pid: pid == 100) == ["ahc-b"]

    def test_given_the_listing_and_removal_commands_then_they_go_by_the_label_and_the_name(
        self,
    ) -> None:
        assert list_command()[:5] == ["docker", "ps", "--all", "--filter", "label=auto-hillclimb=1"]
        assert remove_command("ahc-b") == ["docker", "rm", "--force", "--volumes", "ahc-b"]


class TestTar:
    def test_given_a_folder_when_archived_then_excluded_names_and_escaping_links_are_left_out(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "src"
        (folder / "agent").mkdir(parents=True)
        (folder / "tests").mkdir()
        (folder / "agent" / "__pycache__").mkdir()
        (folder / "run_agent.py").write_text("x = 1\n", "utf-8")
        (folder / "agent" / "loop.py").write_text("y = 2\n", "utf-8")
        (folder / "agent" / "__pycache__" / "loop.pyc").write_bytes(b"\0")
        (folder / "tests" / "test_loop.py").write_text("z = 3\n", "utf-8")
        (tmp_path / "outside.txt").write_text("not yours\n", "utf-8")
        (folder / "leak").symlink_to(tmp_path / "outside.txt")
        (folder / "inside").symlink_to("run_agent.py")
        archive = tar_bytes(folder, exclude=("tests", "__pycache__"))
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            members = {member.name: member for member in tar.getmembers()}
        assert sorted(members) == ["agent", "agent/loop.py", "inside", "run_agent.py"]
        assert {member.uid for member in members.values()} == {0}


class TestDockerRun:
    def test_given_a_command_that_outlasts_its_timeout_when_run_then_it_is_ended_and_said(
        self,
    ) -> None:
        done = Docker({}).run([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=0.3)
        assert (done.timed_out, done.ok, done.returncode) == (True, False, None)

    def test_given_a_credential_in_the_environment_when_a_command_runs_then_it_does_not_see_it(
        self,
    ) -> None:
        environ = {**os.environ, "ANTHROPIC_API_KEY": KEY, "PLAIN": "kept"}
        show = "import os; print(os.environ.get('ANTHROPIC_API_KEY'), os.environ.get('PLAIN'))"
        done = Docker(environ).run([sys.executable, "-c", show], timeout_s=20)
        assert done.stdout.split() == ["None", "kept"]

    def test_given_a_program_that_is_not_there_when_run_then_the_failure_is_returned(self) -> None:
        done = Docker({"PATH": "/nonexistent"}).run(["no-such-docker", "ps"], timeout_s=5)
        assert (done.ok, done.returncode) == (False, 127)

    def test_given_a_folder_when_streamed_in_then_the_command_reads_it_as_one_archive(
        self, tmp_path: Path
    ) -> None:
        folder = tmp_path / "src"
        folder.mkdir()
        (folder / "a.py").write_text("a = 1\n", "utf-8")
        out = tmp_path / "names.txt"
        read = (
            "import sys, tarfile\n"
            "names = tarfile.open(fileobj=sys.stdin.buffer, mode='r|').getnames()\n"
            f"open({str(out)!r}, 'w').write(','.join(names))\n"
        )
        done = Docker(dict(os.environ)).stream_in(
            [sys.executable, "-c", read], folder, timeout_s=20
        )
        assert done.ok
        assert out.read_text("utf-8") == "a.py"
