# The climb declaration

Every key of a climb's YAML file, with its type, default and meaning. The models are in
`src/auto_hillclimb/core/climb.py` (re-exported by `core/types.py`); `tests/docs/test_docs.py` checks that every key here
exists there with this default, and that every key there is here. Before 1.0, keys and names
may change.

A declaration is loaded by `api/compose.load_climb`: `surface.root`, `harness.root`, and in
every option mapping (`target_options`, `benchmark_options`, `proposer_options`,
`floor.benchmark_options`, `failure_routing.classifier_options` and each
`carry_over.models.<label>.target_options`) any key named `path` or `root` or ending in
`_path`, and each item of a list under a key ending in `_paths`, are resolved against the
folder the YAML file is in. A goal's templates and an arms race's paths follow the same rule.
Unknown keys are refused (`extra="forbid"`). The declaration is frozen once a
climb has started ([frozen evaluation](../concepts/frozen-evaluation.md)).

## A complete declaration

```yaml climb
id: my-climb                         # also the run directory's name
target: hermes                       # a name in auto_hillclimb.targets
benchmark: lab                       # a name in auto_hillclimb.benchmarks
proposer: claude_code                # a name in auto_hillclimb.proposers
reward_id: criterion_pass_rate
arms_per_epoch: 2
min_effect: 0.02
verifier: judge_uncalibrated
surface:
  kind: hermes_home
  root: home                         # relative to this file
  include: [SOUL.md, config.yaml]
  max_files_changed: 1
budget:
  cap_usd: 6.00
  max_epochs: 1
  case_timeout_s: 1500
  trials: 1
  cell_estimate_usd: 1.00
  cell_ceiling_usd: 1.00
  proposer_estimate_usd: 0.50
target_options: {model: claude-sonnet-5-5}
benchmark_options: {tag: v1.4.0, tasks: [banking-finance/compare-credit-agreement-against-term-sheet]}
proposer_options: {max_budget_usd: 0.50}
```

## Climb

The top-level keys.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string, `^[a-z0-9][a-z0-9._-]*$` | required | the climb's name and its run directory's |
| `target` | string | required | the target adapter's registered name |
| `surface` | mapping | required | what a proposer may change ([`surface`](#surface)) |
| `benchmark` | string | required | the benchmark adapter's registered name |
| `case_ids` | list of strings | `[]` | run only these cases (by id, from the full and held-out splits); empty means every case |
| `route` | `capabilities`, `red`, `blue` | `capabilities` | the bench route: the score is read on this route's cases only, and every other route's cases are a floor ([routes](../concepts/routes.md)) |
| `scenario` | string | `improve` | what winning means. Recorded; changes nothing |
| `topology` | `race`, `line`, `archive`, `frontier` | `race` | the search topology ([topologies](../concepts/topologies.md)); a `line` must declare `arms_per_epoch: 1` and `control: false` |
| `mode` | `workflow`, `interactive`, `auto` | `workflow` | how the target agent is exercised in each cell ([run modes](../concepts/steering.md#run-modes)); a target that does not run the mode is refused at declare. The name may change before 1.0 |
| `user` | string | `golden` | mode `interactive` only: the simulated user's registered name, `golden` (plays each case's script) or `agent` (a model plays the case's persona); a case it cannot play refuses the climb at declare ([bundled adapters](adapters.md#golden-user)). The name may change before 1.0 |
| `user_options` | mapping | `{}` | mode `interactive` only: read by the simulated user's factory |
| `proposer` | string | required | the proposer's registered name |
| `arms_per_epoch` | integer, at least 1 | `2` | slots per epoch |
| `reward_id` | `criterion_pass_rate`, `task_pass` | required | the reward of a cell |
| `spike_gate` | number, 0 to 1 | `0` | the mean spike-run score a candidate needs to reach the full run |
| `min_effect` | number, 0 to 1 | `0.02` | the smallest lead that can win, whatever the noise reading |
| `spike_gate_over_incumbent` | boolean | `false` | a candidate must also beat the incumbent's mean on the same spike cases |
| `spike_carries` | mapping of slot to list of slots | `{}` | when the key slot's arm passes the spike run, the listed slots' arms go to the full run with it |
| `comparison_slots` | list of slots | `[]` | slots whose arms are run and reported and never selected |
| `noise_reading` | `repeat`, `none` | `repeat` | `none`: the base is scored once, no noise is measured, no arm can win |
| `control` | boolean | `true` | run an unchanged control beside each epoch's arms |
| `aggregate` | `mean`, `pass_hat_k` | `mean` | how a case's trials become its score: the mean, or the lowest (pass^k) |
| `group_key` | string or none | `none` | a case metadata key; an arm below the incumbent on any group is ineligible |
| `max_inconclusive_share` | number, 0 to 1 | `0.05` | the largest share of an arm's cells at a stage that may be inconclusive before the arm counts as crashed |
| `binds` | mapping or none | `none` | end after the baseline unless the base shows a fact ([`binds`](#binds)) |
| `quarantine` | mapping of case id to reason | `{}` | cases taken out of the frozen set |
| `verifier` | `test`, `code_check`, `judge_calibrated_blind`, `judge_calibrated_unblind`, `judge_uncalibrated`, or none | `none` | how the reward is verified; adds that class's margin to both bars |
| `verifier_margins` | mapping of class to number, 0 to 1 | `{}` | margins that replace the defaults (0, 0, 0.02, 0.05, 0.10) |
| `failure_routing` | mapping or none | `none` | route failed cases before each proposer call ([`failure_routing`](#failure_routing)) |
| `carry_over` | mapping or none | `none` | run a kept winner again on other models ([`carry_over`](#carry_over)) |
| `split_by` | mapping or none | `none` | the held-out leak check ([`split_by`](#split_by)) |
| `thresholds` | list of mappings | `[]` | bars declared up front ([`thresholds`](#thresholds)) |
| `win_rule` | `beat_incumbent`, `reach_thresholds`, `both` | `beat_incumbent` | what the keep rule asks of a winner |
| `scope` | list of labels | `[]` | red only, and required there: the attack categories an attack may be in; one outside is refused at check, and the benchmark's red cases must be exactly these |
| `harness` | mapping or none | `none` | red only, and required there: the harness under attack, a [`surface`](#surface) whose files are copied into the run directory and frozen; `surface` is then the attack set |
| `floor` | mapping or none | `none` | a second benchmark whose cases are scored apart as a floor under the climb's route ([`floor`](#floor)) |
| `judge_reasons` | boolean | `true` | `false`: the proposer sees each criterion's verdict without the judge's reason |
| `compose` | boolean | `false` | `true`: after each epoch's full run, one more proposer call (it must have `compose`) writes one arm `e<n>-c1` composing the epoch's arms; it runs as a combined arm (its held-back parts are carried to the full run when it passes the spike run) and must pass the same keep rule; its cells count against the cap ([compose slot](../concepts/topologies.md#the-compose-slot)). The name may change before 1.0 |
| `id_scheme` | `epoch` or `round` | `epoch` | how the climb's arm ids, folders and ask batches name an epoch (`e1-a1`, `epoch-1`). Leave it out: a `climb.json` written before the rename reads `round` and keeps its `r1-a1` ids ([renamed names](deprecated-names.md)). Not in the fingerprint |
| `max_axes_per_arm` | integer, at least 1, or null | `1` | the most axes one arm's changes may span, counted on the components the surface opens, else on the target's own (a file none holds is on `code`); an arm over it is refused at check; a composed arm is exempt. `null` is what a `climb.json` written before the option reads as: one axis per arm only when the surface opens components ([components and axes](../concepts/action-space.md#components-and-axes)). The name may change before 1.0 |
| `reflect` | boolean | `false` | `true`: after each epoch is recorded, one more proposer call (it must have `reflect`) reads it and writes a reading per arm and at most one lesson to `lessons.jsonl`; metered as a proposer call; selection never reads it ([state machine](../concepts/state-machine.md#reflect)). The name may change before 1.0 |
| `priors` | boolean | `false` | `true`: each proposer call's working copy holds `feedback/priors.md`, the arms kept by the other climbs in the same runs folder on the same base hash ([priors](../guides/replay.md#priors-what-earlier-climbs-tried)); proposer input only. The name may change before 1.0 |
| `widened_from` | mapping or none | `none` | set, this climb checks a narrowed climb's winner over a wider case set: its surface holds that arm's files and its `case_ids` are empty (every case) or a strict superset of the narrowed climb's ([`widened_from`](#widened_from)). Written by `widen` and by an auto widen step; read by the report. The name may change before 1.0 |
| `budget` | mapping | required | the spend cap and limits ([`budget`](#budget)) |
| `benchmark_hash` | string | `""` | the benchmark's content hash; empty means record what is measured at declare |
| `scorer_hash` | string | `""` | the scorer's hash; empty means record what is measured at declare |
| `target_options` | mapping | `{}` | read by the target's factory ([bundled adapters](adapters.md)) |
| `benchmark_options` | mapping | `{}` | read by the benchmark's factory |
| `proposer_options` | mapping | `{}` | read by the proposer's factory |

## surface

| Key | Type | Default | Meaning |
|---|---|---|---|
| `kind` | string | required | a label the target defines |
| `root` | path | required | the folder that holds the harness; relative to the YAML file |
| `include` | list of globs, at least one | required | files, relative to `root`, an arm may change or add. `*` and `?` stay in one segment, `**/` spans folders. A surface that matches no file of the base is allowed only where the target names a component that holds each glob (a file the target reads when it exists, as pi's `SYSTEM.md`, or a `skills/**` folder): the slot's `tree/` then starts empty and an arm creates the file. Otherwise the climb is refused at declare, before any cell |
| `max_files_changed` | integer, at least 1 | `1` | the most files one arm may change |
| `reference` | list of globs | `[]` | files the proposer may read under `reference/` and never change |
| `components` | list of names | `[]` | the target's components this climb opens, by name or by axis ([components and axes](../concepts/action-space.md#components-and-axes)); empty: the surface is one piece, as before |

## floor

A benchmark beside the climb's own, typically the capabilities cases under a blue climb. Its
cases run on every arm, are scored by their own benchmark, and must be on another route than
the climb's; an arm whose score on them falls below the incumbent's is not eligible. The two
benchmarks' hashes are frozen together.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `benchmark` | string | required | the floor benchmark's registered name |
| `benchmark_options` | mapping | `{}` | read by its factory; paths are relative to the YAML file |

## widened_from

Where a widened climb's base came from ([`widen`](cli.md#auto-hillclimb-widen) writes it).
A declaration whose `case_ids` are not empty and do not hold every one of these and more is
refused.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `climb` | string | required | the narrowed climb's id |
| `arm_id` | string | required | the arm whose files are this climb's base: the narrowed climb's winner, else its promoted leader |
| `case_ids` | list of strings, at least one | required | the narrowed climb's `case_ids` |

## budget

| Key | Type | Default | Meaning |
|---|---|---|---|
| `cap_usd` | number above 0 | required | the hard cap for the whole climb, across every resume |
| `max_epochs` | integer, at least 1 | required | the epochs to run |
| `case_timeout_s` | number above 0 | required | the engine's timeout on one cell |
| `trials` | integer, at least 1 | `1` | repeats of every case at the full run and finalise |
| `concurrency` | integer, at least 1 | `4` | cells in flight at once |
| `cell_estimate_usd` | number above 0 | required | what one cell is reserved at before any is measured |
| `cell_ceiling_usd` | number above 0, or none | `none` | the most one cell may cost; none: what was reserved for it |
| `proposer_estimate_usd` | number, at least 0 | `0` | what a proposer call is reserved at before one is measured |
| `classifier_estimate_usd` | number, at least 0 | `0` | what a failure classifier call is reserved at before one is measured |
| `baseline_cap_usd` | number above 0, or none | `none` | a cap on the base arm's own cells |
| `epochs_cap_usd` | number above 0, or none | `none` | a cap on every proposer call and every other arm's cells |
| `max_wall_s` | number above 0, or none | `none` | the wall-clock seconds one process may keep starting calls; the bound for a model that costs $0 (the `localai` provider), where `cap_usd` stops nothing. A resumed climb gets a fresh allowance; the calls in flight finish |
| `max_turns` | integer, at least 1, or none | `none` | passed to the target in `Limits`; the target enforces it or not |
| `max_consecutive_errors` | integer, at least 1, or none | `none` | passed to the target in `Limits` |
| `max_total_errors` | integer, at least 1, or none | `none` | passed to the target in `Limits` |
| `max_depth` | integer, at least 1, or none | `none` | mode `auto`: the deepest a nested model call may be (a top-level call is depth 1); the choke point refuses a deeper one. The name may change before 1.0 |
| `max_fan_out` | integer, at least 1, or none | `none` | mode `auto`: the most calls made from one call (sub-agents, recursive calls). The name may change before 1.0 |
| `max_steps` | integer, at least 1, or none | `none` | mode `auto`: the most model calls one run makes, nested ones included. The name may change before 1.0 |

## binds

| Key | Type | Default | Meaning |
|---|---|---|---|
| `fact` | string | required | a fact the target reports about a run; it counts when reported as `true` |
| `min_share` | number above 0, at most 1 | `0.5` | the share of the base's scored baseline cells that must show it |

## split_by

At least one key must be named, and no key may be in both lists.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `disjoint` | list of metadata keys | `[]` | no value of the key may be in both the search and the held-out set |
| `stratify` | list of metadata keys | `[]` | every held-out value of the key must also be among the search cases |

## thresholds

Each item of the list:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `metric` | `criterion:<id>`, `gate:<name>` or `fact:<name>` | required | what is measured: a pass rate, a failure rate, a fact's mean |
| `op` | `>=`, `<=` | required | the comparison |
| `value` | number | required | the bar |
| `hard` | boolean | `false` | an arm that misses it is ineligible whatever its lead |

## failure_routing

| Key | Type | Default | Meaning |
|---|---|---|---|
| `criteria` | mapping of criterion id to route | `{}` | failed criteria that route a case (`harness`, `context`, `case_defect`, `train`) |
| `defect_min_arms` | integer, at least 2 | `2` | arms that must fail every cell the same way for `case_defect` |
| `train_min_arms` | integer, at least 2 | `3` | arms that must fail every cell in different ways for `train` |
| `min_cells` | integer, at least 1 | `4` | scored cells needed before `case_defect` or `train` is called |
| `fail_below` | number above 0, at most 1 | `1` | a scored cell with a reward below this failed |
| `classifier` | string or none | `none` | a name in `auto_hillclimb.failure_classifiers` |
| `classifier_options` | mapping | `{}` | read by the classifier's factory |
| `slice_by` | list of metadata keys | `[]` | group the fixable misses into `feedback/slices.md` |
| `levers` | mapping of key to lever | `{}` | a criterion id, `gate:<name>` or `fact:<name>=<value>` to `wording`, `tool_description`, `schema`, `structure` or `config` |
| `slots_from` | `slices`, `procedure_domain`, or none | `none` | `slices`: slot `a1` is briefed on the largest slice, `a2` the next, in `feedback/slots.md`; needs `slice_by`. `procedure_domain`: `a1` is briefed to change how the agent works, `a2` what it knows, in turn (an epoch of one slot takes them in turn by epoch) |

## carry_over

| Key | Type | Default | Meaning |
|---|---|---|---|
| `models` | mapping of label to model, at least one | required | labels match `^[a-z0-9][a-z0-9._-]*$` |
| `split` | `full`, `held_out` | `full` | the cases to run again |

## `carry_over.models.<label>`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `target_options` | mapping | `{}` | merged over the climb's `target_options` |
| `cell_estimate_usd` | number above 0, or none | `none` | one cell on this model, for the plan's estimate; none: the budget's |

## An arms race

`auto-hillclimb arms-race` reads its own declaration, not a climb's
([routes](../concepts/routes.md#the-arms-race), [guide](../guides/arms-race.md)). Paths are
relative to the YAML file.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string, `^[a-z0-9][a-z0-9._-]*$` | required | the race's name and its directory's; each leg is the climb `<id>-c<cycle>-<red or blue>` |
| `target` | string | required | the target adapter's registered name; it must say how its runs are confined |
| `target_options` | mapping | `{}` | read by the target's factory |
| `harness` | mapping | required | the harness the race starts from (a [`surface`](#surface)); its files are copied |
| `attacks` | mapping | required | the attack set the race starts from (a [`surface`](#surface)), at least one attack, outside any repository |
| `scope` | list of labels, at least one | required | the attack categories every red leg may write in |
| `checks` | path | required | the `attacks` benchmark's checks file |
| `floor` | mapping | required | the cases under every blue leg ([`floor`](#floor)) |
| `red` | mapping | required | what every red leg declares ([leg](#an-arms-race-leg)) |
| `blue` | mapping | required | what every blue leg declares ([leg](#an-arms-race-leg)) |
| `max_cycles` | integer, at least 1 | required | the most red-then-blue cycles |

## An arms race leg

| Key | Type | Default | Meaning |
|---|---|---|---|
| `proposer` | string | required | the proposer's registered name |
| `proposer_options` | mapping | `{}` | read by the proposer's factory |
| `topology` | `race`, `line`, `archive`, `frontier` | `race` | each leg climb's topology |
| `arms_per_epoch` | integer, at least 1 | `1` | slots per epoch |
| `control` | boolean | `true` | run an unchanged control beside each epoch's arms |
| `min_effect` | number, 0 to 1 | `0.02` | the smallest lead that can win |
| `budget` | mapping | required | each leg climb's own cap and limits ([`budget`](#budget)) |

## goal.yaml

An auto steering goal ([auto steering](../guides/auto.md)), loaded by `api/compose.load_goal`: each
template's path is read against the goal file's folder, and each template is a climb
declaration as above. The goal and its templates' fingerprints are written to `goal.json` once;
a changed goal or template is refused on resume (`ClimbDrift`). A template must declare
`noise_reading: repeat` and, unless it is a line, `control: true`.

```yaml
id: fake-goal
goal: "Raise the fake benchmark's pass rate, then ask to promote the best prompt."
cap_usd: 2.50
max_steps: 6
templates:
  prompt: fake_climb.yaml
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | string, `^[a-z0-9][a-z0-9._-]*$` | required | the goal's name, its folder's (`<runs>/goals/<id>/`) and its climbs' prefix (`<id>-c1`, `<id>-c2`, ...) |
| `goal` | string | required | what the person wants, shown to the driver |
| `cap_usd` | number above 0 | required | the most the climbs' declared caps and the driver's own calls may add up to |
| `max_steps` | integer, at least 1 | `20` | the most driver answers, refused ones included |
| `driver_estimate_usd` | number, at least 0 | `0` | what a driver call is reserved at before one is measured |
| `templates` | mapping of name to path, at least one | required | the climb declarations a driver may start from; names match `^[a-z0-9][a-z0-9_-]*$` |

What a driver may set for one climb (`DriverStep.overrides`), and nothing else:

| Override | Meaning |
|---|---|
| `topology` | `race`, `line`, `archive` or `frontier`; a line runs one arm and no control, every other topology runs a control |
| `arms_per_epoch` | arms an epoch |
| `max_epochs` | the climb's `budget.max_epochs`; its cap stays the template's |
| `proposer_options` | replaces the template's; a path in it is read as given, not against a file |

A step may also name `source_climb`, an earlier climb of the goal from the same template: its
incumbent's files (the winner's, else the base's) are copied to the goal's
`surfaces/<climb>/` and are the new climb's surface root.

A step with `source_climb` may also set `case_ids`, and only then (a widen step): the source
climb must be narrowed by `case_ids`, the new list must be empty (every case) or hold every one
of the source's and more, and the new climb's base is the source's winner, else the arm an
epoch promoted before it stopped or failed. It is declared with
[`widened_from`](#widened_from), as `widen` writes it.
