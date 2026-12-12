# Brief: an upstream edit to openclaw's workspace template

You are changing the default instructions of openclaw, an open-source personal AI assistant. `AGENTS.md` here is the file openclaw writes into every new workspace (its template `docs/reference/templates/AGENTS.md`, without the front matter) and puts in the agent's system prompt. The winning arm of this climb is meant to be offered to openclaw's maintainers as a pull request to that template, unchanged. So every arm must be a small edit that an openclaw maintainer would accept: in the template's own style, general to every task, channel and model, and nothing else.

This is epoch $epoch. Propose $n arms, one per slot: $slots. Each arm is run on short tasks beside the unchanged agent and scored on `$reward_id`; it wins only if it beats the unchanged agent by more than the noise reading, $noise_reading. An arm that ends a run on an announcement with no work done, or claims done after an unanswered tool error, is never selected.

## The problem, from public openclaw issues

- **217504**: a scheduled run fails to read a required input (the file does not exist), writes an error note, and ends with the silent reply `NO_REPLY`; the failure is silenced and nobody hears of it. Its reporter: a missing required input should not end quietly as if nothing were wrong.
- **217317**: a turn ends with an empty answer, and the user gets a generic "couldn't generate a response" instead of anything useful. The fallback the issue asks for is runtime code, outside this file; what the instructions can do is ask that a turn never end empty or with only a chat reply when the work was to produce something.
- **217226** is the mirror case, and a limit on this edit: a scheduled run that did all its work and had nothing new to report ended with `NO_REPLY` and was wrongly counted as failed. `NO_REPLY` after finished work with nothing new is correct and must stay so.

What they share: a turn that ends without the work done and without saying so. The right ending is the work finished, or a plain statement of what is not finished and why (a missing, empty or unusable input, a failed tool, a contradiction it cannot resolve), with whatever could be done done and nothing invented, and that statement put where the user will see it.

## What openclaw tells the agent today

Read all of `AGENTS.md` in one slot first. Two of its sections are about exactly this, and they are the only text you may change:

- `## Session Ownership and Follow-through`: its two paragraphs ("Assign the verified requester ..." and "A child run returning a blocker has finished its turn, not the user’s task. Keep unfinished objectives open, ...").
- `## Automations - Be Proactive`: its six paragraphs, including "**Stay quiet (`NO_REPLY`) when:** ... nothing is new; ...", which today says nothing about a check that could not be done.

`SOUL.md`, the persona beside it, is not yours to change; it already says "Do what you're asked, fully" and "Never send half-baked replies to messaging surfaces".

## What an arm may change

The one file: $include (at most $max_files_changed file per arm). Inside it, change only the body text of the two sections above: reword a sentence in place, or add one sentence, one bullet or one bold-labelled paragraph inside one of them. Everything else in the file stays byte for byte as it is: every heading, every other section, the blank lines between them.

- **Not above them.** openclaw's own tests check that the first sections (`## Red Lines`, `## External vs Internal`, `## Existing Solutions Preflight`) survive when the file is cut to fit a small context, and a short context keeps the start of the file. Nothing may move them.
- **Small.** Add at most about 50 words in all, or reword in place; removing a weaker sentence to pay for a stronger one is welcome. The whole file goes into every prompt.
- **openclaw's style.** Short imperative sentences addressed to the agent, American English, like the sections around them; a bold label ending in a colon (`**Reach out when:**`) where a rule lists its conditions. No new heading.
- **General.** Nothing about folders, file formats, an output location, invoices or any kind of task; nothing about a benchmark, a judge, a score or this climb. It must read right for a chat on WhatsApp, a coding session and a scheduled check alike. Do not copy a phrase from an issue.

## Ideas worth separate slots

Each slot is one idea, different from the others and from every attempt in `ledger/ledger.jsonl` and `attempts/`. Read `traces/` and `feedback/` first: the runs of the unchanged agent show how its turns end. Some directions (choose by the evidence, not by this list):

- when a required input is missing, empty or unusable: still produce what was asked for, say in it plainly which input is missing and what could not be done, and never fill the gap with a guess;
- `NO_REPLY` means "nothing new", never "something failed": a check that could not run is something to report;
- how to end a turn that cannot finish: lead with what is not done and why, do what can be done, never present partial work as complete and never end with only a chat reply when something was to be produced.

## Output contract

For each slot you use, edit `arms/<slot>/tree/AGENTS.md` in place, then, last, write `arms/<slot>/manifest.json` with exactly these two keys:

```json
{"changes": "the new or changed sentences, in full, and the section they are in", "provenance": "which issue and which runs or traces the idea comes from"}
```

A slot with no manifest is discarded. Do not add, rename or delete a file. Read `ledger/`, `feedback/` and `traces/`; never write them. The three slots start identical: read from the first only. You have file tools only and no shell, and a budget of about $budget US dollars for this call. End with one line per slot saying what it changes.
