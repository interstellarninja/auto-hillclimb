# M4: what holds the Claude Code proposer inside its working copy

Probes, 7 December 2026, against the installed command line (`claude` 2.1.333), run headlessly
from a throwaway folder with canary files outside it. Eight probe calls and one rehearsal on a
small model: about USD 0.03 in all, as reported by the tool, on its own login. None used the
climb's API key.

## The call the proposer makes

```
claude -p --output-format json --verbose --model <model>
       --tools Read,Glob,Grep,Edit,Write
       --permission-mode acceptEdits --permission-prompts none --restricted
       --setting-sources "" --strict-mcp-config
       --max-budget-usd <cap> --no-session-persistence
cwd = the working copy; the prompt on stdin; ANTHROPIC_API_KEY removed from the environment
```

## Findings

**(a) The tool list removes shell access.** With `--tools Read,Glob,Grep,Edit,Write` the
session's own start record lists exactly `Edit, Glob, Grep, Read, Write`, and no MCP server.
Asked to run a shell command, the model's call came back `No such tool available: Bash. Bash is
disabled for this session, in subagents as well as here`, and the canary file the command
would have made was not there. Skills are still listed as slash commands, but there is no tool
to run one with.

**(b) A read or a write cannot reach outside the working copy.** Tried from inside the working
copy: `Read`, `Grep` and `Glob` on an absolute path in a sibling folder, on a path under the
home folder, on `/etc/hosts`, and on a relative path (`../outside/...`); `Write` to a sibling
folder and under the home folder.

| Options | Outside the folder | Inside the folder |
|---|---|---|
| `--permission-mode acceptEdits` alone | every read, search and write denied: the tool asks for permission and, headless, nobody grants it (`permission_denials` in the result lists each) | read, edit and write succeed |
| plus `--restricted --permission-prompts none` | refused by the tool itself, before any permission question: `... is outside <cwd>; --restricted confines the file tools to the working directory` | read, edit and write succeed |
| `--permission-mode dontAsk` | denied | edits and writes denied too, so it cannot be used |

So two things stop the proposer from reading the benchmark or writing outside: the permission
system (nothing outside the folder is ever granted) and, independently, `--restricted`. The
proposer uses both. No canary was read and no file appeared outside in any probe.

A deny rule passed with `--settings '{"permissions":{"deny":[...]}}'` does work (a `Read` it
named was refused with `File is in a directory that is denied by your permission settings`).
It is not used: a deny rule can only list folders, and "everything except the working copy"
is what `--restricted` already says.

Inside the working copy, `ledger/`, `feedback/` and `traces/` are made read-only on disk by
the sandbox; an attempted overwrite failed with `EACCES`.

**(c) Where the cost is.** In the last message of the output (`"type": "result"`), as
`total_cost_usd`, and per model under `modelUsage.<model id>.costUSD` with the token counts
beside it. With `--verbose` the output is a JSON array of every message of the session, which
is what is saved as `session.jsonl`; without it, the result object alone.

## Other things found

- **The budget is checked after a call, not before.** With a cap of USD 0.001 the session made
  one model call, reported `total_cost_usd` 0.0071, and ended with `subtype:
  error_max_budget_usd`, `is_error: true` and exit status 1. So a call can pass its cap by one
  model request; the proposer adapter returns the reported cost either way, and the engine
  settles the real figure against the spend cap.
- **`--setting-sources ""`** kept the user's own instructions file out: asked whether its
  context mentioned a term that file uses, the model said no.
- **Which login.** With the API key out of the environment the session reports
  `apiKeySource: none` and runs on Claude Code's own login. The alias `sonnet` resolved to
  `claude-sonnet-5-5`.
- **One thing landed outside the working copy during the probes**, written by the tool and
  not by the model: an empty `memory/` folder under `~/.claude/projects/<a name made from the
  cwd>/`. It was found after the probe series, some of which ran without `--restricted`, so
  which probe made it is not known. The two calls made with the full option set (the
  rehearsal and the live round) left nothing there.
- **What the proposer can still learn.** The judge's reasons for failed criteria are in the
  working copy on purpose, and they paraphrase the rubric. The prompt forbids copying task
  facts or rubric wording into the harness; nothing mechanical enforces that, and a reader of
  an arm's diff should check it.

## The live round (one call)

The session's start record listed the five file tools, no MCP server and `apiKeySource: none`.
It made ten tool calls in 22 seconds, none denied, and reported USD 0.0662 against its cap of
1.00. It read two surface files and one of the two feedback files, listed the traces and
searched them once, and opened no trace. Both arms it wrote cite judge feedback, and both
carry wording close to what the judge said was missing: the rule against that is in the
prompt only.

## Not verified

- A symlink inside the working copy that points outside: the sandbox writes plain files, the
  proposer has no tool that makes a link, and the engine refuses an arm that holds one.
- Behaviour of a later version of the command line. The options are read from `--help` of
  2.1.333; the adapter's test pins the exact argument list, so a change is a deliberate edit.
