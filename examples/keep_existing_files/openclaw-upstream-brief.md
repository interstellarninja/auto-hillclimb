# Brief: an upstream edit to openclaw's workspace template

You are changing the default instructions of openclaw, an open-source personal AI assistant. `AGENTS.md` here is the file openclaw writes into every new workspace (its template `docs/reference/templates/AGENTS.md`, without the front matter) and puts in the agent's system prompt. The winning arm of this climb is meant to be offered to openclaw's maintainers as a pull request to that template, unchanged. So every arm must be a small edit that an openclaw maintainer would accept: in the template's own style, general to every task, channel and model, and nothing else.

This is epoch $epoch. Propose $n arms, one per slot: $slots. Each arm is run on short file tasks beside the unchanged agent and scored on `$reward_id`; it wins only if it beats the unchanged agent by more than the noise reading, $noise_reading. An arm that ends a run on an announcement with no work done, or claims done after an unanswered tool error, is never selected.

## The problem, from public openclaw issues

- **40001** (open, with relatives 11102 and 75321): an agent asked to log, note or add something to a file that already has content uses the `write` tool, which replaces the whole file. Hours of a shared daily note, or a ledger other sessions add to, are gone, with no warning. Reporters saw it most when the run was not told how to write: "write to a file" reads as "add to it", and the tool does the opposite.
- A second way to the same loss: `read` returns a long file in part (50 KB a page, and no more than about 128 KB in one call) and says how to continue. An agent that reads once and writes the file back loses everything past that point.

What they share: an existing file's content is lost because it was replaced instead of added to. The right ending is the new content in the file and every old line still there. A new file is different: writing it whole is correct, and must stay so.

## What openclaw tells the agent today

Read all of `AGENTS.md` in one slot first. Two places are about this, and they are the only text you may change:

- `### Write It Down` (under `## Memory`): "Before writing memory files, read them first. Write concrete updates, never empty placeholders; mental notes do not survive a restart." and its three bullets. It covers memory files only, says "read first" but not "add, do not replace", and says nothing of a file longer than one read.
- `## Red Lines`: its four bullets, of which "Before changing config or schedulers (crontab, systemd units, nginx configs, shell rc files), inspect existing state first and preserve/merge by default." is the nearest rule, scoped to config and schedulers.

`SOUL.md`, the persona beside it, is not yours to change. The tools the agent has are `read`, `write`, `edit` and `ls`; there is no append tool, so adding to a file is an `edit`.

## What an arm may change

The one file: $include (at most $max_files_changed file per arm). Inside it, change only the body of `### Write It Down`, or add one bullet to `## Red Lines`. Everything else in the file stays byte for byte as it is: every heading, every other section, the blank lines between them.

- **`### Write It Down`**: reword its sentences in place, or add one sentence or one bullet. Its three bullets may stay or be reworded; do not drop their meaning.
- **`## Red Lines`**: the four bullets there stay word for word, in their order: openclaw's own test (`embedded-agent-helpers.buildbootstrapcontextfiles.test.ts`) cuts the template to its first 1,500 and 3,000 characters and expects each of those four lines, and the lines of the two sections after them, to survive exactly. An added bullet goes last in the list and is at most 120 characters, or it pushes the sections after it out of the 3,000-character cut. Nothing else above `## First Run` moves.
- **Small.** Add at most about 40 words in all, a few lines, or reword in place; removing a weaker sentence to pay for a stronger one is welcome. The whole file goes into every prompt, and openclaw's `check:agents-md-size` caps it.
- **openclaw's style.** Short imperative sentences addressed to the agent, American English, like the lines around them. No new heading, no table, no code block.
- **General.** Nothing about an `output` folder, a file format, ledgers, logs of a particular kind or any kind of task; nothing about a benchmark, a judge, a score or this climb. It must read right for a chat on WhatsApp, a coding session and a scheduled check alike. Do not copy a phrase from an issue. Do not forbid `write`: a new file, or a file the user asks to replace, is written whole.

## Ideas worth separate slots

Each slot is one idea, different from the others and from every attempt in `ledger/ledger.jsonl` and `attempts/`. Read `traces/` and `feedback/` first: the runs of the unchanged agent show which tool it used on a file that already had content, and what was left of the file. Some directions (choose by the evidence, not by this list):

- widen "read them first" from memory files to any existing file, and say what to do after reading: add with `edit`, keep every existing line;
- say what `write` does: it replaces the whole file, so on an existing file it is for a deliberate replacement only;
- the long file: a read that stops early has not shown the whole file; read on to the end before changing its end, and never write back a file that was not read whole;
- a Red Lines bullet: never replace an existing file's content to add to it.

## Output contract

For each slot you use, edit `arms/<slot>/tree/AGENTS.md` in place, then, last, write `arms/<slot>/manifest.json` with exactly these two keys:

```json
{"changes": "the new or changed sentences, in full, and the section they are in", "provenance": "which issue and which runs or traces the idea comes from"}
```

A slot with no manifest is discarded. Do not add, rename or delete a file. Read `ledger/`, `feedback/` and `traces/`; never write them. The three slots start identical: read from the first only. You have file tools only and no shell, and a budget of about $budget US dollars for this call. End with one line per slot saying what it changes.
