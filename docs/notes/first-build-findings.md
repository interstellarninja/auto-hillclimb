# What the first build found

7 December 2026. The first build ran `auto-hillclimb` end to end on live inference: one LAB
task, two target harnesses (the hermes agent and a private reference harness, which is not in
this repository), a Claude Code proposer, under a spend cap of USD 10 for the whole build. This note says what was measured and what it does and does not show. Every number is
from a run directory (`runs/`, kept out of the repository) or from a probe written up in a
neighbouring note.

The task throughout is `banking-finance/compare-compliance-certificate-against-financial-covenants`
at LAB `v1.4.0`: five source documents, one `.docx` deliverable, 49 pass-or-fail criteria. The
agents and the judge are all `claude-sonnet-5-5`.

## What it does not show

**No arm is shown to be better, on either harness.** One task and one trial per arm cannot
clear a noise floor, and the judge shares a model with what it marks. The runs prove the
machinery: a climb can be declared, run, capped, interrupted, resumed and reported, on two
unrelated harnesses, with the evaluation out of the proposer's reach.

## Measured costs

| What | Cost (USD) | Notes |
|---|---|---|
| Judging one deliverable (49 criteria, one call each) | 0.16 to 0.20 | 0.2001 in the first measurement; 0.159 to 0.190 across the five cells of the private reference harness. With the shared prompt text cached. The same calls with nothing cached would have cost 1.03 |
| One cell of the private reference harness (agent plus judge) | 0.46 to 0.54 | agent 0.29 to 0.35, about 150 to 166 seconds |
| One hermes cell (agent plus judge) | 0.54 to 0.57 | agent 0.36 to 0.38, judge 0.19; 161 to 184 seconds. Three or four model calls: the agent reads all five documents in one round and writes the memo in one reply |
| One proposer call (Claude Code, two arms) | 0.066 | on Claude Code's own login, not the climb's key; 22 seconds |
| One proposer call (Claude Code, one arm, hermes surface) | 0.051 | 16 seconds, six tool calls |
| The fake-key probe and the adapters' tests | 0 | no call that could be billed |
| A live smoke of the hermes adapter on a three-line task | 0.018 | outside any climb's budget |

The estimate printed before the first judge call was 0.35; the call cost 0.20. The estimate declared
for a cell of the private reference harness was 1.25; the first one cost 0.47.

## Noise on identical runs

The unchanged private reference harness was scored three times in one climb: as the base, as its
repeat, and as the round's control.

| Run of the unchanged harness | Criteria passed |
|---|---|
| base | 37 of 49 |
| base-repeat | 40 of 49 |
| round 1 control | 37 of 49 |

So the noise reading (|base − base-repeat|) was 3 criteria, 0.0612 in reward. Three criteria
out of 49 is the size of effect a prompt change might hope for, which is the point: on one
task with one trial, a real improvement of that size and no improvement at all look the same.

## The race result

On the private reference harness, one round of two arms:

| Arm | What it changed | Criteria passed | Lead over base |
|---|---|---|---|
| r1-a1 | one added step in the agent's instructions | 39 of 49 | +2 (0.0408) |
| r1-a2 | the description of one tool | 37 of 49 | 0 |

No winner: neither lead exceeded the noise reading of 0.0612, and the climb ended `reported`
with no arm selected. That is the correct outcome. r1-a1's 39 is inside the spread of the
unchanged harness (37 to 40).

The whole climb on the private reference harness (five cells and one proposer call) cost 2.51 of its 6.00 cap.

## Judge disagreement

Before any agent ran, the judge was pointed at a deliverable stored from earlier work, which
an earlier judge (a different model) had already marked. The two judges gave the same verdict
on **45 of 49** criteria: three the earlier judge failed and this one passed, one the other
way. The stored run scored 39 with the earlier judge and 41 with this one.

Four criteria in 49 is more than the noise reading between two runs of the same harness. A
change of judge moves the score about as much as anything an arm did. This build uses one
judge; upstream LAB averages two.

## What holds the proposer inside its working copy

Probed against the installed Claude Code command line and written up in
`m4-proposer-isolation.md`. In short:

- The tool list (`Read, Glob, Grep, Edit, Write`) removes shell access: the session's own
  start record lists exactly those tools, and a shell call comes back as "no such tool".
- A read, a search or a write outside the working copy is refused twice over: by the
  permission system (nothing outside is ever granted, and headless nobody can grant it) and,
  independently, by `--restricted`.
- The ledger, the feedback and the traces in the working copy are read-only on disk.
- The climb's API key is taken out of the proposer's environment; it runs on its own login.
- The dollar cap of a call is checked after a model request, not before, so a call can pass
  its cap by one request. The engine settles the real figure.

The engine computes each arm's diff itself and refuses an arm that leaves the surface, so the
proposer's own account of its change is never trusted.

## What keeps the hermes target from touching the machine

Hermes is an agent with shell and file tools, run as the person, with no container. What was
found by reading its source and then by running it with a key that cannot work:

- **Every `hermes` command that runs a turn goes through a gateway owner process**, and on
  macOS a client that finds no owner starts one as a launchd job. The job is loaded once from
  a plist that is deleted straight away, is not written to the login agents folder and has no
  keep-alive, but it is a process the caller did not start. This includes the one-shot and
  stream-JSON forms the plan had meant to use. So the adapter does not use the command line.
- **The path used instead** is the one hermes's own batch runner uses: build the agent
  in-process (`AIAgent(...).run_conversation(...)`) from a small driver run by the hermes
  environment's interpreter. One process, no gateway. It still uses hermes's own config
  loader, provider resolver, session store and stream records.
- **The proof**: ten runs through the real adapter with a fake key. Each reached the provider
  and was refused (HTTP 401). Before and after: the same launchd jobs (Spotlight's
  workers aside), the same login agents, an empty crontab, no hermes process, no
  throwaway home in the temp folder, no `~/.hermes`, and the shell profiles and the entries
  of the home folder unchanged. The fake key was in no file of the run directory.
- **Two things the probe turned up that a config must pin.** Hermes by default borrows another
  program's login (another coding tool's) when it has no usable one of its own, and
  refreshing a borrowed token can log that program out. And it makes a second model call to
  name each session. Both are switched off in the pinned part of `config.yaml`, and a variant
  that switches either back on cannot be built.
- **The key is never written anywhere.** The plan allowed for a `.env` in the throwaway home;
  it was not needed. The key is in the child's environment only.
- **The child is confined by the macOS sandbox** (`sandbox-exec`), which the plan did not ask
  for and which is not a container. It can write only its throwaway root and `output/`; it can
  read nothing under `/Users` but its own code and the case folder, so not the benchmark's
  rubric, the ledger of other runs, or the person's files; it can reach the network on port
  443 only; and it cannot execute `launchctl`, `crontab`, `osascript` or `security`. A test
  with a stand-in driver tries each of those and is refused by the kernel.
- **Toolsets are an allow-list.** A variant may enable `file` and `todo` and nothing else, and
  may not add a section to `config.yaml` (MCP servers and hooks both start processes).

## The hermes runs

Declared cheaply, as the plan allowed: one baseline and one arm, so the noise was not
measured and the engine selects nothing (`noise_reading: none`, `control: false`).

| Arm | What it changed | Criteria passed | Agent tokens | Agent cost | Judge cost | Wall time |
|---|---|---|---|---|---|---|
| base | nothing | 38 of 49 | 8 fresh input, 59,843 cache reads, 69,043 cache writes, 20,515 output | 0.3838 | 0.1902 | 184 s |
| r1-a1 | one added paragraph in `SOUL.md` | 39 of 49 | 10 fresh input, 127,874 cache reads, 68,342 cache writes, 17,250 output | 0.3562 | 0.1852 | 161 s |

The climb ended `reported` with no arm selected, for 1.17 of its 2.50 cap. The arm passed one
criterion the base did not and lost none. One criterion is a third of the noise the private
reference harness showed between identical runs, so it says nothing.

What the hermes runs did show:

- **A second, unrelated harness ran through the same engine, benchmark, judge, proposer and
  ledger with no change to any of them** beyond two declared options. The adapter boundary
  held: everything hermes-specific is in one adapter folder.
- **Usage read two ways agrees.** The totals hermes's turn reports and the per-model rows of
  its `state.db` were the same in both runs. Hermes's own cost estimate was zero, with the
  status "unknown": its price table has no row for this model. The cost is this project's
  meter over hermes's token counts.
- **The `.docx` is made outside the agent.** Hermes's file tools read `.docx` and `.xlsx`
  sources themselves and write text only. The agent was told to write the deliverable as
  markdown under the `.docx` name plus `.md`; it did so both times, and the adapter rendered
  the Word file after the run.
- **Nothing was left on the machine**: no hermes process, no throwaway home, no launchd job,
  no `~/.hermes`, after the probe, after the smoke run and after both cells.
- **The two harnesses land in the same place on this task.** The private reference harness's
  unchanged runs passed 37, 40 and 37; hermes's passed 38. The surfaces are not alike, the
  base instructions were written to say the same things, and one run cannot rank them.
- **The arm echoed the judge again.** The paragraph the proposer added talks of caps that were
  amended, add-backs and baskets that expire, and errors that compound: the judge's own
  reasons for the failed criteria, generalised by one step. See the first gap below.
- **The stream keeps only the head of a tool result.** Hermes's stream records cut a tool's
  output at 5,000 characters, so the trace does not hold the full text the agent read. The
  agent itself got all of it (the token counts show that).

## Gaps to close next

1. **The proposer echoes the judge.** The judge's reasons for failed criteria are in the
   working copy on purpose, and they paraphrase the rubric. Both arms of the race on the private
   reference harness carried wording close to what the judge said was missing. The rule against it is a sentence
   in the prompt; nothing mechanical enforces it, and with one task there is no held-out set
   to catch it.
2. **A cancelled or crashed cell is charged its reservation.** (Fixed in d47b643 for a cell
   that was never staged or whose target says what it used; a timeout is still charged its
   reservation. See `self-improve-1.md`.) When a run ends with no
   measured cost (a timeout the engine enforces, a crash, a refused key) the cell is charged
   what was reserved for it and flagged as estimated. The cap stays safe, but the ledger then
   holds a figure that was not spent. Both adapters could report what was spent up to the
   stop; the hermes one already reads it from the store when its cost watchdog stops a run.
3. **No container.** The proposer is held by Claude Code's own rules, the private reference
   harness by rules of its own, hermes by a sandbox profile on macOS only.
4. **A standard-library document reader.** The judge reads a `.docx` deliverable with a small
   reader of this project's own, and there is no reader for `.xlsx`, `.pptx` or `.pdf`
   deliverables. The Word renderer is likewise a small one (headings, paragraphs, lists,
   tables, bold).
5. **One judge instead of two**, and it shares a model with the agents it marks. See the
   disagreement above.
6. **One task, one trial.** A climb that could show an arm is better needs the eight-task
   subset, repeated trials, a held-out set and a larger cap.
7. **Shared pieces lived in one adapter.** The Word renderer and the trace writer are needed
   by both targets, and in the first build one was handed across by the composition root and
   the other was written twice, because an adapter may not import another. Closed since: both
   are in `adapters/common`, which any adapter may import.
8. **Skills are not on the hermes surface**, and neither is anything hermes holds in code:
   its stock system text and its tool descriptions.

## Spend

| Milestone | Spent (USD) |
|---|---|
| M2 to M4: the judge measurement, and the baseline and the race on the private reference harness | about 2.75 |
| M5: the hermes climb (1.17, of which 0.05 is the proposer on its own login) and the smoke run (0.02) | 1.18 |
| The build | about 3.93 of the 10.00 cap |
