"""One hermes turn, in this process, with no gateway. Run by the hermes environment's own
interpreter, never imported by this package.

    <hermes-env>/bin/python driver.py --task-file F --cwd D [--run-budget-s S]
                                      [--source DIR] [--pid-file F]
    env    HERMES_HOME        the throwaway home (SOUL.md, config.yaml, skills/)
           ANTHROPIC_API_KEY  the provider key; read from the environment, never from a file
    stdout one JSON object per line: hermes's own stream records (``system``, ``text``,
           ``tool_use``, ``tool_result``, ``result``), a ``call`` record as each model
           response comes back (its tokens), then one ``usage`` record, one
           ``budget`` record (what became of the iteration budget, read from the agent and
           its transcript), one ``calls`` record (the tokens of each model call, read from
           each response as it came back) and one ``modules`` record (which files the loop
           was loaded from)

The hermes command line always runs a turn through its gateway owner, which on macOS it
starts as a launchd job. This driver builds the agent the way hermes's batch runner does
(``AIAgent(...).run_conversation``), so no owner is started and nothing outlives the process.
What the home's ``config.yaml`` says is read with hermes's own loader.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any

USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
)


def _emit(record: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    value = config.get(name)
    return value if isinstance(value, dict) else {}


#: The modules a source variant is most likely to change: where each was loaded from.
WATCHED_MODULES = (
    "run_agent",
    "agent.turn_iteration_prep",
    "agent.chat_completion_helpers",
    "agent.context_compressor",
    "agent.conversation_loop",
    "hermes_cli.config_defaults",
)
NOTICE_MARK = "[SYSTEM NOTICE"
TEXT_KEPT = 600


WRITE_TOOLS = ("write_file", "patch")
CALL_SEAMS = ("_interruptible_api_call", "_interruptible_streaming_api_call")


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


class CallRecorder:
    """The usage of every model response, once each, in the order they came back. Some
    models are priced by the length of each request's prompt, which the store's per-model
    totals cannot say."""

    def __init__(self) -> None:
        self.calls: list[dict[str, int]] = []
        self._seen: set[Any] = set()

    def record(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        key = getattr(response, "id", None) or id(response)
        if usage is None or key in self._seen:
            return
        self._seen.add(key)
        call = {
            "input_tokens": _count(getattr(usage, "input_tokens", 0)),
            "output_tokens": _count(getattr(usage, "output_tokens", 0)),
            "cache_read_tokens": _count(getattr(usage, "cache_read_input_tokens", 0)),
            "cache_write_tokens": _count(getattr(usage, "cache_creation_input_tokens", 0)),
        }
        self.calls.append(call)
        # As it happens, so that whoever started this process can count the spend of a
        # run that is still going, or of one that never reaches its end.
        _emit({"type": "call", "n": len(self.calls), **call})

    def attach(self, agent: Any) -> None:
        """Wrap the agent's two model-call methods. One may call the other: a response is
        recorded once, by its id."""
        for name in CALL_SEAMS:
            inner = getattr(agent, name, None)
            if callable(inner):
                setattr(agent, name, self._wrapped(inner))

    def _wrapped(self, inner: Any) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            response = inner(*args, **kwargs)
            self.record(response)
            return response

        return call


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
    return ""


def _tool_names(message: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") if isinstance(call, dict) else None
        if isinstance(function, dict) and function.get("name"):
            names.append(str(function["name"]))
    return names


def budget_record(agent: Any, result: dict[str, Any]) -> dict[str, Any]:
    """What became of the iteration budget, from the agent's counters and the transcript.

    notice_shown     a tool result of this turn carries a system notice about the budget
    budget_reached   the turn ended because the iterations ran out
    after the budget every row that follows the first user row hermes added after the task:
                     the request it made when the budget ran out, the tools the model then
                     called, and whether a last answer followed
    """
    budget = getattr(agent, "iteration_budget", None)
    rows = [m for m in (result.get("messages") or []) if isinstance(m, dict)]
    users = [i for i, m in enumerate(rows) if m.get("role") == "user"]
    task_at = users[0] if users else 0
    after_at = users[1] if len(users) > 1 else None
    notices = [
        _text_of(m.get("content"))
        for m in rows[task_at:]
        if m.get("role") == "tool"
        and NOTICE_MARK in _text_of(m.get("content"))
        and "iteration" in _text_of(m.get("content")).rsplit(NOTICE_MARK, 1)[-1].lower()
    ]
    after = rows[after_at:] if after_at is not None else []
    final_tools = [name for m in after if m.get("role") == "assistant" for name in _tool_names(m)]
    reason = str(result.get("turn_exit_reason") or "")
    # One entry per model call of the turn that the budget counted: the tools it called.
    counted = rows[task_at:after_at] if after_at is not None else rows[task_at:]
    by_call = [_tool_names(m) for m in counted if m.get("role") == "assistant"]
    writes = [i for i, names in enumerate(by_call, 1) if any(n in WRITE_TOOLS for n in names)]
    return {
        "type": "budget",
        "iterations": getattr(budget, "used", None),
        "max_iterations": getattr(budget, "max_total", None),
        "api_calls": result.get("api_calls") or 0,
        "budget_reached": reason.startswith("max_iterations_reached"),
        "notice_shown": bool(notices),
        "notice_text": (NOTICE_MARK + notices[0].rsplit(NOTICE_MARK, 1)[-1])[:TEXT_KEPT]
        if notices
        else "",
        "notice_flag": bool(getattr(agent, "_iteration_budget_warning_injected", False)),
        # hermes's other notice: the one about the wall-clock budget of the turn.
        "time_notice_shown": bool(getattr(agent, "_run_budget_wrapup_injected", False)),
        "budget_request": _text_of(rows[after_at].get("content"))[:TEXT_KEPT]
        if after_at is not None
        else "",
        "final_call": reason.startswith("max_iterations_reached") and bool(final_tools),
        "final_call_tools": final_tools,
        "rows_after_budget": [str(m.get("role")) for m in after],
        "tools_by_call": by_call,
        "first_write_call": writes[0] if writes else None,
        "calls_after_first_write": len(by_call) - writes[0] if writes else None,
    }


def modules_record() -> dict[str, Any]:
    return {
        "type": "modules",
        "files": {
            name: str(getattr(sys.modules[name], "__file__", ""))
            for name in WATCHED_MODULES
            if name in sys.modules
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--run-budget-s", type=float, default=None)
    parser.add_argument("--source", type=Path, default=None)
    parser.add_argument("--pid-file", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.pid_file is not None:
        args.pid_file.write_text(str(os.getpid()), "utf-8")
    if args.source is not None:
        # On this process's import path only: an environment variable would also reach the
        # programs the agent runs.
        sys.path.insert(0, str(args.source.resolve()))
    task = args.task_file.read_text("utf-8")
    cwd = str(args.cwd.resolve())
    os.chdir(cwd)
    os.environ["TERMINAL_CWD"] = cwd

    emitter_type = importlib.import_module("hermes_cli.stream_json").StreamJsonEmitter
    config: dict[str, Any] = importlib.import_module("hermes_cli.config").load_config_readonly()
    model_section = _section(config, "model")
    agent_section = _section(config, "agent")
    model = str(model_section.get("default") or model_section.get("model") or "")
    provider = str(model_section.get("provider") or "")
    toolsets = _section(config, "platform_toolsets").get("cli")
    emitter = emitter_type(model=model)
    if not model or not provider or not isinstance(toolsets, list):
        emitter.emit_result(
            {"failed": True, "error": "config.yaml names no model, provider or toolsets"}
        )
        return 2

    runtime: dict[str, Any] = importlib.import_module(
        "hermes_cli.runtime_provider"
    ).resolve_runtime_provider(requested=provider, target_model=model)
    assembly = importlib.import_module("persistence_assembly")
    store = assembly.open_persistence(assembly.profile_scope(), eager=True)
    agent_type = importlib.import_module("run_agent").AIAgent
    max_turns = agent_section.get("max_turns")
    reasoning = importlib.import_module("hermes_constants").parse_reasoning_effort(
        agent_section.get("reasoning_effort")
    )
    agent = agent_type(
        model=model,
        provider=runtime.get("provider") or provider,
        base_url=runtime.get("base_url"),
        api_key=runtime.get("api_key"),
        api_mode=runtime.get("api_mode"),
        enabled_toolsets=[str(name) for name in toolsets],
        max_iterations=int(max_turns) if isinstance(max_turns, int) and max_turns > 0 else 60,
        reasoning_config=reasoning,
        run_budget_seconds=args.run_budget_s,
        quiet_mode=True,
        platform="batch",
        cwd=cwd,
        persistence=store,
        skip_context_files=True,
        load_soul_identity=True,
        skip_memory=True,
        skip_background_review=True,
    )
    emitter.attach(agent)
    recorder = CallRecorder()
    recorder.attach(agent)
    result: dict[str, Any] = {"failed": True, "error": "the turn did not run"}
    code = 1
    try:
        result = agent.run_conversation(task)
    finally:
        try:
            agent.close()
        finally:
            code = int(
                emitter.emit_result(result, session_id=str(getattr(agent, "session_id", "")))
            )
            _emit(
                {
                    "type": "usage",
                    "model": result.get("model") or model,
                    "provider": result.get("provider") or provider,
                    "api_calls": result.get("api_calls") or 0,
                    "completed": bool(result.get("completed")),
                    "turn_exit_reason": result.get("turn_exit_reason"),
                    "estimated_cost_usd": result.get("estimated_cost_usd"),
                    "cost_status": result.get("cost_status"),
                    **{key: result.get(key) or 0 for key in USAGE_KEYS},
                }
            )
            _emit(budget_record(agent, result))
            _emit({"type": "calls", "calls": recorder.calls})
            _emit(modules_record())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
