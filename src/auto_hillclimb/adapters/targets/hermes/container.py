"""One hermes turn inside a container a benchmark has started (`CaseInput.container`).

Nothing of hermes is in the task's image and nothing of this machine is mounted read-write:

    runtime   a relocatable Python and hermes's locked dependencies, built once for Linux
              (`runtime/build_runtime.sh`) into a named volume that the benchmark mounts
              read-only at `RUNTIME_DIR`
    source    the variant's own hermes source (the pristine export, or a source arm's clone)
              streamed into the container as a tar archive: what runs is what the arm is
    run       the home (``SOUL.md``, ``config.yaml``), the task, the variant's tool text
              (when it has one) and the driver, streamed in beside it. All of it is under
              `RUN_DIR`, outside the task's working directory
    driver    the same `driver.py` as on this machine, run by ``docker exec`` with the task's
              working directory as its own; hermes's terminal and file tools act there
    key       named on the command line, never written on it: Docker reads its value from
              the environment of that one command and sets it for the driver's process
              only. hermes keeps it out of the commands its terminal tool runs

The driver puts the source on its own import path; nothing is set in the environment that a
task's own programs would inherit and behave differently for.
"""

from __future__ import annotations

import io
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from auto_hillclimb.adapters.common.docker import clean_environment, exec_command

__all__ = [
    "DRIVER_IN",
    "HOME_IN",
    "PID_IN",
    "RUNTIME_DIR",
    "RUNTIME_PYTHON",
    "RUN_DIR",
    "SOURCE_EXCLUDE",
    "SOURCE_IN",
    "TASK_IN",
    "TOOL_TEXT_IN",
    "docker_environment",
    "driver_command",
    "kill_command",
    "run_files",
    "runtime_check_command",
    "unpack_command",
]

RUNTIME_DIR: Final = "/opt/auto-hillclimb/runtime"
RUNTIME_PYTHON: Final = f"{RUNTIME_DIR}/venv/bin/python"
RUN_DIR: Final = "/opt/auto-hillclimb/run"
SOURCE_IN: Final = f"{RUN_DIR}/src"
HOME_IN: Final = f"{RUN_DIR}/home/.hermes"
DRIVER_IN: Final = f"{RUN_DIR}/driver.py"
TASK_IN: Final = f"{RUN_DIR}/task.txt"
PID_IN: Final = f"{RUN_DIR}/driver.pid"
TOOL_TEXT_IN: Final = f"{RUN_DIR}/tool_text.json"
#: Folders of a hermes checkout that a turn never imports from: its own tests, its web site
#: and desktop applications, and anything a build left behind.
SOURCE_EXCLUDE: Final = (
    "tests",
    "website",
    "apps",
    "contributors",
    "node_modules",
    ".git",
    "__pycache__",
)

_KILL: Final = (
    "import os, signal, sys\n"
    "try:\n"
    "    pid = int(open(sys.argv[1]).read())\n"
    "except (OSError, ValueError):\n"
    "    raise SystemExit(0)\n"
    "for kill in (os.killpg, os.kill):\n"
    "    try:\n"
    "        kill(pid, signal.SIGKILL)\n"
    "    except OSError:\n"
    "        pass\n"
)


def runtime_check_command(container: str) -> list[str]:
    return exec_command(container, [RUNTIME_PYTHON, "-V"])


def unpack_command(container: str, target: str) -> list[str]:
    """Unpack a tar stream on standard input into ``target``, readable by any user."""
    script = f"mkdir -p {target} && tar -xf - -C {target} && chmod -R a+rwX {RUN_DIR}"
    return exec_command(container, ["sh", "-c", script], user="root", stdin=True)


def run_files(soul: str, config: str, task: str, driver: Path, tool_text: str = "") -> bytes:
    """The run's own files as one tar archive to unpack at `RUN_DIR`. ``tool_text``: the
    variant's tool text as the driver reads it ("" for none: no file)."""
    buffer = io.BytesIO()
    files = [
        ("home/.hermes/SOUL.md", soul.encode("utf-8")),
        ("home/.hermes/config.yaml", config.encode("utf-8")),
        ("task.txt", task.encode("utf-8")),
        ("driver.py", driver.read_bytes()),
    ]
    if tool_text:
        files.append(("tool_text.json", tool_text.encode("utf-8")))
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, body in files:
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(body))
    return buffer.getvalue()


def driver_command(
    container: str, workdir: str, budget_s: float, key_env: str, tool_text: bool = False
) -> list[str]:
    """The driver, run in the task's working directory by the runtime's interpreter. ``-B``:
    it writes no bytecode. Approval prompts are off: there is nobody to answer one, and the
    container is the boundary. ``tool_text``: the run's files hold the variant's tool text."""
    return exec_command(
        container,
        [
            RUNTIME_PYTHON,
            "-B",
            DRIVER_IN,
            "--task-file",
            TASK_IN,
            "--cwd",
            workdir,
            "--run-budget-s",
            f"{budget_s:.0f}",
            "--source",
            SOURCE_IN,
            "--pid-file",
            PID_IN,
            *(["--tool-text", TOOL_TEXT_IN] if tool_text else []),
        ],
        workdir=workdir,
        env={"HERMES_HOME": HOME_IN, "HERMES_YOLO_MODE": "1"},
        pass_env=(key_env,),
    )


def kill_command(container: str) -> list[str]:
    """End the driver and its process group, if it is still there."""
    return exec_command(container, [RUNTIME_PYTHON, "-c", _KILL, PID_IN])


def docker_environment(environ: Mapping[str, str], key_env: str, key: str) -> dict[str, str]:
    """What the one Docker command that starts the driver is run with: this process's
    environment with every credential taken out, and the provider key put back."""
    return {**clean_environment(environ), key_env: key}
