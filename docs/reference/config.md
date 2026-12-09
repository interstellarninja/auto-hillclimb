# The climb declaration

Every key of a climb's YAML file, with its type, default and meaning. The models are in
`src/auto_hillclimb/core/types.py`; `tests/docs/test_docs.py` checks that every key here
exists there with this default, and that every key there is here. Before 1.0, keys and names
may change.

A declaration is loaded by `api/compose.load_climb`: `surface.root`, and in the three option
mappings any key named `path` or ending in `_path`, are resolved against the folder the YAML
file is in. Unknown keys are refused (`extra="forbid"`). The declaration is frozen once a
climb has started ([frozen evaluation](../concepts/frozen-evaluation.md)).

## A complete declaration

```yaml climb
id: my-climb                         # also the run directory's name
target: hermes                       # a name in auto_hillclimb.targets
benchmark: lab                       # a name in auto_hillclimb.benchmarks
proposer: claude_code                # a name in auto_hillclimb.proposers
reward_id: criterion_pass_rate
arms_per_round: 2
min_effect: 0.02
verifier: judge_uncalibrated
surface:
  kind: hermes_home
  root: home                         # relative to this file
  include: [SOUL.md, config.yaml]
  max_files_changed: 1
budget:
  cap_usd: 6.00
  max_rounds: 1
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
| `route` | `capabilities`, `red`, `blue` | `capabilities` | the bench route. Only `capabilities` behaves as designed; `red` and `blue` are recorded and change nothing |
| `scenario` | string | `improve` | what winning means. Recorded; changes nothing |
| `topology` | `race` | `race` | the search topology; only the race is built |
| `proposer` | string | required | the proposer's registered name |
| `arms_per_round` | integer, at least 1 | `2` | slots per round |
| `reward_id` | `criterion_pass_rate`, `task_pass` | required | the reward of a cell |
| `cheap_gate` | number, 0 to 1 | `0` | the mean cheap-stage score a candidate needs to reach the full stage |
| `min_effect` | number, 0 to 1 | `0.02` | the smallest lead that can win, whatever the noise reading |
| `cheap_gate_over_base` | boolean | `false` | a candidate must also beat the incumbent's mean on the same cheap cases |
| `cheap_carries` | mapping of slot to list of slots | `{}` | when the key slot's arm passes the cheap stage, the listed slots' arms go to the full stage with it |
| `comparison_slots` | list of slots | `[]` | slots whose arms are run and reported and never selected |
| `noise_reading` | `repeat`, `none` | `repeat` | `none`: the base is scored once, no noise is measured, no arm can win |
| `control` | boolean | `true` | run an unchanged control beside each round's arms |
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
| `goal` | `beat_base`, `reach_thresholds`, `both` | `beat_base` | what the keep rule asks of a winner |
| `judge_reasons` | boolean | `true` | `false`: the proposer sees each criterion's verdict without the judge's reason |
| `budget` | mapping | required | the spend cap and limits ([`budget`](#budget)) |
| `benchmark_hash` | string | `""` | the benchmark's content hash; empty means record what is measured at declare |
| `scorer_hash` | string | `""` | the scorer's hash; empty means record what is measured at declare |
| `target_options` | mapping | `{}` | read by the target's factory ([bundled adapters](../guides/bundled-adapters.md)) |
| `benchmark_options` | mapping | `{}` | read by the benchmark's factory |
| `proposer_options` | mapping | `{}` | read by the proposer's factory |

## surface

| Key | Type | Default | Meaning |
|---|---|---|---|
| `kind` | string | required | a label the target defines |
| `root` | path | required | the folder that holds the harness; relative to the YAML file |
| `include` | list of globs, at least one | required | files, relative to `root`, an arm may change or add. `*` and `?` stay in one segment, `**/` spans folders |
| `max_files_changed` | integer, at least 1 | `1` | the most files one arm may change |
| `reference` | list of globs | `[]` | files the proposer may read under `reference/` and never change |

## budget

| Key | Type | Default | Meaning |
|---|---|---|---|
| `cap_usd` | number above 0 | required | the hard cap for the whole climb, across every resume |
| `max_rounds` | integer, at least 1 | required | the rounds to run |
| `case_timeout_s` | number above 0 | required | the engine's timeout on one cell |
| `trials` | integer, at least 1 | `1` | repeats of every case at the full stage and finalise |
| `concurrency` | integer, at least 1 | `4` | cells in flight at once |
| `cell_estimate_usd` | number above 0 | required | what one cell is reserved at before any is measured |
| `cell_ceiling_usd` | number above 0, or none | `none` | the most one cell may cost; none: what was reserved for it |
| `proposer_estimate_usd` | number, at least 0 | `0` | what a proposer call is reserved at before one is measured |
| `classifier_estimate_usd` | number, at least 0 | `0` | what a failure classifier call is reserved at before one is measured |
| `baseline_cap_usd` | number above 0, or none | `none` | a cap on the base arm's own cells |
| `rounds_cap_usd` | number above 0, or none | `none` | a cap on every proposer call and every other arm's cells |
| `max_turns` | integer, at least 1, or none | `none` | passed to the target in `Limits`; the target enforces it or not |
| `max_consecutive_errors` | integer, at least 1, or none | `none` | passed to the target in `Limits` |
| `max_total_errors` | integer, at least 1, or none | `none` | passed to the target in `Limits` |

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
| `slots_from` | `slices` or none | `none` | `slices`: slot `a1` is briefed on the largest slice, `a2` the next, in `feedback/slots.md`; needs `slice_by` |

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
