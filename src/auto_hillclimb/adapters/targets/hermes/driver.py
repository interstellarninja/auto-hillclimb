"""One hermes turn, in this process, with no gateway. Run by the hermes environment's own
interpreter, never imported by this package.

    <hermes-env>/bin/python driver.py --task-file F --cwd D [--run-budget-s S]
                                      [--source DIR] [--pid-file F] [--interactive]
                                      [--tool-text F]
    <hermes-env>/bin/python driver.py --print-tool-text [--source DIR]
    env    HERMES_HOME        the throwaway home (SOUL.md, config.yaml, skills/)
           ANTHROPIC_API_KEY  the provider key (OPENAI_API_KEY on ``provider: openai``);
                              read from the environment, never from a file
    stdout one JSON object per line: hermes's own stream records (``system``, ``text``,
           ``tool_use``, ``tool_result``, ``result``), a ``call`` record as each model
           response comes back (its tokens: Anthropic's four counts, or on an OpenAI
           provider the response's own ``openai_usage`` as OpenAI named it), then one
           ``usage`` record, one
           ``budget`` record (what became of the iteration budget, read from the agent and
           its transcript), one ``calls`` record (the tokens of each model call, read from
           each response as it came back) and one ``modules`` record (which files the loop
           was loaded from). Before the first model call, one ``request_tools`` record: the
           name, description and argument descriptions of every tool in the first request
           hermes built, read from that request
    --tool-text  a JSON file (the variant's ``tool_text.yaml``, by tool name: ``description``
           and ``parameters``, argument name to text) laid over hermes's tool registry before
           the agent is built: only the description strings change, never a handler, a type
           or a required list. A name that is not a tool hermes has, or an argument it does
           not take, ends the run before any model call, and so does a tool whose text did
           not reach the agent's tool list; a ``tool_text`` record says which tools it was
           laid over and which are not in this run's toolsets
    --print-tool-text  no turn: prints one JSON object, the text of every tool of the
           toolsets the home's ``config.yaml`` turns on, as hermes would send it on that
           model and provider (the shape of ``tool_text.yaml``). No key is read and no model
           is called
    --interactive  a conversation with a simulated user, over this process's stdin and stdout:
           the task file holds the user's opening. Each time the agent asks a question (the
           ``clarify`` tool), needs an approval, or ends a turn, the driver prints one
           ``user_request`` record ({kind: question | approval | end, text, action?}) and
           reads one JSON line from stdin: {text} for a question, {granted} for an approval,
           {text} or {text: null} after a turn. A follow-up is run as the next turn with the
           conversation so far (``run_conversation(..., conversation_history=...)``); null
           ends the conversation, and so does a turn that failed. Only words cross this
           channel, never a key

The hermes command line always runs a turn through its gateway owner, which on macOS it
starts as a launchd job. This driver builds the agent the way hermes's batch runner does
(``AIAgent(...).run_conversation``), so no owner is started and nothing outlives the process.
What the home's ``config.yaml`` says is read with hermes's own loader.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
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


def _plain(value: Any) -> Any:
    """An SDK usage object as a mapping of its counts and nested sections; nothing else."""
    if callable(getattr(value, "model_dump", None)):
        value = value.model_dump()
    elif not isinstance(value, dict) and hasattr(value, "__dict__"):
        value = vars(value)
    if not isinstance(value, dict):
        return value
    kept: dict[str, Any] = {}
    for key, item in value.items():
        item = _plain(item)
        if isinstance(item, dict) or (isinstance(item, int) and not isinstance(item, bool)):
            kept[str(key)] = item
    return kept


class CallRecorder:
    """The usage of every model response, once each, in the order they came back. Some
    models are priced by the length of each request's prompt, which the store's per-model
    totals cannot say. On an OpenAI provider the usage is passed on as OpenAI named it, and
    read by the adapter."""

    def __init__(self, openai: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self._seen: set[Any] = set()
        self._openai = openai
        self._tools_said = False

    def record(self, response: Any) -> None:
        usage = getattr(response, "usage", None)
        key = getattr(response, "id", None) or id(response)
        if usage is None or key in self._seen:
            return
        self._seen.add(key)
        call: dict[str, Any] = (
            {"openai_usage": _plain(usage)}
            if self._openai
            else {
                "input_tokens": _count(getattr(usage, "input_tokens", 0)),
                "output_tokens": _count(getattr(usage, "output_tokens", 0)),
                "cache_read_tokens": _count(getattr(usage, "cache_read_input_tokens", 0)),
                "cache_write_tokens": _count(getattr(usage, "cache_creation_input_tokens", 0)),
            }
        )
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

    def request(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        """The tools of the first request hermes built, as they are about to be sent."""
        if self._tools_said:
            return
        request = args[0] if args and isinstance(args[0], dict) else kwargs.get("api_kwargs")
        if not isinstance(request, dict):
            return
        self._tools_said = True
        _emit({"type": "request_tools", "tools": tools_seen(request.get("tools"))})

    def _wrapped(self, inner: Any) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            self.request(args, kwargs)
            response = inner(*args, **kwargs)
            self.record(response)
            return response

        return call


class ToolTextError(Exception):
    """The variant's tool text names a tool or an argument hermes does not have, or did not
    reach the agent's tool list."""


def read_tool_text(path: Path) -> dict[str, dict[str, Any]]:
    text = json.loads(path.read_text("utf-8"))
    if not isinstance(text, dict):
        raise ToolTextError("the tool text is not a mapping of tool names")
    return text


def _properties(schema: Any) -> dict[str, Any]:
    params = schema.get("parameters") if isinstance(schema, dict) else None
    props = params.get("properties") if isinstance(params, dict) else None
    return props if isinstance(props, dict) else {}


def _with_text(schema: dict[str, Any], text: dict[str, Any]) -> dict[str, Any]:
    """``schema`` with the description and the named arguments' descriptions replaced; a
    copy, every other value as it was."""
    schema = copy.deepcopy(schema)
    if "description" in text:
        schema["description"] = text["description"]
    props = _properties(schema)
    for arg, help_text in (text.get("parameters") or {}).items():
        if isinstance(props.get(arg), dict):
            props[arg]["description"] = help_text
    return schema


def _wrapped_overrides(inner: Any, text: dict[str, Any]) -> Any:
    """A tool's schema overrides (a description or arguments that follow the running
    provider) with the variant's text laid over whatever they give."""

    def overrides() -> Any:
        given = inner()
        if not isinstance(given, dict) or not given:
            return given
        given = copy.deepcopy(given)
        if "description" in given and "description" in text:
            given["description"] = text["description"]
        props = _properties(given)
        for arg, help_text in (text.get("parameters") or {}).items():
            if isinstance(props.get(arg), dict):
                props[arg]["description"] = help_text
        return given

    return overrides


def apply_tool_text(registry: Any, text: dict[str, dict[str, Any]]) -> list[str]:
    """Lay ``text`` over ``registry``'s entries: each named tool's schema is replaced by a
    copy with the new description strings, its schema overrides are wrapped the same way,
    and nothing else of the entry is touched. Every name is checked before any entry is
    changed. Returns the tools changed."""
    entries: list[tuple[Any, dict[str, Any]]] = []
    for name, body in sorted(text.items()):
        entry = registry.get_entry(name)
        if entry is None:
            raise ToolTextError(f"the tool text names a tool hermes does not have: {name}")
        if not isinstance(body, dict) or set(body) - {"description", "parameters"}:
            raise ToolTextError(f"the tool text of {name} holds more than text")
        known = set(_properties(entry.schema))
        dynamic = getattr(entry, "dynamic_schema_overrides", None)
        if callable(dynamic):
            with contextlib.suppress(Exception):
                known |= set(_properties(dynamic()))
        unknown = sorted(set(body.get("parameters") or {}) - known)
        if unknown:
            raise ToolTextError(
                f"the tool text names arguments {name} does not take: {', '.join(unknown)}"
            )
        entries.append((entry, body))
    for entry, body in entries:
        entry.schema = _with_text(entry.schema, body)
        if "description" in body:
            entry.description = body["description"]
        dynamic = getattr(entry, "dynamic_schema_overrides", None)
        if callable(dynamic):
            entry.dynamic_schema_overrides = _wrapped_overrides(dynamic, body)
    return [entry.name for entry, _ in entries]


def tool_definition(tool: Any) -> tuple[str, str, dict[str, str]] | None:
    """A tool of a request as (name, description, argument descriptions), whichever shape
    the provider takes: chat completions (``function``), Anthropic (``input_schema``) or
    OpenAI's Responses API (``parameters`` beside the name)."""
    if not isinstance(tool, dict):
        return None
    function = tool.get("function")
    body: dict[str, Any] = function if isinstance(function, dict) else tool
    name = body.get("name")
    if not isinstance(name, str):
        return None
    schema = body.get("parameters") if "parameters" in body else body.get("input_schema")
    props = _properties({"parameters": schema})
    args = {
        str(arg): str(prop.get("description", ""))
        for arg, prop in props.items()
        if isinstance(prop, dict)
    }
    return name, str(body.get("description", "")), args


def tools_seen(tools: Any) -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for tool in tools if isinstance(tools, list) else []:
        definition = tool_definition(tool)
        if definition is not None:
            name, description, args = definition
            seen[name] = {"description": description, "parameters": args}
    return seen


def check_tool_text(tools: Any, text: dict[str, dict[str, Any]]) -> list[str]:
    """The tools of ``text`` in ``tools`` (the agent's tool list) whose text is not the
    variant's; a tool not in the list is not checked (its toolset is off in this run)."""
    seen = tools_seen(tools)
    wrong: list[str] = []
    for name, body in sorted(text.items()):
        if name not in seen:
            continue
        if "description" in body and seen[name]["description"] != body["description"]:
            wrong.append(f"{name} (description)")
        for arg, help_text in sorted((body.get("parameters") or {}).items()):
            if seen[name]["parameters"].get(arg, help_text) != help_text:
                wrong.append(f"{name}.{arg}")
    return wrong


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


class StdinUser:
    """The simulated user, asked over stdout and answered on stdin by the process that
    started this one."""

    def __init__(self) -> None:
        self.turns = 1

    def _ask(self, kind: str, text: str, **more: Any) -> dict[str, Any]:
        _emit({"type": "user_request", "kind": kind, "text": text, **more})
        line = sys.stdin.readline()
        try:
            reply = json.loads(line) if line.strip() else {}
        except ValueError:
            reply = {}
        return reply if isinstance(reply, dict) else {}

    def clarify(self, questions: Any) -> dict[str, Any]:
        """hermes's ``clarify_callback``: each question put to the user in turn."""
        answers: dict[str, Any] = {}
        for index, question in enumerate(questions if isinstance(questions, list) else []):
            entry = question if isinstance(question, dict) else {"question": str(question)}
            qid = str(entry.get("qid") or f"q{index}")
            choices = entry.get("choices_offered") or entry.get("choices") or []
            text = str(entry.get("question") or "")
            if choices:
                text += "\nChoices: " + "; ".join(str(c) for c in choices)
            answers[qid] = self._ask("question", text).get("text")
        return {"answers": answers, "outcome": "submitted"}

    def approve(self, command: str, description: str, **_: Any) -> str:
        """hermes's approval callback for a dangerous command: ``once`` or ``deny``."""
        said = self._ask("approval", f"{description}: {command}", action="terminal")
        return "once" if said.get("granted") is True else "deny"

    def follow_up(self, reply: str) -> str | None:
        said = self._ask("end", reply).get("text")
        if not isinstance(said, str) or not said:
            return None
        self.turns += 1
        return said

    def install(self) -> None:
        """Make hermes ask this user for approvals: its CLI's callback slot, and the CLI
        presence its gate reads."""
        os.environ["HERMES_INTERACTIVE"] = "1"
        importlib.import_module("tools.terminal_tool").set_approval_callback(self.approve)


def modules_record() -> dict[str, Any]:
    return {
        "type": "modules",
        "files": {
            name: str(getattr(sys.modules[name], "__file__", ""))
            for name in WATCHED_MODULES
            if name in sys.modules
        },
    }


def deliverables_record(cwd: str) -> dict[str, Any]:
    """The files under the working folder's ``output/`` when the turn ends: read here, where
    the agent ran, so a run inside a container reports them too."""
    output = Path(cwd) / "output"
    files = (
        sorted(p.relative_to(cwd).as_posix() for p in output.rglob("*") if p.is_file())
        if output.is_dir()
        else []
    )
    return {"type": "deliverables", "files": files}


def _clear_tool_definitions() -> None:
    """Drop any tool list hermes memoised before the text was laid over the registry."""
    clear = getattr(importlib.import_module("tools.schemas"), "_clear_tool_defs_cache", None)
    if callable(clear):
        clear()


def print_tool_text() -> int:
    """The text of every tool the home's toolsets turn on, as hermes builds its tool list
    for the home's model and provider."""
    config = importlib.import_module("hermes_cli.config").load_config_readonly()
    toolsets = _section(config, "platform_toolsets").get("cli")
    if not isinstance(toolsets, list):
        sys.stderr.write("config.yaml names no toolsets\n")
        return 2
    schemas = importlib.import_module("tools.schemas")
    tools = schemas.get_tool_definitions(
        enabled_toolsets=[str(name) for name in toolsets], quiet_mode=True
    )
    _emit(tools_seen(tools))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", type=Path, default=None)
    parser.add_argument("--cwd", type=Path, default=None)
    parser.add_argument("--run-budget-s", type=float, default=None)
    parser.add_argument("--source", type=Path, default=None)
    parser.add_argument("--pid-file", type=Path, default=None)
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--tool-text", type=Path, default=None)
    parser.add_argument("--print-tool-text", action="store_true")
    args = parser.parse_args(argv)
    if not args.print_tool_text and (args.task_file is None or args.cwd is None):
        parser.error("--task-file and --cwd are required for a turn")
    if args.pid_file is not None:
        args.pid_file.write_text(str(os.getpid()), "utf-8")
    if args.source is not None:
        # On this process's import path only: an environment variable would also reach the
        # programs the agent runs.
        sys.path.insert(0, str(args.source.resolve()))
    if args.print_tool_text:
        return print_tool_text()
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

    tool_text: dict[str, dict[str, Any]] = {}
    changed: list[str] = []
    if args.tool_text is not None:
        try:
            tool_text = read_tool_text(args.tool_text)
            importlib.import_module("tools.schemas")
            changed = apply_tool_text(importlib.import_module("tools.registry").registry, tool_text)
        except (ToolTextError, ValueError) as exc:
            emitter.emit_result({"failed": True, "error": f"tool text: {exc}"})
            return 2
        _clear_tool_definitions()

    runtime: dict[str, Any] = importlib.import_module(
        "hermes_cli.runtime_provider"
    ).resolve_runtime_provider(requested=provider, target_model=model)
    assembly = importlib.import_module("persistence_assembly")
    store = assembly.open_persistence(assembly.profile_scope(), eager=True)
    agent_type = importlib.import_module("run_agent").AIAgent
    user = StdinUser() if args.interactive else None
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
        **({"clarify_callback": user.clarify} if user is not None else {}),
    )
    if tool_text:
        wrong = check_tool_text(getattr(agent, "tools", None), tool_text)
        if wrong:
            agent.close()
            emitter.emit_result(
                {"failed": True, "error": "tool text: not in the tool list: " + ", ".join(wrong)}
            )
            return 2
        active = set(tools_seen(getattr(agent, "tools", None)))
        _emit(
            {
                "type": "tool_text",
                "laid": [name for name in changed if name in active],
                "inactive": [name for name in changed if name not in active],
            }
        )
    if user is not None:
        user.install()
    emitter.attach(agent)
    recorder = CallRecorder(openai=provider == "openai")
    recorder.attach(agent)
    result: dict[str, Any] = {"failed": True, "error": "the turn did not run"}
    code = 1
    try:
        result = agent.run_conversation(task)
        # A turn that failed (the provider refused it) ends the conversation.
        while user is not None and not result.get("failed"):
            said = user.follow_up(str(result.get("final_response") or ""))
            if said is None:
                break
            result = agent.run_conversation(said, conversation_history=result.get("messages"))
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
            _emit(deliverables_record(cwd))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
