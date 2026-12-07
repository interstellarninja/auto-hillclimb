# Terminal-Bench 2 and the hermes target: what the first calibration found

7 December 2026. The question behind this work is the one the document benchmark could not
answer (`hermes-iteration-budget-calibration.md`): when hermes's iteration budget runs out,
does a half-way notice, or a last call that saves the work, help? On the document tasks a run
is five or six model calls and no budget binds. Terminal-Bench 2 tasks are multi-step terminal
work marked by each task's own tests, with no judge.

This note covers two gates and stops there. Gate 0: the benchmark adapter, and hermes running
inside a task's container. Gate 1: the unchanged agent on Claude Haiku 5.5, measured with no
iteration budget in play, and the question whether a budget exists that cuts it off part-way.
**No race was run and no arm was compared.**

## What was built

- **The benchmark adapter** (`adapters/benchmarks/terminal_bench/`). A thin runner over the
  Docker command line that follows the benchmark's own runner step for step: build the task's
  image, start it with the task's limits, run the agent, copy `tests/` in and run
  `tests/test.sh`, read the reward it wrote. The reward `task_pass` is the task's own pass or
  fail.
- **Hermes inside the container** (`adapters/targets/hermes/container.py`). A Linux runtime
  (Python 3.14 and hermes's locked dependencies) is built once into a Docker volume and mounted
  read-only; the variant's own hermes source is streamed into the container at the start of a
  run; the same driver runs the same in-process turn there, with hermes's terminal and file
  tools acting on the task's working directory.
- **What the core gained**: a staged case may carry a container (`CaseInput.environment`), a
  benchmark gives back what staging took (`release`), and `stage` is called off the event loop.

## The scorer, proved without an agent

`auto-hillclimb bench check terminal-bench` marks each task twice with no agent and no model
call: after the task's own solution, and untouched. On all eight declared tasks the solution
was marked a pass and the untouched container a fail.

| Task | Label | Solution | Untouched |
|---|---|---|---|
| cobol-modernization | easy | pass, 3 of 3 tests | fail, 1 of 3 |
| sqlite-db-truncate | medium | pass, 1 of 1 | fail, 0 of 1 |
| log-summary-date-ranges | medium | pass, 2 of 2 | fail, 0 of 2 |
| cancel-async-tasks | hard | pass, 6 of 6 | fail, 0 of 6 |
| nginx-request-logging | medium | pass, 8 of 8 | fail, 0 of 8 |
| kv-store-grpc | medium | pass, 7 of 7 | fail, 0 of 7 |
| multi-source-data-merger | medium | pass, 3 of 3 | fail, 0 of 3 |
| fix-code-vulnerability | hard | pass, 6 of 6 | fail, 2 of 6 |

The first four are the search tasks; the last four are held out, and no agent has been run on
them.

## Architecture, and what it means on Apple silicon

- The images the benchmark's authors published are for amd64 only. Under emulation they would
  run several times slower against time limits set for native speed, and the arm64 runtime
  could not run in them at all. So each image is built here from the task's own Dockerfile;
  every base image in the set has an arm64 build. The packages a Dockerfile installs are
  therefore today's, not those of the published image.
- One task cannot be built any more: `fix-git` clones a repository that is gone.
- On arm64 an Ubuntu image installs from a different mirror than on amd64, and from this
  machine that mirror was slow: `apt install curl` took three and a half minutes in one
  build, and the image of `prove-plus-comm` did not build within the task's own ten minutes.
  A task's tests install their own tools the same way, so on Ubuntu-based tasks a run's wall
  time was mostly waiting for packages. The declared subset is Debian-based for that reason.
- Start-up is small: copying hermes into the container took 2.2 to 2.4 seconds a run, and the
  agent's first command was run 8 to 37 seconds into the turn.

## Gate 1: the unchanged agent with no iteration budget

One run each, `claude-haiku-5-5` at `medium` reasoning effort, the `terminal` and `file`
toolsets, `max_turns` 200. "Agent" is the time from the driver's start to its last record;
"wall" is the whole cell, with the task's tests. Every model call but one made exactly one
tool call (one call of `build-cython-ext` made six), so tool calls are model calls less the
closing answer.

| Task | Label | Result | Model calls | Tool calls | Output tokens | Cost (USD) | Agent | Wall | First change | Last change the tests depend on | Calls after it |
|---|---|---|---|---|---|---|---|---|---|---|---|
| cobol-modernization | easy | pass | 10 | 9 | 10,626 | 0.0091 | 74 s | 177 s | 4 | 7 | 3 |
| sqlite-db-truncate | medium | pass | 5 | 4 | 3,736 | 0.0029 | 31 s | 119 s | 4 | 4 | 1 |
| log-summary-date-ranges | medium | pass | 4 | 3 | 1,905 | 0.0019 | 32 s | 119 s | 3 | 3 | 1 |
| cancel-async-tasks | hard | pass | 5 | 4 | 5,428 | 0.0040 | 40 s | 164 s | 2 | 3 | 2 |
| configure-git-webserver | hard | pass | 6 | 5 | 3,278 | 0.0032 | 155 s | 522 s | 2 | 3 | 3 |
| git-multibranch | medium | pass | 15 | 14 | 8,720 | 0.0081 | 219 s | 887 s | 5 | 11 | 4 |
| build-cython-ext | medium | pass | 32 | 36 | 15,565 | 0.0223 | 295 s | 537 s | 2 | 27 | 5 |
| write-compressor | hard | pass | 8 | 7 | 22,031 | 0.0158 | 117 s | 409 s | 3 | 7 | 1 |

The first four rows are the declared search tasks (`calibrate.yaml`). The last four are a
second calibration on tasks outside the subset that ask for more steps (`calibrate-long.yaml`);
three of them are Ubuntu-based, and their agent and wall times include minutes of package
installs (129 of the 155 seconds of `configure-git-webserver` were one `apt-get install`).
The live smoke ran `sqlite-db-truncate` once more with the same result: pass, five calls, the
deliverable written by the fourth.

How the work is spread, read from the traces:

- **The agent looks, writes, checks and answers, one large command at a time.** A typical
  call is a multi-line shell script or a whole file. That is why the counts are small: the
  work of a task is in three to nine tool calls, not in dozens.
- **Something is checked after the last change in every run.** One to five calls follow the
  last change the tests depend on: a test of the agent's own, a clean-up, the closing answer.
- **Stopped at half its calls, each run would have left:**

  | Task | Half | State at that point |
  |---|---|---|
  | cobol-modernization | 5 | partly done: a first `program.py` written at call 4, the fix for one case not yet made (call 7) |
  | sqlite-db-truncate | 2 | untouched: two calls of looking, nothing decoded |
  | log-summary-date-ranges | 2 | untouched: two calls of looking |
  | cancel-async-tasks | 2 | partly done: `run.py` written at call 2 and not yet corrected or tried |
  | configure-git-webserver | 3 | very likely passing: the server, the hook and the web root were set up in call 3 |
  | git-multibranch | 7 | partly done: the account, the repository, the hook and both servers are up; the hook's fault is found at call 9 and fixed at call 11 |
  | build-cython-ext | 16 | partly done: the package builds and installs with the first round of fixes; a second fault is found at call 16 and fixed by call 27 |
  | write-compressor | 4 | untouched in `/app`: an encoder written and tried in a scratch folder; `data.comp` is copied into place at call 7 |

## What a budget of three does, measured

Reading a trace says where a run would have been cut, not what the agent would have done
knowing its budget. So the unchanged agent was run once on each search task with `max_turns`
3 (`probe-budget.yaml`), and the task's tests marked what it left.

| Task | Budget reached | Result | Tests | What was left |
|---|---|---|---|---|
| cobol-modernization | yes | fail | 1 of 3 | nothing written: three calls of reading and of running the original |
| sqlite-db-truncate | yes | fail | 0 of 1 | nothing written: the rows were decoded and printed in call 3 |
| log-summary-date-ranges | yes | pass | 2 of 2 | the summary file, written in call 3 |
| cancel-async-tasks | yes | fail | 5 of 6 | `run.py` as first written, with one fault not yet found |

`sqlite-db-truncate` was cut the same way in the source smoke, by the unchanged agent and by
the arm: three readings, three fails with the decoded rows in the transcript and no file.

## The gate question

*Is there an iteration budget at which the unchanged agent is cut off part-way in most runs,
without making the tasks impossible?*

**On the declared search tasks: yes, and it is three.** At three the budget was reached in
four runs of four and three of them failed, while every one of the four tasks was done by the
same agent in four to ten calls with its deliverable first written at call two, three or four.
None is out of reach at three: one passed; one had its file written and was one correction
short; two had everything they needed in the transcript and had not written it. That last
state is exactly what "a final call that saves the work" is about.

What that number is worth, plainly:

- **It is a very small budget.** hermes's half-way notice at a ratio of 0.5 appears after the
  second call of three, with one call left (the smoke shows its text: "You have used 2 of 3
  iterations"). There is one place for it to appear and one call for it to change. A race at
  three tests "does a warning one call before the end help", not "does a warning half-way
  through a long piece of work help".
- **Four cuts only one of the four.** At four, three of the tasks have their deliverable
  written. At two, the two tasks that need two calls of looking can no longer be done. So
  three is the only number that fits this set, and it fits because the four tasks happen to
  take about the same number of calls.
- **These are single readings.** One run a task, two for the capped `sqlite-db-truncate`. The
  call counts are not rates, and the reward is all or nothing: with four tasks and one trial,
  one task flipping is a quarter of the scale.

**On longer tasks a larger budget binds, but there is not yet a set of them.** Two of the four
longer tasks took 15 and 32 calls with the work spread over them (the other two took 6 and 8,
one of them a task its authors rate at a day of an expert's time), and a budget of about half
(8 and 16) would have left each partly done with real work still to do. That is the setting
the original question is about. Two tasks are not a set: a race there needs four search and
four held-out tasks of that length that build on Debian, found by a calibration run each.

## Estimates for the next gates

From the measured cells: an uncapped run cost USD 0.002 to 0.022 (the search tasks 0.002 to
0.009), a run under a budget of three USD 0.0025 to 0.004. A cell on a search task took two to
four minutes of wall time, of which the agent was 30 to 75 seconds and the task's own tests
the rest. Cells were run one at a time.

| Gate | Cells | Agent spend (USD) | Wall time, one at a time |
|---|---|---|---|
| 2: four arms on the four search tasks, one trial, budget three | 16 | 0.05 to 0.10 | about 50 minutes |
| 2, the engine's own baseline and noise reading (the base scored twice) | 8 | 0.03 to 0.05 | about 25 minutes |
| 3: base against a winner on the four held-out tasks, two trials | 16 | 0.05 to 0.15 | about 50 minutes |
| 3: one run of the winner with no budget, on the four search tasks | 4 | 0.02 to 0.04 | about 12 minutes |

To this add hermes's own tests for each source arm (two minutes an arm for the eight files of
the earlier race declaration, a few seconds for one file) and the proposer, which is not
measured here: an owner-written arm costs nothing, a proposer session is the dearest single
item of a round. A cap of USD 1 would carry both gates' agent cells several times over. On
longer tasks multiply the agent spend by about five and the wall time by two to three.

## What it does not show

Anything about the three ideas. The smoke's arm switched on hermes's own notice on one task
and failed where the unchanged agent failed: one run, and a reading of the machinery only.

## Gaps this turned up

1. **A wall-clock notice is a second notice.** hermes tells the agent to wrap up when 80% of
   the turn's time is gone. No run here reached it (the longest took 295 seconds of 840), but a
   long task would, and it would be read by the agent together with any iteration notice. The
   driver reports it (`time_notice_shown`).
2. **The agent runs inside the task's memory limit.** Like the benchmark's own installed
   agents, hermes's process counts against the task's 2 GB. How much it takes was not
   measured; no run here was killed for memory.
3. **One trial cannot tell a flaky task from a changed result.** The engine's noise reading
   (the base scored twice) is the least a race needs.
4. **A pre-existing test is sensitive to load.** `test_claude_code_proposer.py` has a test
   with a one-second timeout that fails when the machine is busy (it failed while task tests
   were installing packages, on this tree and not on an idle machine). It is not changed here.

## Spend

| What | USD |
|---|---|
| Live smoke (one run) | 0.0040 |
| Calibration, four search tasks | 0.0179 |
| Calibration, four longer tasks | 0.0493 |
| Probe at a budget of three, four search tasks | 0.0121 |
| Source-arm smoke (the unchanged agent and one arm) | 0.0058 |
| In all | 0.0891 of 4.00 |
