"""A made-up Terminal-Bench checkout and a stand-in for the Docker command line."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from auto_hillclimb.adapters.benchmarks.terminal_bench.fetch import FETCH_RECORD, REPO_URL
from auto_hillclimb.adapters.common.docker import Docker, Done

COMMIT = "0123456789abcdef0123456789abcdef01234567"

TASK_TOML = """\
schema_version = "1.1"

[task]
name = "terminal-bench/{name}"

[metadata]
difficulty = "{difficulty}"
category = "software-engineering"

[verifier]
timeout_sec = 120.0

[agent]
timeout_sec = 900.0

[environment]
build_timeout_sec = 600.0
docker_image = "someone/{name}:20251031"
cpus = 1
memory_mb = {memory_mb}
storage_mb = 10240
gpus = 0
allow_internet = true
mcp_servers = []

[verifier.env]

[solution.env]
"""

#: Marks a container by whether ``/app/done.txt`` is there: no network and no test runner.
TEST_SH = """\
#!/bin/bash
if [ -f /app/done.txt ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
"""

DOCKERFILE = "FROM debian:bookworm-slim\nWORKDIR /app\n"


def make_task(
    root: Path, name: str, *, difficulty: str = "easy", memory_mb: int = 512, more: str = ""
) -> Path:
    task = root / name
    (task / "environment").mkdir(parents=True)
    (task / "tests").mkdir()
    (task / "solution").mkdir()
    (task / "task.toml").write_text(
        TASK_TOML.format(name=name, difficulty=difficulty, memory_mb=memory_mb) + more, "utf-8"
    )
    (task / "instruction.md").write_text(f"Make the file /app/done.txt for {name}.\n", "utf-8")
    (task / "environment" / "Dockerfile").write_text(DOCKERFILE, "utf-8")
    (task / "tests" / "test.sh").write_text(TEST_SH, "utf-8")
    (task / "tests" / "test_outputs.py").write_text("def test_done():\n    assert True\n", "utf-8")
    (task / "solution" / "solve.sh").write_text("#!/bin/bash\ntouch /app/done.txt\n", "utf-8")
    return task


def make_checkout(root: Path, *names: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        make_task(root, name)
    (root / FETCH_RECORD).write_text(json.dumps({"url": REPO_URL, "commit": COMMIT}), "utf-8")
    return root


@dataclass
class FakeDocker(Docker):
    """Answers the commands the adapter sends, and keeps them.

    reward        what the task's tests "write" when the verifier's folder is copied out;
                  None writes nothing
    image         whether the task's image is already there
    fail          a word of a command (``build``, ``pwd``, ``true`` ...) that fails
    hang          a word of a command that times out
    """

    reward: str | None = "1"
    tests: Sequence[tuple[str, str]] = (("test_outputs.py::test_done", "passed"),)
    image: bool = False
    fail: str = ""
    hang: str = ""
    stdout_text: str = "collected 1 item\n"
    calls: list[list[str]] = field(default_factory=list)
    inputs: list[bytes] = field(default_factory=list)
    timeouts: list[float] = field(default_factory=list)
    swept: int = 0

    def __post_init__(self) -> None:
        super().__init__({})

    def run(self, argv: Sequence[str], *, timeout_s: float, stdin: bytes | None = None) -> Done:
        command = list(argv)
        self.calls.append(command)
        self.timeouts.append(timeout_s)
        if stdin is not None:
            self.inputs.append(stdin)
        words = " ".join(command)
        if self.hang and self.hang in words:
            return Done(None, "", "", timed_out=True)
        if self.fail and self.fail in command:
            return Done(1, "", f"{self.fail} went wrong")
        if command[1:3] == ["image", "inspect"]:
            return Done(0 if self.image else 1, "sha256:abc\n", "")
        if command[1] == "cp":
            dest = Path(command[-1])
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "test-stdout.txt").write_text(self.stdout_text, "utf-8")
            if self.reward is not None:
                (dest / "reward.txt").write_text(self.reward, "utf-8")
            report = {"results": {"tests": [{"name": n, "status": s} for n, s in self.tests]}}
            (dest / "ctrf.json").write_text(json.dumps(report), "utf-8")
            return Done(0, "", "")
        if command[-1] == "pwd":
            return Done(0, "/app\n", "")
        return Done(0, "", "")

    def sweep(self) -> list[str]:
        self.swept += 1
        return []

    def kinds(self) -> list[str]:
        """One word per command, in order: what was asked of Docker."""
        kinds: list[str] = []
        for command in self.calls:
            words = " ".join(command)
            if command[1:3] == ["image", "inspect"]:
                kinds.append("inspect")
            elif command[1] in ("build", "run", "cp", "rm"):
                kinds.append(command[1])
            elif "/tests/test.sh" in words and "bash" in command:
                kinds.append("verify")
            elif "/solution/solve.sh" in words and "bash" in command:
                kinds.append("solve")
            elif "tar -xf" in words:
                kinds.append("unpack:" + ("tests" if "/tests" in words else "solution"))
            elif command[-1] in ("true", "pwd"):
                kinds.append(command[-1])
            elif "mkdir" in command:
                kinds.append("logs")
            elif "rm" in command:
                kinds.append("clear")
            else:
                kinds.append("other")
        return kinds
