# Renamed and deprecated names

Before 1.0, names may change. When a stored name changes, files written with the old name
still load: a run directory, a declaration, a case file, a goal, an arms race and a trace
written before the rename read, replay to the same verdict and resume. New files are written
with the new name. An old command name or flag still runs and prints one line naming the new one.
The table in code is `core/legacy.py`; `tests/docs` holds this page to it.

## Renamed

| Old | New | Where | Old name still read |
|---|---|---|---|
| `auto_hillclimb.modes` | `auto_hillclimb.steering` | Python package (who steers the climb) | no: a module path, nothing stores it |
| `noise_floor` | `noise_reading` | `ClimbState`, `Selection` (`state.json`), `ProposerBrief` | yes |
| `noise_floor` | `noise_reading` | the `noise` event's detail (`events.jsonl`) | old lines are kept as written; nothing reads the key |
| `$noise_floor` | `$noise_reading` | a `claude_code` proposer brief (`prompt_path`) | yes: both are filled in |
| `base_id` | `incumbent_id` | `ClimbState` (`state.json`) and `Pool`: it holds the incumbent | yes |
| `base_id` | `prior_incumbent_id` | `Selection` (`state.json`): the incumbent the epoch's arms were compared with; `incumbent_id` is the one after the epoch | yes |
| `cheap_gate_over_base` | `spike_gate_over_incumbent` | `Climb` (renamed twice: `cheap_gate_over_incumbent` in between) | yes; the fingerprint is taken over the first name |
| `beat_base` | `beat_incumbent` | the value of `Climb.win_rule` (once `goal`) | yes; the fingerprint is taken over the old value |
| `goal` | `win_rule` | `Climb` (the keep rule's), and `replay --declare` | yes; the fingerprint is taken over the old name |
| `Goal` | `WinRule` | the keep rule's type in `core/climb.py` | no: a Python name |
| `OwnerGoal` | `OwnerEndState` | the simulated owner's hidden end state, `core/decisions.py` | no: a Python name; the owner script's key stays `goal` |
| `from_climb` | `source_climb` | `DriverStep` (a driver's script, `drive.jsonl`) and `ClimbSummary` | yes |
| `gate` | `hold` | auto steering's person-only decisions: `DriverStep.kind` and `DriverStep.gate` (a driver's script, `drive.jsonl`), `Ask.kind` (`asks.jsonl`), `OwnerRule.kind` (an owner script), `HoldSummary` | yes; a hold ask's hash is still taken over the word `gate`, and an ask written as `gate-<step>` keeps its id |
| `GateName` | `HoldName` | `core/auto.py` | no: a Python name |
| `GateAnswer` | `HoldAnswer` | `core/auto.py` | no: a Python name |
| `route` | `triage` | the command: failure routing over a recorded climb | yes: the old name runs and prints the new one |
| `promotion` | `release-check` | the command: the release check (renamed twice: `promotion-check` in between) | yes: the old name runs and prints the new one |
| `race.jsonl` | `legs.jsonl` | an arms race directory: one record per finished leg | yes: a race directory that has `race.jsonl` goes on using it |
| `RaceEnd` | `ArmsRaceEnd` | `core/arms_race.py` (the race's `end.json`) | no: a Python name |
| `RaceEndKind` | `ArmsRaceEndKind` | `core/arms_race.py` | no: a Python name |
| `LegRecord` | `ArmsRaceLegRecord` | `core/arms_race.py` | no: a Python name |
| `target` | `expected` | a case's expected answer: a thread case (`ThreadCase`), a trace line (`TraceLine`), an imported case's metadata | yes; a trace set's hash is taken over the old name |
| `provenance` | `origin` | where an episode came from: a trace line, an imported case's metadata (`ORIGIN_KEY`) | yes; a trace set's hash is taken over the old name |
| `PROVENANCE_KEY` | `ORIGIN_KEY` | `core/climb.py` | no: a Python name |
| `path:` | `pattern:` | a thread-suite criterion id (`pattern:<fact>`), in cells, `criterion:` thresholds and `failure_routing` keys | yes; the fingerprint is taken over the old prefix |
| `environments` | `env_spec` | the benchmark's name (`benchmark:` of a climb or a floor; its entry point); the `verifiers` extra keeps its name | yes; the fingerprint is taken over the old name |
| `bench check environments` | `bench check env-spec` | the command | yes: the old name runs and prints the new one |
| `EnvironmentsBenchmark` | `EnvSpecBenchmark` | `adapters/benchmarks/env_spec` | no: a Python name |
| `auto_hillclimb.adapters.benchmarks.environments` | `auto_hillclimb.adapters.benchmarks.env_spec` | the benchmark's package | no: a module path |
| `environment` | `container` | `CaseInput`: the container a benchmark staged a case in | yes: a benchmark may still pass `environment=`, and a target may still read `case.environment` |
| `pass_at` | `solved_at` | the `env_spec` benchmark's option (`benchmark_options`) | yes; the fingerprint is taken over the old name |
| `stopped` | `done` | how a goal ended when its driver stopped (`GoalEndKind`, a goal's `end.json`) and that step's verdict (`StepStatus`, `drive.jsonl`); `stopped` keeps meaning the spend cap for a climb | yes |
| `stopped` | `blocked` | the attacks benchmark's criterion on the blue route, in cells, thresholds and failure-routing keys | yes |
| `STOPPED_CRITERION` | `BLOCKED_CRITERION` | `adapters/benchmarks/attacks.py` | no: a Python name |
| `budget_usd` | `cap_usd` | an auto goal (`goal.yaml`, `goal.json`) and what its driver is shown (`DriverView`): the same concept a climb calls `budget.cap_usd` | yes |
| `admitted.jsonl` | `admissions.jsonl` | a run directory: when each queued message took effect | yes: a run directory that has `admitted.jsonl` goes on using it |
| `clears` | `cleared` | `LateOutcome` (`outcomes.jsonl`); the `outcome --clears` flag keeps its name | yes |
| `scripted user` | `case user` | the thread case's stand-in for the person (documentation; the types `UserScript` and `ScriptedUser` keep their names) | no: a word in the docs |
| `scripted proposer` | `fake proposer` | the `fake` proposer (documentation) | no: a word in the docs |
| `round` | `epoch` | the epoch's number in every record that carries it: `Attempt` and `LedgerRow` (`ledger.jsonl`), `Selection`, `ProposalRecord`, `CompositionRecord`, `ClassificationRecord`, `QueueEntry` (`state.json`), `ProposerBrief`, `ReflectBrief`, `LessonRecord` (`lessons.jsonl`), `Admission` (`admissions.jsonl`), `HandIn` (`handed-in.json`), `OwnerView` | yes |
| `round` | `epoch` | an event's detail (`events.jsonl`) | yes: `events` reads an old line with the new key |
| `rounds_cut` | `epochs_cut` | the event `run --last-epoch` writes | yes |
| `last_round` | `last_epoch` | that event's detail | yes |
| `max_rounds` | `max_epochs` | `Budget` (`budget:` of a climb or an arms race leg); a driver's `overrides`. The `fake_graph` target's `loop` node keeps `max_rounds`: those are its evaluator's rounds | yes; the fingerprint is taken over the old name |
| `rounds_cap_usd` | `epochs_cap_usd` | `Budget`: the cap on the epochs phase | yes; the fingerprint is taken over the old name |
| `arms_per_round` | `arms_per_epoch` | `Climb`, an arms race `Leg`, a driver's `overrides` | yes; the fingerprint is taken over the old name |
| `rounds` | `epochs` | the `fake` proposer's option (`proposer_options`): its scripted arms, one list per epoch | yes; the fingerprint is taken over the old name |
| `$round` | `$epoch` | a `claude_code` proposer brief (`prompt_path`) | yes: both are filled in |
| `last_round` | `last_epoch` | `Message.directive` (`messages.jsonl`) | yes |
| `last-round` | `last-epoch` | the `tell` directive: `tell <run> "last-epoch 2"` | yes: `last-round N` is still read |
| `--last-round` | `--last-epoch` | the flag of `run`, `interactive` and `redirect` | yes: the old flag still works and prints the new one |
| `round` | `epoch` | `status --json` (`ClimbStatus`) | no: an output key, written with the new name |
| `max_rounds` | `max_epochs` | `status --json` (`ClimbStatus`), `asks --json` on a goal (`TemplateSummary`) | no: an output key |
| `arms_per_round` | `arms_per_epoch` | `TemplateSummary` | no: an output key |
| `RoundPlan` | `EpochPlan` | `core/records.py` | no: a Python name |
| `RoundVerdict` | `EpochVerdict` | `steering/replay.py` | no: a Python name |
| `RoundRouting` | `EpochRouting` | `services/routing.py` | no: a Python name |
| `round` | `epoch` | the word: one pass of propose, check, build, spike run, full run, select and promote, in the docs and the CLI's text. Arm ids are `e<n>-…` and folders and ask batches `epoch-<n>` in a climb declared since; a run directory declared before keeps `r<n>-…` and `round-<n>` (its `climb.json` reads `id_scheme: round`) | no: a word |
| `cheap_gate_over_incumbent` | `spike_gate_over_incumbent` | `Climb` | yes; the fingerprint is taken over the first name, `cheap_gate_over_base` |
| `cheap_gate` | `spike_gate` | `Climb`: the mean spike-run reward an arm needs to reach the full run | yes; the fingerprint is taken over the old name |
| `cheap_carries` | `spike_carries` | `Climb` | yes; the fingerprint is taken over the old name |
| `cheap` | `spike` | a case's `split`: a case file (`fake` and thread-suite cases), `Case`, a cell (`CaseResult`, `cases.jsonl`); the `split` a benchmark's `cases` is asked for | yes: a case file that says `cheap` loads unchanged, and its benchmark hash, taken over the file's bytes, does not move |
| `cheap` | `spike` | the `stage` of an attempt and a ledger row (`ledger.jsonl`) | yes |
| `cheap` | `spike` | the event the spike run writes (`events.jsonl`) | yes |
| `cheap_carried` | `spike_carried` | the event of an arm carried to the full run | yes |
| `cheap_stage` | `spike_stage` | the `terminal_bench` benchmark's option (`benchmark_options`) | yes; the fingerprint is taken over the old name |
| `cheap stage` | `spike run` | the word: each arm once on the small case set; losers are cut | no: a word |
| `full stage` | `full run` | the word: every surviving arm on every search case, beside a control (the stage's value stays `full`) | no: a word |
| `promotion-check` | `release-check` | the command: whether a climb's winner may be released | yes: the old name runs and prints the new one |
| `approve` | `release` | the command: the winner's patch once a person approved the release ask (the answer `approve` keeps its name) | yes: the old name runs and prints the new one |
| `promote` | `release` | `Ask.kind` (`asks.jsonl`), `OwnerRule.kind` (an owner script); the ask's batch | yes; the ask's hash is still taken over the word `promote`, and an ask asked as `promote.<arm>.<hash>` keeps its id and its answer |
| `promotion` | `release` | a run directory's folder of the released patch (`<arm>.patch`, `<arm>.json`) | yes: a run directory that has `promotion/` goes on using it |
| `promotion_patch` | `release_patch` | the event `release` writes with the patch | yes |
| `promotion` | `release` | auto steering's hold (`DriverStep.hold`, `HoldSummary`, a driver's script, `drive.jsonl`) | yes |
| `PromotionCheck` | `ReleaseCheck` | `services/release.py` | no: a Python name |
| `Approval` | `ReleaseOutcome` | `steering/interactive/release.py` | no: a Python name |
| `auto_hillclimb.services.promotion` | `auto_hillclimb.services.release` | the release check's module | no: a module path |
| `auto_hillclimb.steering.interactive.promote` | `auto_hillclimb.steering.interactive.release` | the release and redirect of interactive steering | no: a module path |
| `promotion` | `release` | the word: the person-only step after a climb. `promote` now names the step in the loop where an epoch's winner becomes the next harness (the `promote` event, in `record`) | no: a word |
