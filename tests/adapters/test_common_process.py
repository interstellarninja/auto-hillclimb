from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.process import (
    GUARD_LOG,
    GUARDED,
    SANDBOX_EXEC,
    ChildExit,
    kill_tree,
    run_child,
    seatbelt_available,
    seatbelt_profile,
    stragglers,
    write_guard,
)
from auto_hillclimb.adapters.common.trace import trace_file

#: This project's own folder: the sandbox's read rule covers ``/Users``, and a pytest folder
#: is usually elsewhere, so a test of that rule works under here.
_PROJECT = Path(__file__).resolve().parents[2]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pids: list[int], within_s: float = 5.0) -> bool:
    deadline = time.monotonic() + within_s
    while time.monotonic() < deadline:
        if not any(alive(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return False


def script(tmp: Path, body: str) -> list[str]:
    path = tmp / "child.py"
    path.write_text("import os, sys, time, subprocess\n" + body, "utf-8")
    return [sys.executable, str(path)]


class TestRunChild:
    async def test_given_a_child_that_prints_when_run_then_each_line_and_the_stderr_tail_come_back(
        self, tmp_path: Path
    ) -> None:
        lines: list[str] = []
        exit_ = await run_child(
            script(tmp_path, "print('one'); print('two'); print('oops', file=sys.stderr)\n"),
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin"},
            timeout_s=30,
            on_line=lines.append,
        )
        assert lines == ["one", "two"]
        assert exit_ == ChildExit(returncode=0, timed_out=False, stopped="", stderr_tail=("oops",))

    async def test_given_an_answer_when_the_child_asks_then_the_reply_reaches_its_stdin(
        self, tmp_path: Path
    ) -> None:
        lines: list[str] = []

        async def answer(line: str) -> str | None:
            return f"reply to {line}" if line.startswith("ask") else None

        await run_child(
            script(
                tmp_path,
                "print('hello', flush=True)\n"
                "print('ask 1', flush=True)\n"
                "print('got ' + sys.stdin.readline().strip(), flush=True)\n",
            ),
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin"},
            timeout_s=30,
            on_line=lines.append,
            answer=answer,
        )
        assert lines == ["hello", "ask 1", "got reply to ask 1"]

    async def test_given_no_answer_when_the_child_reads_its_stdin_then_it_is_empty(
        self, tmp_path: Path
    ) -> None:
        lines: list[str] = []
        await run_child(
            script(tmp_path, "print(repr(sys.stdin.read()), flush=True)\n"),
            cwd=tmp_path,
            env={"PATH": "/usr/bin:/bin"},
            timeout_s=30,
            on_line=lines.append,
        )
        assert lines == ["''"]

    async def test_given_a_child_that_fails_when_run_then_its_status_is_kept(
        self, tmp_path: Path
    ) -> None:
        exit_ = await run_child(
            script(tmp_path, "sys.exit(3)\n"),
            cwd=tmp_path,
            env={},
            timeout_s=30,
            on_line=lambda _: None,
        )
        assert exit_ == ChildExit(returncode=3, timed_out=False, stopped="", stderr_tail=())

    async def test_given_an_environment_when_run_then_the_child_sees_only_that(
        self, tmp_path: Path
    ) -> None:
        lines: list[str] = []
        await run_child(
            script(tmp_path, "print(os.environ.get('ONLY'), os.environ.get('HOME'))\n"),
            cwd=tmp_path,
            env={"ONLY": "1"},
            timeout_s=30,
            on_line=lines.append,
        )
        assert lines == ["1 None"]

    async def test_given_a_hung_child_with_a_grandchild_when_the_deadline_passes_then_both_die(
        self, tmp_path: Path
    ) -> None:
        pids = tmp_path / "pids.txt"
        body = (
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
            f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{child.pid}}')\n"
            "time.sleep(600)\n"
        )
        exit_ = await run_child(
            script(tmp_path, body), cwd=tmp_path, env={}, timeout_s=1.5, on_line=lambda _: None
        )
        assert exit_.timed_out is True
        assert exit_.stopped == ""
        assert gone([int(pid) for pid in pids.read_text().split()])

    async def test_given_a_watch_that_answers_when_asked_then_the_child_is_stopped_with_it(
        self, tmp_path: Path
    ) -> None:
        asked: list[int] = []

        def watch() -> str:
            asked.append(1)
            return "enough" if len(asked) >= 2 else ""

        exit_ = await run_child(
            script(tmp_path, "time.sleep(600)\n"),
            cwd=tmp_path,
            env={},
            timeout_s=30,
            on_line=lambda _: None,
            watch=watch,
            watch_every_s=0.1,
        )
        assert exit_.stopped == "enough"
        assert exit_.timed_out is False
        assert len(asked) == 2

    async def test_given_a_running_child_when_the_caller_is_cancelled_then_nothing_survives(
        self, tmp_path: Path
    ) -> None:
        pids = tmp_path / "pids.txt"
        body = f"open({str(pids)!r}, 'w').write(str(os.getpid()))\ntime.sleep(600)\n"
        task = asyncio.ensure_future(
            run_child(
                script(tmp_path, body), cwd=tmp_path, env={}, timeout_s=60, on_line=lambda _: None
            )
        )
        deadline = time.monotonic() + 10
        while not pids.is_file() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert gone([int(pids.read_text())])


class TestKillTree:
    async def test_given_a_process_that_left_the_session_when_killed_by_marker_then_it_dies(
        self, tmp_path: Path
    ) -> None:
        marker = str(tmp_path / "marker-folder")
        escaped = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import time; time.sleep(600)", marker, start_new_session=True
        )
        assert stragglers(marker) == [escaped.pid]
        killed = kill_tree(escaped.pid + 10_000_000, marker)
        assert killed == [escaped.pid]
        await escaped.wait()
        assert stragglers(marker) == []


class TestGuard:
    def test_given_a_folder_when_guarded_then_every_program_fails_and_is_logged(
        self, tmp_path: Path
    ) -> None:
        log = write_guard(tmp_path / "guard")
        assert log == tmp_path / "guard" / GUARD_LOG
        assert sorted(p.name for p in (tmp_path / "guard").iterdir()) == sorted(GUARDED)
        done = os.system(f"{tmp_path / 'guard' / 'launchctl'} list 2>/dev/null")
        assert os.waitstatus_to_exitcode(done) == 126
        assert log.read_text("utf-8") == "launchctl list\n"


class TestSeatbeltProfile:
    def test_given_paths_when_profiled_then_writes_reads_and_programs_are_named(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "root"
        root.mkdir()
        readable = tmp_path / "code.py"
        readable.write_text("", "utf-8")
        profile = seatbelt_profile(writable=[root], readable=[readable])
        lines = profile.splitlines()
        assert lines[:3] == ["(version 1)", "(allow default)", '(deny file-write* (subpath "/"))']
        assert f'(allow file-write* (subpath "{root}")' in profile
        assert f'(allow file-read* (subpath "{root}") (literal "{readable}"))' in profile
        assert '(literal "/bin/launchctl")' in profile
        assert '(allow network-outbound (remote tcp "*:443")' in profile
        assert profile.endswith("(allow system-socket)\n")

    def test_given_loopback_and_read_only_when_profiled_then_both_are_said(
        self, tmp_path: Path
    ) -> None:
        profile = seatbelt_profile(
            writable=[tmp_path], readable=[], read_only=[tmp_path / "frozen"], network="loopback"
        )
        assert f'(deny file-write* (subpath "{tmp_path / "frozen"}"))' in profile
        assert '(allow network* (local ip "localhost:*") (remote ip "localhost:*"))' in profile
        assert "*:443" not in profile

    @pytest.mark.skipif(
        not seatbelt_available() or not _PROJECT.is_relative_to("/Users"),
        reason="needs the macOS sandbox and a project folder under /Users",
    )
    def test_given_a_case_folder_when_confined_then_its_trace_beside_it_is_out_of_reach(
        self, tmp_path: Path
    ) -> None:
        with tempfile.TemporaryDirectory(dir=_PROJECT, prefix=".pytest-trace-") as folder:
            workdir = Path(folder).resolve() / "t0"
            (workdir / "documents").mkdir(parents=True)
            (workdir / "documents" / "a.txt").write_text("task\n", "utf-8")
            trace = trace_file(workdir)
            trace.write_text('{"kind": "run"}\n', "utf-8")
            profile = tmp_path / "profile.sb"
            profile.write_text(seatbelt_profile(writable=[tmp_path], readable=[workdir]))
            # The task's file is read; the trace beside the folder, and the folder around it,
            # are not.
            shell = (
                'cat documents/a.txt; cat "$1" 2>/dev/null || echo refused; '
                'ls "$2" 2>/dev/null || echo refused'
            )
            done = subprocess.run(
                [
                    SANDBOX_EXEC,
                    "-f",
                    str(profile),
                    "/bin/sh",
                    "-c",
                    shell,
                    "sh",
                    str(trace),
                    str(workdir.parent),
                ],
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert done.stdout.split() == ["task", "refused", "refused"]

    @pytest.mark.skipif(
        not seatbelt_available() or not _PROJECT.is_relative_to("/Users"),
        reason="needs the macOS sandbox and a project folder under /Users",
    )
    def test_given_a_case_folder_when_confined_then_find_walks_it_and_is_refused_its_parent(
        self, tmp_path: Path
    ) -> None:
        with tempfile.TemporaryDirectory(dir=_PROJECT, prefix=".pytest-find-") as folder:
            workdir = Path(folder).resolve() / "t0"
            (workdir / "output").mkdir(parents=True)
            (workdir / "a.csv").write_text("task\n", "utf-8")
            trace_file(workdir).write_text('{"kind": "run"}\n', "utf-8")
            (workdir.parent / "t1").mkdir()
            (workdir.parent / "t1" / "b.csv").write_text("other trial\n", "utf-8")
            profile = tmp_path / "profile.sb"
            profile.write_text(seatbelt_profile(writable=[tmp_path], readable=[workdir]))

            def find(root: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [
                        SANDBOX_EXEC,
                        "-f",
                        str(profile),
                        "/usr/bin/find",
                        "-H",
                        root,
                        "-name",
                        "*.csv",
                    ],
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

            # The case folder is searched by its relative and its absolute path.
            relative, absolute = find("."), find(str(workdir))
            assert (relative.returncode, relative.stdout, relative.stderr) == (0, "./a.csv\n", "")
            assert (absolute.returncode, absolute.stdout, absolute.stderr) == (
                0,
                f"{workdir / 'a.csv'}\n",
                "",
            )
            # The folder around it is refused the way an unreadable folder is refused to a
            # person (EACCES), so a harness reads it as a skipped path, not a broken tool.
            for parent in ("..", str(workdir.parent)):
                refused = find(parent)
                assert (refused.returncode, refused.stdout, refused.stderr) == (
                    1,
                    "",
                    f"find: {parent}: Permission denied\n",
                )

    def test_given_a_path_with_a_quote_when_profiled_then_it_is_escaped(
        self, tmp_path: Path
    ) -> None:
        odd = tmp_path / 'a"b'
        profile = seatbelt_profile(writable=[odd], readable=[])
        assert f'(subpath "{tmp_path}/a\\"b")' in profile
