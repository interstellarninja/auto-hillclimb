# Self-improvement session 5: one codebase from ten streams (findings)

9 December 2026. The owner's theme: ten streams were built in parallel by separate agents and
merged into `integrate/release`. Make the result read as one codebase a stranger can extend.
Consolidate and standardise; add no feature. Lenses: developer experience, configurability,
extensibility. **Behaviour does not change**: a change that needs a test edited to pass is a
behaviour change and goes to the owner.

Steps 1 to 3 are recorded here. Step 1 (the findings) changed nothing; the owner picked what was
done and settled the names; step 2 did it; step 3 re-ran the baseline and closes the note with
"Done", "Deferred" and "Gaps to close next" at the end.

## Baseline (recorded before any change, at 157dea4)

| Check | Result |
|---|---|
| `ruff check .` | 0, all checks passed |
| `ruff format --check .` | 0 |
| `mypy src tests` | 0, no issues in 214 source files |
| `pytest` | 0, 1309 passed, 4 skipped (Docker) |
| `replay` on 24 saved run directories | every one exit 0, and "the recorded rule reproduces the record: yes"; two private climbs already read differently under the current rule, as since session 2 |

Each replay's full output and its hash are kept beside the session's scratch files, so after
every change the same 24 outputs can be compared byte for byte.

## Ranked: leverage per unit of work

S, M, L are sizes. "Safe" means no test changes meaning; "pick" means behaviour or a name
changes and the owner decides.

| # | Finding | Fix | Size | Risk |
|---|---|---|---|---|
| 1 | No LICENSE, no `license` field; empty package metadata; no `__version__`, no `--version` | add LICENSE (owner's pick of licence), metadata, `__version__` and `--version` | S | pick (licence) |
| 2 | The adapter guide's install step fails as written (`uv pip install -e .` in the adapter folder: "No virtual environment found"); a plain `uv sync` silently uninstalls the adapter | two sentences in `docs/guides/target-adapter.md` | S | safe |
| 3 | Stale maps: `AGENTS.md:93` lists only `fake` and `hermes`; `api/compose.py:10` and `api/CLAUDE.md` say three entry-point groups (there are six); `core/CLAUDE.md`, `adapters/*/CLAUDE.md`, `config.md:8` ("three option mappings", the code reads four); the bundled-adapters table lacks `attacks`, owners and drivers and lists `deliverables.py` twice | edit the maps; add a test that the entry points in `pyproject.toml` appear in AGENTS.md and bundled-adapters.md | S | safe |
| 4 | About 25 target functions written two to five times (copy-and-apply in `build` in five targets; `Sandbox`, `confine`, deadlines, read guard, exit errors, key and ceiling checks, the 8-character key minimum four times, the cache folder path six times) | move into `adapters/common` (`variant.py`, `process.py`, `options.py`); no test changes | S each | safe |
| 5 | No unit tests for `adapters/common/process.py` and `deliverables.py`; `_LATER_FIELDS` (`core/types.py:458`) checked by no test, so a new defaulted `Climb` field silently breaks resume of every old run | unit tests; a golden `climb.json` with its recorded fingerprint | S | safe (tests only) |
| 6 | No conformance suite: each process target carries its own copy of about 12 contract tests and the same stand-in modes | `tests/adapters/standin.py`, then `TargetContract`, `BenchmarkContract`, `ProposerContract` base classes (design below) | M | safe if tests move unchanged in meaning |
| 7 | Run-directory helpers written three times (lineage walk in `modes/interactive.py`, `modes/arms_race.py`, `services/promotion.py`; surface-file reader); `modes/auto` imports `modes/interactive` for `write_incumbent` | move into `services` | S | safe |
| 8 | The built adapters are copied field by field at six call sites; `try` (`api/interactive.py:195-222`) drops the classifier and carry-over targets, so it refuses climbs `run` accepts | one helper on `Composition`; at `try` it is a behaviour change | S | safe at five sites, pick at `try` |
| 9 | Thread scripts leak: pi and openclaw put `case.context` into the agent's task (`pi/adapter.py:304`, `openclaw/adapter.py:336`); on a `thread_suite` case that is the scripted user's whole script. hermes filters it (`hermes/adapter.py:155`). Latent: no example runs it | move hermes's `_task` into `common/thread.py`, use it in all three | S | pick (behaviour) |
| 10 | Fact `turns` defined twice: the interaction fact (the person's messages) and pi's (model turns); `pi/adapter.py:406` overwrites the stock fact | split the name; a rule that an adapter fact never shadows a stock one | S | pick (name) |
| 11 | Spend on a failed run is charged three ways (hermes raises with no usage, so the reservation is charged; pi passes `None` on a timeout; openclaw `usage or None`); usage field names differ (`cached_input_tokens` vs `cache_read_tokens`, `per_model` vs `per_run`) | one rule and one set of names in common | S | pick (behaviour) |
| 12 | `Confined` is declared by no real target (all three run sandboxed), so red climbs refuse them; only pi has `preflight`, untested | declare it where true, test it | S | pick (behaviour: red then accepts them) |
| 13 | Unknown-option errors read eight ways; the fake target, proposer and benchmark ignore unknown keys | one wording; fakes call `refuse_unknown` | S | pick (two test strings change; fakes start refusing) |
| 14 | The path rule leaks: `root` in lab and terminal_bench resolves against the working directory; `classifier_options` and carry-over `target_options` are not resolved; three loaders each walk paths | one resolver used by all three loaders | S-M | pick (`root`) |
| 15 | Duplicate closed vocabularies and bases: `TerminalKind` restated four times, `Climb.aggregate` duplicates `Aggregate`, `_Frozen` redefined six times; the docs test's vocabulary registry is hand-kept | one definition each; register closed types automatically | S | safe |
| 16 | The CLI for an operator (a person or a coding agent): paused and finished both exit 0; no `--json`; no status command; `asks` on a wrong path says "nothing to decide" with exit 0; the runs folder spelled four ways; resume needs the YAML; thin help with no examples or spend tags; `halt` does not stop a paused climb resuming; `decide` with several answers is not all-or-nothing; `tell`, `arm`, `outcome` duplicate on retry | consolidation (help text with a spends / writes / read-only tag, one `--runs-dir` with aliases, resume from a run dir, `asks` refuses a non-run-dir) is safe; `status`, `--json`, a "waiting on a person" exit code, `status --wait`, idempotency ids and a stronger halt are features for the planned operator-CLI stream | S (consolidation), M-L (features) | safe / pick |
| 17 | Two axes are both called "mode" (below) | rename so `mode` means how the target is exercised | M (docs, package, commands) | pick (names) |
| 18 | Status words: "built" covers both live and fake-only (below) | five statuses in README and vocabulary.md | S | pick (words) |
| 19 | Large files doing several jobs: `modes/interactive.py` (1184 lines, about five jobs), `core/types.py` (declaration and run records), `api/cli.py` (a 300-line dispatch), `modes/replay.py` (replay and `route`); `modes/` holds four modules that are not about steering (`replay`, `routes`, `strategy`, `arms_race`) | split by job, tests moved unchanged; leave `engine/machine.py` | M | safe |
| 20 | Layering the test permits but the design does not intend: a mode importing another (auto → interactive); `api/compose.py` importing `modes.routes.FloorBenchmark`; the engine importing auto's types for `drive_call` (required by the single spend gate, but `engine/CLAUDE.md` should say so); text rendering spread over services, modes and api; arms-race files written from `modes`, not a service, so the docs test never checks the race directory | move as listed; document the engine exception | S-M | safe |
| 21 | Going public: credit lines to another project ("Adapted from …") at `core/reward.py:1`, `core/task.py:1`, `engine/runner.py:5` with no licence named; `docs/architecture.html` is stale (LAB licence "not verified", decided "open decisions") and mentions earlier and private work in two phrases. Its section comparing agent frameworks names three framework vendors, which is the owner's pick to keep or drop; its other names (GEPA, the Darwin Gödel Machine and the rest) are public references with their licences | owner's pick on the credits; a banner or move to notes for the HTML; reword two phrases | S | pick |
| 22 | Smaller: `bench check terminal-bench` reports a missing daemon or missing tasks as "scorer NOT sound" (exit 3, message cut off); the interactive guide's owner-arm example drops the parent's change (scored 0.1111 against its parent's 0.5); one broken anchor (`#frontier-planned`); `asks --log` shows a mid-round interrupt as "applied at round 0"; report rows unsorted; no CHANGELOG, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT; a few session notes use shorthand from an earlier private practice without defining it | small edits each | S | safe, except the `asks --log` round (check first) |

What the audits found clean: no adapter imports another; no private name, home path, email,
ticket id or private-repo link in any tracked file or in the history; `runs/` is not tracked
and nothing large is; a stranger's clone, install, offline example and a guide-written target
adapter all worked first time (two documentation stumbles, item 2).

## Targets: what is written three times

hermes, pi and openclaw each solve process handling, confinement, key passing, usage reading,
trace reading and a fake-key probe. Shared today: `common/process.py` (the confined child),
`common/deliverables.py`, `common/trace.py`, `common/thread.py`, `common/options.py`,
`common/docker.py`. Still copied:

| Concern | Copies | Goes to |
|---|---|---|
| copy the parent and apply the arm's files in `build`; refuse a base that says too much | 5 targets | `common/variant.py` (`apply_arm`, `refuse_unless_base`) |
| `Sandbox` literal and check (each with a `type: ignore`), `confine`, deadlines, read guard, stop word, exit error | 3-4 | `common/process.py` |
| key presence, the 8-character minimum, secret suffixes, the cost-ceiling watch, "is the process alive" | 3-4 | `common/process.py` or `common/keys.py` |
| throwaway root, temp parent, stale-root sweep (`sweep_roots` in openclaw vs `sweep_stale_roots`) | 3 | `common/deliverables.py` |
| `text_option`, `choice_option`, the cache folder path | 6 | `common/options.py` |
| usage readers (`camel_row`, `spent`, `content_text`) | 2-3 | `common/usage.py` |
| the fake-key probe scripts | 3 | one module with a target parameter |

Two places still bypass common code: `hermes/source.py:203` makes its own temp folder; the
`claude_code` proposer manages its own process (moving it onto `run_child` changes its kill
timing, so it is a pick).

## A conformance suite (design)

No shared contract tests exist. The design, from the tests the adapters already have:

- `tests/adapters/standin.py`: the stand-in harness modes every process target's tests already
  share (`ok`, `leak`, `hang`, `crash`, `failed`, `costly`, `launchd`, `escape`, `plain_docx`,
  `mismatch`) and the `alive`/`gone` helpers.
- `TargetContract` with a `TargetKit` fixture an adapter supplies (a factory, a base surface,
  an arm, a case, and capability flags: `process`, `container`, `source_arms`, `threads`).
  Generic properties: surface equals the declaration; build is repeatable; an arm outside the
  surface is refused; a pinned setting change is `ArmRefused`; `close()` never raises; no key
  in any written file; trajectory facts present; nothing left running or on disk. Process-only
  properties (skipped without the flag): timeout kills the tree, cost ceiling stops the run,
  usage read two ways agrees, a forbidden read, write, executable and socket are refused.
- `BenchmarkContract` (`BenchmarkKit`): stable hashes; hashes move on the right inputs; splits
  stable; staging fresh each time; `release` safe; a known answer passes and an empty one
  fails without an agent.
- `ProposerContract` (`ProposerKit`): writes only under `arms/`; never sees held-out ids;
  respects `n`; a missing manifest discards the slot; spend reserved and settled.

Coverage today, property by adapter: 32 target properties against 5 targets, 12 benchmark
properties against 7 benchmarks, 9 proposer properties against 3 proposers. Gaps the suite
closes at once: surface equality, repeatable build and `close()` are tested for no target;
hermes's over-broad base home; openclaw's stale-root sweep; thread cases on pi and openclaw;
pi's `preflight`; `release` is tested only for terminal_bench and "stage again is fresh" only
for lab; no test checks that a proposer writes nothing outside `arms/`.

## Extension points: where a contributor edits

| To add | Found by name? | Files to edit (and what forces it) |
|---|---|---|
| target, benchmark, proposer, classifier, owner, driver | yes, entry-point groups | the adapter package; `pyproject.toml`; `docs/reference/entry-points.md` (tests/docs); `docs/guides/bundled-adapters.md`; `tests/api/test_compose.py`'s list of built-ins (a hand list; it broke on every merge this session) |
| topology | no: `Topology` literal and `modes/strategy.py` | `core/types.py`, `strategies/<name>.py`, `modes/strategy.py`, vocabularies.md, topologies.md, config.md |
| route | no: `Route` literal, `core/routes.py`, `modes/routes.py` | the same pattern |
| mode (steering) | no: one command module each | `modes/<name>.py`, `api/<name>.py`, one line in `api/cli.py`, modes.md, cli.md |
| reward, lever, surface kind | no: literals and lookups after build | `core/types.py` / `core/reward.py`, vocabularies.md; `Surface.kind` is required and read by nothing |
| CLI command, config key, event, closed value | by hand | the module, the reference page (tests/docs forces it) |

Literals for frozen declarations are deliberate (a declaration is hashed); the accidental parts
are the hand-kept list in `test_compose.py`, the three CLI registration styles, and lookups
that happen after adapters are built (`reward_id`, the floor, the line-topology check), so a
bad value fails late.

## Configuration

Style mostly holds (snake_case keys, `_usd` and `_s` suffixes). Inconsistent:

- the runs folder: `--runs-dir`, positional `runs_root`, `--races-dir`, hard-coded `runs/` in
  `bench`; `--run-dir` on `bench score` means a run's output folder, not a run directory;
- `--compare` with two meanings; `--ask-ttl` in hours with no unit in its name; `bench` takes
  `terminal-bench` where the entry point is `terminal_bench`;
- `arms_per_round` defaults to 1 in an arms-race leg and 2 in a climb; the cap is `budget_usd`
  in a goal and `cap_usd` in a climb;
- exit code 1 for `arms-race` is missing from the exit-code table.

Defaults that silently pick a behaviour: `sandbox: auto` runs unconfined off macOS with nothing
printed; the fakes ignore unknown option keys; a relative `root` resolves against the working
directory.

## Two axes, both called "mode"

- **Axis two, who steers the climb**, is what "mode" means everywhere today: the `modes/`
  package, `docs/concepts/modes.md`, the `interactive` and `auto` commands, the `owners` and
  `drivers` entry-point groups, and about 60 doc and docstring lines.
- **Axis one, how the target agent is exercised**, exists without a name and is never
  declared: it follows from the target and benchmark pair. A single prompt and reply
  (`episodes`, `environments`); a declared graph (`fake_graph`); a conversation with a
  scripted user (`thread_suite`, the fake target's thread play; hermes plays one turn and
  refuses more); `Budget.max_turns` caps the target's turns. `runs_in` is not axis one: it is
  where the target runs.
- Axis one has two parts: who supplies the turns (one input, or a simulated user over several)
  and who controls the flow inside a turn (a declared graph, or the model's own tool loop).
  `workflow | interactive | auto` fits if `interactive` is read as "a simulated user, with the
  model's own loop inside each turn".
- Candidate names for axis two, for the owner's pick: `steering` (the word the code already
  uses for this distinction), `pilot` (no clash; "autopilot" maps to auto), `seat` (matches
  the prose "the seat a declaration would fill"). Rejected for clashes: `driver` (the `Driver`
  port, hermes's `driver.py`), `control` (control arms), `operator` (threshold operators and
  the person at the CLI).
- **What a rename touches:** the package, the doc page, the commands, vocabulary entries and
  prose. No stored field and no fingerprint changes, because nothing stored carries "mode".
  Renaming the owner and driver seats as well would change stored data (`proposer: owner` in a
  `try` climb's `climb.json`, the `driver` reservation key in a goal, the `by:` values, the
  folders `owner/` and `goals/`): leave those alone.
- A declared axis-one field (`Climb.mode`) keeps old fingerprints only if it is added to
  `_LATER_FIELDS` with its default left out of the hash.

## Status vocabulary

"Built" today covers both what ran live and what was proved only on fakes. Proposed, strongest
first; an item takes its weakest load-bearing part:

| Status | Meaning |
|---|---|
| run live | ran inside a recorded climb on real inference |
| run on live records | a rule or command that reads run directories, run over directories live climbs wrote, with verdicts written first |
| proved offline | code and tests, on fakes, stand-ins or stubs; qualifier allowed: "(real program probed)", "(against a stub)" |
| declared only | the configuration accepts it; nothing behaves differently |
| planned | a design, or a sequence of built commands nobody has run |

Where items sit: **run live**: workflow mode, the race, the capabilities route, hermes (host
and container), `lab`, `terminal_bench` (calibration only), `episodes` (once), the
`claude_code` and `replay` proposers, pass^k, minimum effect, frozen hashes, wording and
settings arms, hermes source arms. **Run on live records**: verifier margins, held-out
confirmation, thresholds, failure routing, replay, priors. **Proved offline**: interactive and
auto modes, the two-stage race, combined arms, comparison slots, line, archive, frontier, the
blue and red routes, the arms race, `thread_suite`, `attacks`, topology moves, carry-over,
capture, halt, window, lock, trajectory and interaction facts, pi (real program probed),
openclaw, `environments` (against a stub). **Planned**: ratchet as a sequence, drift check,
watch, a model-backed owner and driver, red against real targets, multi-turn environments.
vocabulary.md's "built" splits into the first three; many of its terms carry no status, and
free-text statuses become these words.

## Names (for the owner; nothing is renamed before the pick)

Most proposed names should stay. Clashes found (27 in all) and the renames recommended:

| # | Now | Problem | Recommended |
|---|---|---|---|
| 1 | fact `turns` (interaction) and pi's `turns` | two meanings; one overwrites the other | `user_turns` and `assistant_turns` |
| 2 | "scripted" for the owner simulator, the driver, the case's user and the `fake` proposer | four meanings | "scripted owner", "scripted driver", "case user"; the proposer stays `fake` |
| 3 | `from_climb` (auto step) | reads as a parent link | `source_climb` or keep |
| 4 | `base_id`, `beat_base`, `cheap_gate_over_base` where the incumbent is meant | "base" means two things | rename to incumbent, or document |
| 5 | keep-rule `goal`, `AutoGoal`, `OwnerGoal` | "goal" three ways | `win_rule` or `keep_goal`; `OwnerGoal` → `OwnerEndState` |
| 6 | auto's person gates (`gate`) vs hard gates and `cheap_gate` | "gate" three ways | `hold` or `sign-off`, or keep |
| 7 | `route` command (failure routing) vs bench route vs `fake_graph`'s `route` node | "route" three ways | `triage`, or keep with a "failure" prefix |
| 8 | arms-race types and files (`RaceEnd`, `race.jsonl`, `--races-dir`) | "race" is also the topology | prefix `ArmsRace*`, `legs.jsonl` |
| 9 | "arms race" | "arms" collides with arm | keep, `red-blue cycle` or `duel` |
| 10 | field `noise_floor` | "floor" is also the route floor | `noise_reading`, or keep |
| 11 | case key `target` (expected answer fields) | not the target adapter | `expected` or `answer_fields` |
| 12 | episode `provenance` | long | `origin`, or keep |
| 13 | criterion prefix `path:` | reads as a file path | `pattern:`, or keep |
| 14 | fact `steps` | unclear | `tool_calls`, or keep |
| 15 | benchmark `environments`; `CaseInput.environment` (a container) | "environment" twice | `env_spec`; `CaseInput.container` |
| 16 | `pass_at` | reads as pass@k | `solved_at` or `pass_threshold` |
| 17 | `promote` / `promotion` / `approve` | one decision, three words; CLI `promotion` | CLI `promotion-check` |
| 18 | `stopped` in `GoalEndKind` and `StepStatus`; attacks criterion `stopped` | `stopped` also means "cap reached" | `done`; `blocked` |
| 19 | goal.yaml `budget_usd` | the climb says `cap_usd` | `cap_usd` |
| 20 | the five status words | | as above, or fold "run on live records" into "run live" |
| 21 | axis-two name | | `steering`, `pilot` or `seat` |
| 22 | `admitted.jsonl`, `clears` | style | `admissions.jsonl`, `cleared` |

Picked: every recommended rename except row 14 (see "Deferred"); row 9 kept; row 20 the five
words; row 21 `steering`. Each rename is a row of `RENAMED` in `core/legacy.py` and of
`docs/reference/deprecated-names.md`; old spellings still load.

## Re-run of the baseline (step 3, after the last commit)

| Check | Step 1 (157dea4) | Step 3 (after the names stage) |
|---|---|---|
| `ruff check .` | 0 | 0 |
| `ruff format --check .` | 0 | 0 |
| `mypy src tests` | 0, 214 files | 0, 248 files |
| `pytest` | 1309 passed, 4 skipped | 1557 passed, 15 skipped, 1 xfailed |
| `replay` on the 24 saved run directories | recorded | byte-identical, 0 of 24 differ |

The new tests are the contract suites, the shared-helper unit tests, the golden `climb.json`,
the renamed-names table and 25 golden old-format tests. The extra skips are contract tests that
need Docker or a target's own checkout. The one expected failure is strict: the repository's
oldest sample run is refused on resume (see the gaps). The replay comparison was run after every
commit of step 2, not only at the end.

## Done (one row per finding)

| Row | What | Commits |
|---|---|---|
| 1 | MIT licence, package metadata, `--version` | 7f92e66 |
| 2 | the adapter guide's install step works and survives `uv sync` | 4444599 |
| 3 | maps match the tree; a test holds the entry points to AGENTS.md | 0642e54 |
| 4 | code the targets wrote three times moved to `adapters/common`; one fake-key probe; one process-target shape (`ProcessTarget` with the same hooks) | 5ceae4c, c1fdd6a, 616e766 |
| 5 | shared process and deliverables helpers tested; golden `climb.json` guards old fingerprints | 92e1e81, 645ef81 |
| 6 | contract suites for targets, benchmarks and proposers | 73f3804, 59bda31 |
| 7 | run-directory lineage helpers in one service | 7010297 |
| 8 | `Composition.adapters()`; `try` passes the classifier and carry-over (pick) | 51dcd5c, 38cec45 |
| 9 | a thread's script never reaches the agent in pi and openclaw (pick) | fa0bcbd |
| 10 | `user_turns` and `assistant_turns`; an adapter fact never shadows a stock fact (pick) | a8b10d7 |
| 11 | one rule for charging a failed run, one set of usage names (pick) | 423c64f |
| 12 | hermes, pi and openclaw declare how they are confined; pi's preflight tested (pick) | ff727de |
| 13 | one wording for an unknown option; the fake target and proposer refuse one (pick) | 156cbf0 |
| 14 | one path resolver; `root` read against the declaration's folder (pick) | 4d38e86 |
| 15 | one `TerminalKind`, `Aggregate` and frozen base; closed vocabularies found automatically | feef906 |
| 16 | the consolidation half: help with an example and a spends / writes / read-only tag on every command, one `--runs-dir` | 9aee1f0 |
| 17 | `modes/` is `steering/`; "mode" is reserved for how the target is exercised | 58ace5f |
| 18 | five status words in the README, the vocabulary, package notes and topology headings | d9b935b, 603a07b |
| 19 | `core/types.py` and `modes/interactive.py` split by job; commands register one way; failure routing out of replay | 0fd6f20, 1f52dde, c0e3897, b1b8481 |
| 20 | the composition root imports no steering module; arms-race files through a service; the engine's one exception documented | 75e141e, d29cc34, 9448d0a |
| 21 | credit lines to another project dropped; `architecture.html` banner and neutral wording; framework comparison kept | 3287442, df208ea |
| 22 | `bench check` names its cause; guide's owner arm starts from its parent; broken anchor; `asks --log` pause round; report rows sorted; CONTRIBUTING, SECURITY, CHANGELOG | 3c1bce7, 7a9c945, b3cb540, 94b0ee3, 70c9b71, 3e2b24d |
| Names | the picked renames, library grade: one table, old spellings still read, hashes kept over the old spelling, old commands as deprecated aliases | 7ab1390, then 06d5e8e to fae0bf0 (one commit per name row) |

## Deferred, and why

- **Row 16's features** (`status` and its list mode, `--json`, a "waiting on a person" exit
  code, `status --wait`, idempotency ids, a stronger `halt`), plus resume from a run directory
  and `asks` refusing a path that is not a run directory: these change behaviour. They go to the
  operator-CLI stream.
- **Names row 14** (`steps` to `tool_calls`): hermes, pi and openclaw already report their own
  `tool_calls` fact, so the new no-shadowing rule would refuse every run of those three. The
  stock fact stays `steps`.
- **CODE_OF_CONDUCT**: not added; adopting one is the owner's call.
- **Historical text** (`docs/notes/`, `docs/architecture.html`) keeps the names it was written
  with.
- **Example and test climb ids** (for example `environments-word-reverse`) are unchanged:
  renaming an id moves its run directory.

## Gaps to close next

- **The oldest run format does not resume.** The repository's own `fake-climb` sample predates
  fields added since, so its fingerprint no longer matches. Replay is unaffected. Fixing it means
  a fingerprint that leaves out defaulted fields, which would move every newer run directory's
  fingerprint. Held by a strict expected failure.
- **Auto steering imports interactive steering** (`steering/auto.py` takes `ask_promotion` and
  `promotion_basis` from `steering/interactive/promote`). These belong in a service.
- **The `claude_code` proposer does not use `run_child`**, the shared child-process runner the
  targets now use; its timeout and cleanup are its own.
- **Token counting is written four times**: `count` in the hermes, pi and openclaw usage modules
  and `_count` in hermes's driver, beside `common/usage.py`.
- **The fake benchmark ignores unknown options**; the fake target and proposer now refuse them.
- **Open name picks from the names stage:** whether `interactive` and `auto` commands are
  renamed now that "mode" means axis one; `Selection.base_id` beside `Selection.incumbent_id`;
  an `ArmsRace` prefix on `Leg` and `LegName`; the owner script's `goal:` key; the `Environment`
  type's own `container` field (reads go `case.container.container`); `bench check env-spec`
  hyphenated; and when, if ever, old spellings stop being read.
- **Criterion renames read by id**: a benchmark whose criterion id is exactly `stopped`, or starts
  with `path:`, now reads as `blocked` or `pattern:`. Only the attacks and thread_suite benchmarks
  are known to produce these.
