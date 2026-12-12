"""The REPL an RLM's code runs in: a child process, never imported by the package.

    python -I -S repl_child.py <case folder>

It speaks one JSON object per line: it reads requests on stdin and writes answers on the
stdout it was started with. Model code never sees that stream: its ``print`` goes to a buffer.

    {"op": "init", "context": <text>}     ``context`` becomes a variable of the namespace
    {"op": "exec", "code": <text>}        run the code; the answer is
                                          {"op": "result", "stdout": .., "error": ..}
    {"op": "get", "name": <variable>}     {"op": "value", "text": ..}, or with "error"

While code runs, ``llm_query(prompt)`` writes {"op": "llm_query", "prompt": ..} and waits for
{"op": "reply", "text": ..} or {"op": "reply", "error": ..} (a stopped loop, a failed call),
which it raises as ``RuntimeError``.

Before any request is read, an audit hook (PEP 578) is installed that the code cannot take
off: it refuses every socket, every new process, ``ctypes``, and any file opened, listed,
written, moved or removed outside the case folder, except reading the interpreter's own
standard library. It is the inner wall; the target puts the process under the macOS sandbox
as the outer one where it exists.
"""

from __future__ import annotations

import ast
import bisect
import collections
import datetime
import functools
import hashlib
import heapq
import io
import itertools
import json
import math
import os
import random
import re
import statistics
import string
import sys
import sysconfig
import textwrap
import traceback
from collections.abc import Callable
from typing import Any

#: Kept loaded for the model's code; imported before the hook, so importing them reads nothing.
PRELOADED = (
    bisect,
    collections,
    datetime,
    functools,
    hashlib,
    heapq,
    itertools,
    math,
    random,
    re,
    statistics,
    string,
    textwrap,
)

#: Audit events refused outright (by prefix).
REFUSED = (
    "socket.",
    "subprocess.",
    "_posixsubprocess.",
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.fork",
    "os.forkpty",
    "os.kill",
    "os.killpg",
    "os.putenv",
    "os.unsetenv",
    "os.chroot",
    "os.add_dll_directory",
    "ctypes.",
    "pty.",
    "fcntl.",
    "resource.",
    "webbrowser.",
    "urllib.Request",
    "http.client.",
    "ftplib.",
    "smtplib.",
    "imaplib.",
    "poplib.",
    "nntplib.",
    "telnetlib.",
    "sys.remote_exec",
    "sys.addaudithook",
    "sys.unraisablehook",
    "cpython.remove_remote_debugger",
)
#: Modules the code may not load: the network, processes, foreign calls.
REFUSED_MODULES = frozenset(
    {
        "socket",
        "_socket",
        "ssl",
        "_ssl",
        "select",
        "selectors",
        "asyncio",
        "subprocess",
        "_posixsubprocess",
        "multiprocessing",
        "_multiprocessing",
        "concurrent",
        "ctypes",
        "_ctypes",
        "pty",
        "fcntl",
        "resource",
        "urllib",
        "http",
        "ftplib",
        "smtplib",
        "webbrowser",
        "_posixshmem",
    }
)
#: Audit events whose path arguments must lie in the case folder (listing the standard
#: library is also allowed, for imports).
PATH_EVENTS = frozenset(
    {
        "os.listdir",
        "os.scandir",
        "os.chdir",
        "os.mkdir",
        "os.rmdir",
        "os.remove",
        "os.rename",
        "os.link",
        "os.symlink",
        "os.truncate",
        "os.chmod",
        "os.chown",
        "os.chflags",
        "os.lchflags",
        "os.lchmod",
        "os.utime",
        "os.getxattr",
        "os.listxattr",
        "os.setxattr",
        "os.removexattr",
        "shutil.copyfile",
        "shutil.copymode",
        "shutil.copystat",
        "shutil.copytree",
        "shutil.rmtree",
        "shutil.move",
        "shutil.chown",
        "shutil.make_archive",
        "shutil.unpack_archive",
        "glob.glob",
        "glob.glob/2",
        "pathlib.Path.glob",
        "pathlib.Path.rglob",
        "tempfile.mkstemp",
        "tempfile.mkdtemp",
    }
)
_LISTING = frozenset({"os.listdir", "os.scandir", "glob.glob", "glob.glob/2"})


def _install(case: str, library: tuple[str, ...]) -> None:
    def within(path: str, roots: tuple[str, ...]) -> bool:
        return any(path == root or path.startswith(root + os.sep) for root in roots)

    def real(value: object) -> str | None:
        if isinstance(value, int):
            return None
        if isinstance(value, bytes):
            value = os.fsdecode(value)
        if not isinstance(value, str | os.PathLike):
            return None
        return os.path.realpath(os.path.join(case, os.fspath(value)))

    def refuse(event: str, detail: str = "") -> None:
        raise PermissionError(f"refused in the REPL: {event}{': ' + detail if detail else ''}")

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if event.startswith(REFUSED):
            refuse(event)
        if event == "import":
            if str(args[0]).split(".")[0] in REFUSED_MODULES:
                refuse(event, str(args[0]))
            return
        if event == "open":
            path = real(args[0])
            if path is None or within(path, (case,)):
                return
            mode = args[1]
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            reading = (
                isinstance(mode, str) and not set(mode) & set("wax+")
                if mode is not None
                else flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND) == 0
            )
            if reading and within(path, library):
                return
            refuse(event, path)
        if event in PATH_EVENTS:
            for arg in args:
                path = real(arg)
                if path is None or within(path, (case,)):
                    continue
                if event in _LISTING and within(path, library):
                    continue
                refuse(event, path)

    sys.addaudithook(hook)


def _library() -> tuple[str, ...]:
    paths = sysconfig.get_paths()
    names = ("stdlib", "platstdlib")
    return tuple(sorted({os.path.realpath(paths[name]) for name in names if name in paths}))


def main() -> None:
    case = os.path.realpath(sys.argv[1])
    os.chdir(case)
    wire = sys.stdout
    requests = sys.stdin
    sys.stdout = io.StringIO()
    sys.stderr = io.StringIO()
    # The streams the process started with stay reachable only to this module.
    setattr(sys, "__stdout__", sys.stdout)  # noqa: B010
    setattr(sys, "__stderr__", sys.stderr)  # noqa: B010
    _install(case, _library())

    def send(message: dict[str, object]) -> None:
        wire.write(json.dumps(message) + "\n")
        wire.flush()

    def receive() -> dict[str, Any]:
        line = requests.readline()
        if not line:
            raise SystemExit(0)
        loaded = json.loads(line)
        return loaded if isinstance(loaded, dict) else {}

    def llm_query(prompt: object) -> str:
        send({"op": "llm_query", "prompt": str(prompt)})
        reply = receive()
        if reply.get("error"):
            raise RuntimeError(str(reply["error"]))
        return str(reply.get("text", ""))

    namespace: dict[str, Any] = {"__name__": "__repl__", "llm_query": llm_query}
    run: Callable[[str], None] = _runner(namespace)
    while True:
        request = receive()
        op = request.get("op")
        if op == "init":
            namespace["context"] = request.get("context", "")
            send({"op": "ready"})
        elif op == "exec":
            buffer = io.StringIO()
            sys.stdout = buffer
            error: str | None = None
            try:
                run(str(request.get("code", "")))
            except BaseException as exc:
                if isinstance(exc, SystemExit | KeyboardInterrupt):
                    error = f"{type(exc).__name__}: refused in the REPL"
                else:
                    error = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            finally:
                sys.stdout = io.StringIO()
            send({"op": "result", "stdout": buffer.getvalue(), "error": error})
        elif op == "get":
            name = str(request.get("name", ""))
            if name in namespace:
                send({"op": "value", "text": str(namespace[name])})
            else:
                send({"op": "value", "error": f"no variable named {name!r} in the REPL"})
        else:
            send({"op": "error", "error": f"unknown request {op!r}"})


def _runner(namespace: dict[str, Any]) -> Callable[[str], None]:
    def run(code: str) -> None:
        tree = ast.parse(code, "<repl>", "exec")
        last = tree.body[-1] if tree.body else None
        if isinstance(last, ast.Expr):
            body = ast.Module(body=tree.body[:-1], type_ignores=[])
            exec(compile(body, "<repl>", "exec"), namespace)
            value = eval(compile(ast.Expression(last.value), "<repl>", "eval"), namespace)
            if value is not None:
                print(repr(value))
        else:
            exec(compile(tree, "<repl>", "exec"), namespace)

    return run


if __name__ == "__main__":
    main()
