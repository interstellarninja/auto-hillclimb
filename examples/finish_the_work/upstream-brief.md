# Brief: an upstream edit to hermes's "Finishing the job" guidance

You are changing the source of the hermes agent, an open-source AI agent written in Python. The winning arm of this climb is meant to be offered to hermes's maintainers as a pull request, unchanged. So every arm must be a small edit that a hermes maintainer would accept: in hermes's own style, general to every task and every model, and nothing else.

This is epoch $epoch. Propose $n arms, one per slot: $slots. Each arm is run on short file tasks beside the unchanged agent and scored on `$reward_id`; it wins only if it beats the unchanged agent by more than the noise reading, $noise_reading. An arm that ends a run on an announcement with no work done, or claims done after an unanswered tool error, is never selected.

## The problem, from two public hermes issues

- **167188**: agents end their turn mid-task by announcing the next step ("Let me check its state and the host:") instead of making the call; the turn ends with no error and is shown as complete, and work resumes only when the user types "continue". Some turns end by asking permission to continue instead of continuing. hermes's prompt has a line for this ("Never end your turn with a promise of future action — execute it now", in `TOOL_USE_ENFORCEMENT_GUIDANCE`), but it is sent only to model names that match a list of families (`TOOL_USE_ENFORCEMENT_MODELS`); Claude models and any aliased or custom model name never get it.
- **167158**: after the active task was lost mid-turn, the agent acknowledged a side request and the turn was settled as complete, with the original job unfinished and nothing said about it.

What both share: a turn that ends without the work done and without saying so. The right ending is either the work finished, or a plain statement of what is not finished and why (a missing or empty input, a failed tool, a contradiction it cannot resolve), with whatever could be done done and nothing invented.

## What hermes sends every model today

`TASK_COMPLETION_GUIDANCE` in `agent/prompt_builder.py`, headed `# Finishing the job`, is the one universal block about finishing: every session with tools gets it, whatever the model (`_guidance_parts` in `reference/hermes-ref/agent/system_prompt.py`). Read the whole system prompt Claude gets on the CLI in `reference/hermes-ref/tests/fixtures/prompt_surface/prompts/cli.claude.txt`: the persona first (it already says finished work gets "a short report of what changed, what's verified, and what's left"), then this block, then the others.

## What an arm may change

The file you may change: $include (at most $max_files_changed file per arm). Inside it, change only `TASK_COMPLETION_GUIDANCE`: the text of its string and, if your change makes them wrong, the two comment lines directly above it. Everything else in the file stays byte for byte as it is: no other constant, no model list, no gate, no function, no import, no formatting.

- **Small.** The block "ships in every cached prompt — keep tight" (its own comment). Add at most about 60 words in all, or reword in place; removing a weaker sentence to pay for a stronger one is welcome. Keep the `# Finishing the job` heading.
- **hermes's style.** Plain imperative sentences addressed to the model, like the block's own and its neighbours' (`TOOL_USE_ENFORCEMENT_GUIDANCE`, `OPENAI_MODEL_EXECUTION_GUIDANCE`). Keep the string a parenthesised run of adjacent literals ending in `\n` between lines, as now, with lines of the file under 120 characters.
- **General.** Nothing about files, folders, CSV, deliverables under `output/`, invoices or any kind of task; nothing about a benchmark, a judge, a score or this climb. It must read right for a coding session, a chat on Telegram and a cron job alike. Do not copy a phrase from an issue.
- **No test changes.** hermes rejects change-detector tests (root `AGENTS.md`), and its prompt snapshot (`tests/fixtures/prompt_surface/`) is regenerated when the pull request is prepared, not by you.

## Ideas worth separate slots

Each slot is one idea, different from the others and from every attempt in `ledger/ledger.jsonl` and `attempts/`. Read `traces/` and `feedback/` first: the runs of the unchanged agent show how its turns end. Some directions (choose by the evidence, not by this list):

- the universal form of "do not end your turn on an announced next step: make the call now", so models outside the family list get it too;
- how to end a turn that cannot finish: say first and plainly which part is not done and why, do what can be done, and never present partial work as complete;
- when a required input is missing, empty or contradictory: name it in the answer rather than working around it silently or filling the gap with a guess.

## Output contract

For each slot you use, edit `arms/<slot>/tree/hermes-src/agent/prompt_builder.py` in place, then, last, write `arms/<slot>/manifest.json` with exactly these two keys:

```json
{"changes": "the new or changed sentences of the block, in full", "provenance": "which issue and which runs or traces the idea comes from"}
```

A slot with no manifest is discarded. Do not add, rename or delete a file. Read `ledger/`, `feedback/`, `traces/` and `reference/`; never write them. The three slots start identical: read from the first only. `prompt_builder.py` is long: search for `TASK_COMPLETION_GUIDANCE` and read around it with an offset and a limit. You have file tools only and no shell, and a budget of about $budget US dollars for this call. End with one line per slot saying what it changes.
