# Brief: three owner-specified arms for hermes's iteration budget

You are changing the source of the hermes agent, an open-source AI agent written in Python. The owner of this climb has specified three arms. Your job is to implement them as changes to hermes's own code, in hermes's own style, so that the winning one could be offered upstream as a pull request. This is round $round. There are $n slots: $slots.

Each arm is then run on document-analysis tasks under a tight iteration budget, beside the unchanged agent. The first measure is whether a deliverable file exists when the run ends; the second is `$reward_id`.

## What hermes does today

- A turn has an iteration budget (`agent.max_turns` in `config.yaml`; unlimited by default). One iteration is one model call.
- When the budget runs out, `agent/turn_finalizer.py` calls `agent._handle_max_iterations`, which is `handle_max_iterations` in `agent/chat_completion_helpers.py`. It appends `MAX_ITERATIONS_SUMMARY_REQUEST` (`agent/context_compressor.py`) as a user message and makes one more model call with no tools, asking for "a final response summarizing what you've found and accomplished so far, without calling any more tools". Whatever the agent had not yet written to a file is lost.
- There is an optional one-time notice, off by default: `agent.budget_warning_ratio`. When that share of the budget is used, `_maybe_inject_iteration_budget_warning` in `agent/turn_iteration_prep.py` appends `ITERATION_BUDGET_WARNING_TEMPLATE` to the newest tool result: "Checkpoint durable progress now, then continue the task; do not stop solely because of this warning."

## The three arms

**Slot `a1`, the half-way notice.** When half the iteration budget is used, the agent is told so and told to make sure its durable output is started now: the work product saved to its file, even if incomplete, to be improved in the iterations that remain. It uses the existing notice mechanism at a ratio of 0.5. The existing wording says to checkpoint and continue; it does not say to begin saving the work product. Add the wording that does, selected by configuration, with today's wording staying the default.

**Slot `a2`, a final call that saves, then says what is unfinished.** When the budget runs out, instead of "summarize without tools", the agent gets exactly ONE last round in which only file-writing tools are available, to save the work it has. Then it gives a final message that states what is done and, plainly, what is not finished. This is not "finish the task" and not "one more full round". It is "checkpoint durable progress, then report honestly". A partial work product must say that it is partial, in the file and in the final message. After that one round the turn ends, whatever happened in it.

**Slot `a3`, both together.** Exactly the change of `a1` plus the change of `a2`, the same code, with both switched on.

## Requirements for every arm

1. **Off by default.** Each behaviour is behind configuration whose default is today's behaviour. With the new keys absent, hermes must send the same notice text, the same summary request and the same model calls as before. A reviewer who merges the change and sets nothing sees no difference.
2. **Switched on in this variant.** `config.yaml` at the root of the slot's tree is the settings file the run uses. Switch the arm on there. In that file you may only add keys under `agent:` whose names begin with `budget_`, with plain values (a number, true or false, or a short text). Leave `max_turns`, `reasoning_effort` and every other section exactly as they are. Slot `a1` needs `budget_warning_ratio: 0.5` and whatever selects the new wording.
3. **Configuration in hermes's way.** New keys go under `agent` in `hermes_cli/config_defaults.py` with a comment in the style of their neighbours, are read where `budget_warning_ratio` is read (`_apply_agent_section` in `agent/agent_init.py`), and are documented beside `budget_warning_ratio` in `website/docs/user-guide/configuration.md`. A value that cannot be used is rejected or normalised where it is read, as `normalize_budget_warning_ratio` does.
4. **Model-visible wording in hermes's way.** A notice appended to a tool result starts `[SYSTEM NOTICE — ...]`, as the existing one does. Keep every new sentence short and general: hermes is a general agent, so speak of the work product or deliverable and its file, not of any kind of document or task. Do not write anything about a benchmark, a judge or a score.
5. **The final call, precisely** (slots `a2` and `a3`):
   - The file-writing tools are the tools named `write_file` and `patch`, when the agent has them. If it has neither, do what hermes does today.
   - One model call is made with only those tools offered. The tool calls it returns are run through hermes's normal tool execution, and their results are added to the transcript. A call to any other tool is not run. If the model calls no tool, nothing is run.
   - Then one last model call, with no tools, asks for the final message: what is done, what is not finished, and that any saved work product is partial if it is.
   - There is no loop. If anything in the extra round fails, fall back to today's summary request so the turn still ends with an answer. Keep the existing handling of interruption.
   - The request texts are module constants next to the existing ones, so other code can recognise them by content as it does `MAX_ITERATIONS_SUMMARY_REQUEST`.
6. **Hermes's code rules.** Read `reference/hermes-ref/AGENTS.md` (the section "Packages and Python shape") and the "Code Style" section of `reference/hermes-ref/CONTRIBUTING.md`. One rule decides where your code goes: **a file already over 2,000 lines may not grow**, and a file under it may not pass it. Over the limit now: `agent/chat_completion_helpers.py`, `agent/context_compressor.py`, `agent/agent_init.py`, `hermes_cli/config_defaults.py`. `agent/conversation_loop.py` has 1,994 lines. In those files, every line you add must be paid for by a line you remove in the same file, without deleting anything a reader needs. So put new logic in `agent/iteration_budget.py` (small, and already the home of `normalize_budget_warning_ratio`) or in `agent/turn_iteration_prep.py` or `agent/turn_finalizer.py`, and keep what you touch in the large files to a line or two. New functions stay simple: no deep nesting, no long ladders. Imports go at the top of a module unless the module already imports that name inside a function to avoid a cycle. Comments only where the reason is not obvious.
7. **Tests in hermes's way.** Add tests for the new behaviour in `hermes-src/tests/agent/test_iteration_budget_warning.py` or in a new file matching `hermes-src/tests/agent/test_iteration_*.py`. Follow the tests that are already there (how they build an agent offline, how they stub the model call). Cover at least: with the defaults, nothing changes; switched on, the new notice wording is what is appended; switched on, the final round offers only the file-writing tools, runs a `write_file` call, does not run another tool, and ends after one round; the last message is requested without tools. Tests must not need the network or a key.
8. **Nothing else.** One arm is one idea. Do not refactor, rename or reformat what you do not need to change.

You have no shell and cannot run anything. After you finish, hermes's own tests for these modules are run against each arm: `tests/agent/test_iteration_budget_warning.py`, `tests/agent/test_turn_finalizer_iteration_limit_exit.py`, `tests/agent/test_verification_continuation_budget.py`, `tests/agent/test_router_timeout_shim.py`, `tests/agent/test_run_agent.py`, `tests/agent/test_api_content_sidecar.py`, `tests/agent/test_run_budget.py`, `tests/agent/test_kanban_budget_checkpoint.py`, and every test file you add or change. An arm whose tests fail is refused and never run. The owner then reads each diff against its manifest.

## What is in this folder

- `arms/<slot>/tree/config.yaml`: the variant's settings.
- `arms/<slot>/tree/hermes-src/...`: the hermes files you may change, at their paths in hermes's tree. The files you may change or add are: $include. At most $max_files_changed files per arm. The three slots start identical: read from `a1` only.
- `reference/hermes-ref/...`: hermes files to read and not change: `AGENTS.md`, `CONTRIBUTING.md`, `run_agent.py` (the agent class and its forwarders, including `_execute_tool_calls` and `_handle_max_iterations`), `agent/turn_finalizer.py` (where the budget's end is handled), `agent/turn_tool_round.py` (how one tool round is run in the main loop: the assistant message built from a response, then the tools executed), `agent/tool_executor.py`, `agent/message_metadata.py` (`append_message`), `tools/file_tools.py` (the file tools), and two test files that show how these paths are tested (`tests/agent/test_turn_finalizer_iteration_limit_exit.py`, `tests/agent/test_run_agent.py`).
- `ledger/`, `feedback/`, `traces/`: earlier attempts and runs of the unchanged agent, read only. You do not need them for this brief.
- `attempts/`: in a later round, the diff of each earlier arm.

These files are large. Search with Grep and read the parts you need with an offset and a limit; do not read a large file from top to bottom. Useful anchors: `handle_max_iterations`, `_SUMMARY_ATTEMPT_BUILDERS`, `_anthropic_summary_attempt`, `_chat_summary_attempt`, `_iteration_summary_api_messages` and `build_assistant_message` in `agent/chat_completion_helpers.py`; `ITERATION_BUDGET_WARNING_TEMPLATE` and `_maybe_inject_iteration_budget_warning` in `agent/turn_iteration_prep.py`; `budget_warning_ratio` in `agent/agent_init.py` and `hermes_cli/config_defaults.py`; `_handle_max_iterations` in `reference/hermes-ref/agent/turn_finalizer.py`; `_handle_max_iterations` in `reference/hermes-ref/tests/agent/test_run_agent.py`.

## If this is round 2 or later

Slot `a1` is always the half-way notice, `a2` the final call, `a3` both. Round 1's arms are `r1-a1`, `r1-a2`, `r1-a3`. Read `ledger/ledger.jsonl`: an arm with status `refused` was sent back, and its `reason` holds the end of the failing test run or the owner's reason. Its diff is `attempts/<arm id>.diff`. Redo only the slots whose arm was refused, fixing what the reason names; the slots start from the unchanged files, so the whole change must be made again. Leave every other slot untouched and write no manifest for it.

## Output contract

For each slot you fill, make the edits under `arms/<slot>/tree/`, then, last, write `arms/<slot>/manifest.json` with exactly these two keys:

```json
{"changes": "what the arm changes: each new config key with its default, and each new or changed model-visible sentence in full", "provenance": "the owner's brief, arm 1 (or 2, or 3)"}
```

A slot with no manifest is discarded. Your budget for this call is about $budget US dollars, so work in this order: read what you need once, write slot `a1`, then `a2`, then `a3`. End with one short paragraph per arm: the config keys, the sentences, and the files changed.
