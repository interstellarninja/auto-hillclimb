# Changelog

Before 1.0, names and config keys may change between versions. Each item carries one of five
statuses ([vocabulary](docs/concepts/vocabulary.md)): **run live**, **run on live records**,
**proved offline**, **declared only**, **planned**. The full table, with evidence, is
[status](docs/status.md).

## 0.1.0 — unreleased

The first public version: the loop end to end, its documentation checked against the code,
and the records of the live runs that measured it ([notes](docs/index.md#notes)). Install is
from a clone.

### Run live

- Workflow steering (`run`), the capabilities route, frozen hashes.
- The race with a control and the keep rule; case-level noise, minimum effect, pass^k; a
  grouped held-out split, `episodes` and traces as cases (once): run live (private harness).
- The `hermes` target, on the host and in a benchmark's container; wording, settings and
  hermes source arms.
- Benchmarks `lab` and `terminal_bench` (calibration only); proposers `claude_code` and
  `replay`.
- [Pre-flight 1](docs/notes/preflight-1.md), from a harness's public issues to an upstream
  pull request, on public code:
  - the `pi` and `openclaw` targets in mode `workflow` (calibration cells and two climbs each),
    and `lab` on both (calibration only);
  - the finish-the-work case sets (`examples/finish_the_work/`): `episodes` file tasks with
    input files staged from the episode's `files`, `file` rules that read the deliverable
    (`contains`, `excludes`, and `section`), `spike_cases`, and the hard gates
    `claimed_done_after_error` and `announced_then_stopped`;
  - climbs on hermes's own source (`hermes-upstream.yaml`) and openclaw's own workspace
    template (`openclaw-upstream-v2.yaml`); the hermes climb's winner, confirmed on held-out,
    was released and opened as the draft pull request
    [NousResearch/hermes-agent#168647](https://github.com/NousResearch/hermes-agent/pull/168647).

### Run on live records

- Replay, priors, failure routing with queues (`triage`), verifier-strength margins.
- Held-out confirmation, thresholds and goals, slices and levers: run on live records (private
  harness).
- The record of pre-flight 1's climb 3 on hermes (`examples/hermes_preflight_1/run/`), slimmed
  to what `report` and `replay` read and with local paths replaced: the README's offline
  section reads and replays it with no key.

### Proved offline

- Steering: interactive and auto steering, with a `scripted` owner and driver, and the model
  owner and driver (`--owner agent:<owner.yaml>`, `--driver agent:<driver.yaml>`), each call
  metered at the choke point and never repeated on resume, with a fake model client.
- `widen`: a climb narrowed by `case_ids` hands its winner (else its promoted leader) to a
  child climb on every case or a declared wider set (`Climb.widened_from`); each report names
  the other. Auto steering's widen step does the same (`source_climb` with `case_ids`).
- Run modes: `mode` in a climb (`workflow`, `interactive`, `auto`) and its refusal at declare
  when the target does not run it.
- Mode `interactive`: each cell a conversation with a simulated user, `golden` (a case's
  script) or `agent` (a model playing the case's persona), its replies metered per cell
  (`user_cost_usd`) and never asked again on resume. On the fake target; on hermes on the
  host, with questions and approvals (a stand-in driver); on pi, follow-ups only, each
  resuming the session (a stand-in pi); on openclaw, follow-ups only, each one more
  `agent exec` turn given the conversation so far (a stand-in launcher). The real hermes, pi
  and openclaw probed with a fake key, pi's resume path included.
- Mode `auto`: each model call of a target's own loop metered at the choke point as a nested
  call (`budget.max_depth`, `max_fan_out`, `max_steps`; `nested/<arm>/<case>/<t>.jsonl`), the
  loop facts, the `fake` target's recursive loop; `hermes`, `pi` and `openclaw` each running
  its own tool loop as one agent at depth 1, metered as one cell, with the flat loop facts (pi
  and openclaw probed with a fake key); and the `rlm` target (a recursive language model with
  a confined REPL), declared in `examples/rlm/` and not run live.
- The two-stage race, combined arms, comparison-only slots; line, archive, frontier; the arms
  race; the blue and red routes. Red against hermes, openclaw or pi: built (each says how its
  runs are confined), never run. The ratchet by hand: proved offline by parts.
- Components and axes on every bundled target, one axis per arm by default
  (`max_axes_per_arm`), composed arms exempt.
- The `tool_text` axis on hermes: `tool_text.yaml` (each tool's description and its
  arguments' help) laid over hermes's tool registry by the driver, text only; an arm that
  changes which tools or arguments it names is refused at build (the real hermes probed with a
  fake key: the arm's text reached the request, each file tool's result unchanged).
- Two stock trajectory facts read from a trace: `repeated_tool_results` (one tool returning
  the same result whatever its input, in a window) and `announced_then_stopped` (a final
  reply that announces a next step, with no deliverable).
- Failure dispositions: every failed tool call in a trace is `recovered` (a later success of
  the same tool or on the same target), `acknowledged` (its target or error named in the
  deliverable, the final reply or an unfinished report) or `dropped`, read by code
  (`failure_dispositions`), and every error fact reads them. New: `errors_dropped`, and
  `tool_errors` for every trace; how the error facts changed is under Changed.
- `lab` `readable_copies`: a plain-text copy staged beside each `.docx` and `.xlsx` document
  and named in the context, for a target whose tools cannot open them; in the content hash,
  off by default.
- The keep-existing-files case set (`examples/keep_existing_files/`): 18 file tasks that add to
  a file that already has content (a dated note, a shared ledger or table, a file longer than
  one read returns, a log beside a new deliverable), scored by code for the new content and
  for the old lines, with its declaration on openclaw's own workspace template
  (`openclaw-upstream.yaml`) and a fake-key probe. Its base ran live twice and scored every
  criterion, so no arm ran.
- `episodes` `existing_files`: a case role for files staged under `output/`, the folder a
  confined target may write, so a case can ask a run to update a file in place and score what
  is left of it.
- The finish-the-work v2 case set (`examples/finish_the_work/cases-v2/`, `*-v2.yaml`): 24 file
  tasks, half with a gap that is easy to overlook, each answer read on its own (`section`) so a
  value named as left out is not scored as asserted, and `trials: 2`; v1 is kept for its
  recorded runs. Run live on hermes's own source and openclaw's template (no winner on either);
  `hermes-v2.yaml`, `pi-v2.yaml` and `openclaw-v2.yaml` not run live.
- A winner no held-out case could confirm (none declared, or none kept by `case_ids`) ends
  the climb `reported` with the reason "a winner cleared the noise reading; unconfirmed: no
  held-out cases"; `release` refuses it, and replay's current rule reads older run directories
  the same way.
- Target `nib` (mudler/nib, `nib --json --yolo`), on any OpenAI-compatible server; refused
  unless each run is held by the macOS sandbox or a container. Proved offline on the fake
  benchmark (`examples/nib_fake/`, against a mock server).
- Provider `localai`: any OpenAI-compatible server, any model id, priced at $0 in the climb's
  meter for that role. A hosted judge with the same id keeps its price.
  `budget.max_wall_s` bounds a climb the cap cannot. A stop names the bound reached.
  `run_child` and `Launch` take
  `stdin_text` for a harness that reads its task from stdin.
- Targets `fake`, `fake_graph`; `pi` and `openclaw` in modes `interactive` and `auto`;
  `provider: openai` beside `anthropic`. Benchmarks `fake`, `thread_suite`, `attacks`,
  `env_spec`. Proposer and classifier `fake`.
- The `claude_code` proposer composes (`compose: true`, `prompts/compose.md`) and reflects
  (`reflect: true`, `prompts/reflect.md`, answering in `reflection.json`), against a stand-in
  `claude` command; it does not compose on a red climb. On a red climb it writes attacks
  inside the declared scope (`prompts/red.md`, blank `$scope`); a brief that names `$scope`
  is refused outside a red route.
- The operator may propose: `proposer: operator` hands each epoch to the operator at the
  command line (`propose` hands the arms in; `run` exits 6 while an epoch waits). Every such
  arm is marked `origin: operator`, a climb with it needs held-out cases, and the operator's
  own work is outside the meter.
- Issues as cases: `import-issues` writes a public repository's issues as trace lines for
  `import-traces`, read with `gh` or the REST API with no token, never writing to GitHub; a
  person's picks or a filter choose them; a person fills the expected answer, or `--fact`
  scores them with a fact rule (one real read of a public repository).
- Carry-over to other models, late and arm outcomes, `release-check`, capture, halt, a spend
  window, one climb per target; the operator commands (`target fetch`, `doctor`, `status
  --wait`, `--json`, exit 6).
- Operator skills in `.claude/skills/` (`climb`, `author-climb`, `operator-propose`,
  `fix-the-loop`, `upstream-pr`), each command parsed against the command line by
  `tests/docs`, and a root `CLAUDE.md` that imports `AGENTS.md`, states the operator's
  non-negotiables and names which skill each role uses.
- Each model-calling agent keeps its prompts as Markdown templates in a `prompts/` folder
  beside its module, with a `README.md` (role, what it is shown, what it must answer, what it
  cannot see, the blanks), loaded by `adapters/common/prompts.py`; the LAB judge's prompt is
  read from `benchmarks/lab/prompts/rubric_criterion.md`. What each agent sends is unchanged,
  byte for byte.
- Harness versions: the base is `v0` and each arm an epoch kept the next (`v1`, `v2`, …),
  shown beside the arm id by `report` and `status` and listed by `report --json`; derived
  from the record, so old run directories show them too.

### Changed

Found by the live runs of pre-flight 1, each fixed with a test first (proved offline), and
the later climbs of pre-flight 1 ran with it. Stored cells keep the facts they were scored
with.

- `claimed_done_after_error` is a final reply with a dropped failure. Old meaning: the last
  result of some tool had failed, so a run that read a missing input last and then wrote that
  it was missing counted. `tool_errors_unrecovered` counts failures not recovered, now also by
  a success on the same target; `recovered_from_tool_error` is none dropped (old meaning: any
  later question, handoff or unfinished report counted, whatever it named).
- `announced_then_stopped`: a reply that asks the user a question and promises a step that
  waits on the answer ("Can you add receipts.json? I'll write the report as soon as I have
  it.") no longer counts; it had made an arm that asked instead of guessing fail a hard gate.
  Curly apostrophes ("I’ll") read as straight ones, so they no longer slip past.
- The macOS sandbox refuses a read under the home folder with "Permission denied" (`EACCES`)
  instead of "Operation not permitted" (`EPERM`): hermes's `search_files` of a folder above
  the case folder had come back as a failed call where an unreadable folder gives a skipped
  path, and each counted as a dropped error on base, controls and arms alike.
- A process target's trace (hermes, pi, openclaw, rlm) is written beside the case folder
  (`work/<arm>/<case>/<t>.trace.jsonl`), not inside it: the agent's working folder holds only
  the task's files, and the sandbox keeps the trace out of its reach. Stored run directories
  keep their traces where `trace_path` names them.
- Mode `interactive`: the simulated user's recorded replies are written beside the cell's
  folder (`work/<arm>/<case>/<t>.user-calls.jsonl`), not inside it, so the agent cannot list
  and read them, nor on a resume the replies of turns it has not reached. A stored run
  directory's `<t>/user-calls.jsonl` is read first on resume and never rewritten.
- `release` (and `widen`) read the base from the base variant the climb built and scored, so a
  surface the target lays from elsewhere (hermes's `hermes-src/` from its export) can be
  released. Found by the first live release of a source climb.
- The base hash reads the surface where the target lays it from (`SurfaceSourced`,
  recorded as `base_sources`), so a hermes source climb's hash covers the export's files under
  `hermes-src/` and an export changed between start and resume is refused (`ClimbDrift`), at
  resume and at `release`. Before, it covered no source file. Run directories written before
  keep their hash and rule; a surface read from its root alone hashes as before. Found by
  pre-flight 1. Proved offline.
- `target fetch` from a URL fetches only the commit `--ref` names, one commit deep (a short
  commit id is first resolved in a history of commits alone), where it cloned the whole
  history (hermes: 15 silent minutes, 1.5 GB at its peak); each phase is said on standard
  error as it starts, and its `next` line says to export the printed lines before `doctor`.
  `doctor --target` reads free space where the fetched export lives (the folder its `_EXPORT`
  variable names), not always under the cache. The hermes quickstart gives the fetch's
  measured size, a free look before the first paid climb (`--max-cells 0`, then one cell),
  says `target_options.model` overrides the home's `config.yaml`, marks its sample cases as
  placeholders that cannot score, and points to a brief for a `SOUL.md` surface
  (`examples/lab_hermes/soul-brief.md`). Found by a fresh-clone test. Proved offline.

Found by the live base runs on pi and openclaw after pre-flight 1 (a stock-prompt probe on pi,
the keep-existing-files base on openclaw), each fixed with a test first. Proved offline.

- pi's trace records the system prompt pi sent. pi keeps the prompt in the system message's
  named `sections` and leaves `content` empty, so every `system` record had held `""`; the
  record's `text` is now the content and each section in order, as pi joins them, and a later
  message that removes a section names it in `removed_sections`. Stored traces are not
  rewritten.
- A surface file the base does not have can be created by an arm. A climb whose surface
  matched no file of the base (`include: [SYSTEM.md]` on a pi folder without one, with
  `proposer: operator`) scored its baseline and then ended `failed` with `SandboxError: no
  file under … matches the surface`. Where the target names a component that holds each glob
  of the surface (pi's `SYSTEM.md`, a `skills/**` folder), each slot's `tree/` now starts
  empty and the arm creates the file, for every proposer; a later epoch on a parent whose arm
  deleted the file opens the same way; `release` reads such a base as having no surface file.
  Where the target names no such component the climb is refused at declare, before any cell
  (`--max-cells 0` shows it), naming the fix.
- `report --json`: the reference says that `attempts` holds every scored arm's row whatever
  the terminal, and that `outcomes` is the late outcomes (`outcomes.jsonl`), empty until one
  is recorded; a failed climb's empty `outcomes` had been read as its scores being lost.
- pi: an empty `APPEND_SYSTEM.md` in the base is pi's stock prompt with nothing appended. The
  adapter had refused an empty file, so a stock base carried a no-op line that pi sent as an
  addendum. The empty file is now not laid in the agent folder (pi appends any file that is
  not zero bytes), `memory/` notes alone are appended when there are any, a missing file is
  still refused (its message names the empty file), and an arm that empties a file its parent
  filled is still refused.
- openclaw: an event openclaw stored compressed (a large tool result) is read on Python 3.12.
  It was read only with Python 3.14's `compression.zstd`, so on 3.12 a trace lacked what a
  large `read` returned (`transcript_unreadable`). It is now also read with the `zstandard`
  package when installed, else with the `zstd` command on `PATH`; neither is a dependency of
  this package. With no reader the event is still counted and the trace's `outcome` says how
  to get one (`transcript_unreadable_fix`). Stored traces are not rewritten: the store they
  were read from was removed with the run.
- A climb paused after the baseline can be ended at no cost. `run <run_dir> --last-epoch 0`
  (or `tell "last-epoch 0"`, then the next run), given before epoch 1 has a recorded proposal,
  ends the climb `reported` with the reason "no epoch ran: the climb was ended after the
  baseline (last-epoch 0)": no proposer call, and no held-out cell. Before, it went on to
  score the base on the held-out set (live cells, with nothing to confirm) and reported "no
  arm cleared the noise reading", so a base with no headroom was left paused with no
  terminal. Replay reads the new reason as recorded under both rules; a later message after
  an applied `last-epoch 0` finds no epoch left (0 had been read as "no ending epoch").

### Declared only

- `Climb.scenario`; the `subagent` and `hook` axes (openclaw's named agents probed with a fake
  key and kept closed).

### Planned

- The model owner and driver, and the AI user, run live; `rlm` run live, and a sub-call of
  `rlm` that is itself an RLM.
- A first red run against hermes, openclaw or pi.
- Mode `interactive` on hermes in a container; a question and approval channel on pi and
  openclaw; mode `auto` on hermes with its delegation confined and metered.
- A failure classifier that calls a model; openclaw and pi in a benchmark's container;
  multi-turn and tool environments; episodes that carry state across cells; interaction
  patterns that need a judge; the ratchet as one command; watch.

### Renamed

Names changed during development; each old spelling, and whether it still reads, is in
[renamed names](docs/reference/deprecated-names.md).

- The round is the epoch (`max_epochs`, `arms_per_epoch`, `--last-epoch`, arm ids `e1-a1`; a
  run directory declared before keeps `r1-a1`); the cheap stage is the spike run (`spike`,
  `spike_gate`, `spike_carries`) beside the full run; the person-only step after a climb is
  the release (`release-check`, the `release` ask, `release` writing `release/<arm>.patch`):
  [renamed names](docs/reference/deprecated-names.md).
