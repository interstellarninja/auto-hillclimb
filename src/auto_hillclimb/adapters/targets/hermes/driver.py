"""One hermes turn, in this process, with no gateway. Run by the hermes environment's own
interpreter, never imported by this package.

    <hermes-env>/bin/python driver.py --task-file F --cwd D [--run-budget-s S]
    env    HERMES_HOME        the throwaway home (SOUL.md, config.yaml, skills/)
           ANTHROPIC_API_KEY  the provider key; read from the environment, never from a file
    stdout one JSON object per line: hermes's own stream records (``system``, ``text``,
           ``tool_use``, ``tool_result``, ``result``) and then one ``usage`` record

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-file", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--run-budget-s", type=float, default=None)
    args = parser.parse_args(argv)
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
    return code


if __name__ == "__main__":
    raise SystemExit(main())
