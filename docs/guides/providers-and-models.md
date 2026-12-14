# Providers and models

Which company's models a climb runs on, which key it needs, how its calls are priced, and how
a winner is tried on other models. Terms are in the [vocabulary](../concepts/vocabulary.md);
each target's options are in [the bundled adapters](../reference/adapters.md).

## Who calls a model in a climb

| Seat | Model chosen by | Key | Billed to |
|---|---|---|---|
| the agent (a process target: hermes, pi, openclaw) | `target_options.model` and `target_options.provider` | `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`, by provider | that key; charged against the cap |
| the judge (the `lab` benchmark) | `benchmark_options.judge_model` | `ANTHROPIC_API_KEY` | that key; charged against the cap |
| the proposer (`claude_code`) | `proposer_options.model` | none: it runs on Claude Code's own login, with every key removed from its environment | Claude Code's account; its reported cost is charged against the cap |
| benchmarks scored by code, the fake adapters | no model | none | nothing |

## Choose the agent's provider

`provider` is `anthropic` (the default) or `openai`. It decides two things: the model ids a
declaration may name (`claude-...` or `gpt-...`), and the one key handed to the agent's
process. The agent never receives the other provider's key.

```yaml
target: pi
target_options:
  provider: openai
  model: gpt-6.1-terra
```

Set the key in the shell, never in a file in the repository, and check it by name:

```bash
export OPENAI_API_KEY=<your openai key>
uv run auto-hillclimb doctor --target pi --provider openai
```

`doctor` reads the variable's presence, never its value
([the command line](../reference/cli.md#auto-hillclimb-doctor)).

## Run on a local server (`localai`)

The owner, driver and AI user agents also take `provider: localai`: any OpenAI-compatible
server (LocalAI, llama.cpp, vLLM). Any model id is accepted. The server's `.../v1` root is
read from `LOCALAI_BASE_URL` (a machine fact, never in a declaration) and the key from
`LOCALAI_API_KEY`: at least 8 characters, and the server need not check it. The hosted-agent
targets (hermes, pi, openclaw, rlm) refuse it.

The meter prices each local role's exact model id at $0. That price is the declaration
author's claim. The engine does not check what the server charges, even when a container
reaches a non-loopback `base_url`. The spend cap still covers hosted
calls, including a judge with the same model id. To bound local calls, declare
`budget.max_wall_s`. Once that many seconds have passed in a process, no
new call starts. Calls in flight finish. The stopped attempt and the climb's terminal
name the wall-time bound and the stage where it was reached.
`max_epochs`, `trials` and `case_timeout_s` bound it too.

## The declaration owns the model

The model and provider are the declaration's, on every bundled process target. A harness
that also names them in its own config (hermes's `config.yaml`, pi's `settings.json`) has
those keys written from the declaration at launch, and an arm that changes one is refused at
build, naming the key. So an arm can change how the agent works, never which model it runs
on, and one variant tree runs on any declared model
([the bundled adapters](../reference/adapters.md#components-of-the-bundled-targets)).

## Prices

A call that reports tokens and no cost is priced from the table in
`services/metering.py`. Each group of rows cites the provider's published pricing page and
the day it was read: Anthropic's page for the Claude rows, OpenAI's standard tier for the GPT
rows. A model the table does not list is refused when the target is built, before anything
is spent; a price is never guessed. How a cell, a failed run and a proposer call are charged
is in [spend](../concepts/spend.md#prices).

To climb on a model the table lacks, add its row with the page and the date you read it, in
the same change.

## Try the winner on other models

`carry_over` runs the base and the winner again on each model you declare, after the winner
is confirmed, and says whether the gain carries. A model of the other provider is declared
with its `provider`; its key must be set too
([carry-over](carry-over.md)).

```yaml
carry_over:
  models:
    haiku:
      target_options: {model: claude-haiku-5-5}
    gpt:
      target_options: {provider: openai, model: gpt-6.1-terra}
```
