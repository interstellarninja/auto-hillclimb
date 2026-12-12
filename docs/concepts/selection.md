# Selection: the keep rule

An arm is kept only when it is eligible, leads the incumbent by more than the noise reading
and by at least the minimum effect (each raised by the verifier's margin), and then beats
the base on the held-out set. This page states that rule as formulas, with the code that
holds each part, and works two examples with numbers.

The rule lives in `strategies/keep.py` (`KeepRule.select`, which every topology applies),
`core/aggregate.py`,
`core/thresholds.py` and `engine/machine.py` (`_confirmed`). Replay uses the same functions
([replaying a climb](../guides/replay.md)). Terms are in the [vocabulary](vocabulary.md).
The rule is the same in every topology: an archive or a frontier may propose an epoch's arms
from another parent, and they are still compared with the incumbent
([parent and incumbent](topologies.md#parent-and-incumbent)).

## Notation

| Symbol | Meaning | In the code |
|---|---|---|
| $`a`$ | an arm at the full run of an epoch | `Attempt` |
| $`p`$ | the epoch's incumbent (the base in epoch 1, then each kept winner) | `Pool.incumbent_id` |
| $`r_{a,c,t}`$ | the reward of arm $`a`$ on case $`c`$, trial $`t`$, in $`[0,1]`$ | `CaseResult.reward` |
| $`T_{a,c}`$ | the trials of case $`c`$ that have a reward (scored cells) | |
| $`C_a`$ | the cases with at least one rewarded cell | `case_scores` keys |
| $`\nu`$ | the noise reading | `ClimbState.noise_reading` |
| $`\varepsilon`$ | the minimum effect | `Climb.min_effect` (default 0.02) |
| $`m`$ | the verifier margin | `Climb.verifier_margin()` |

## Scores

**Case score.** With `aggregate: mean` (the default) a case scores the mean of its trials;
with `aggregate: pass_hat_k` it scores the lowest:

```math
s_a(c) =
\begin{cases}
\dfrac{1}{|T_{a,c}|} \displaystyle\sum_{t \in T_{a,c}} r_{a,c,t} & \text{mean} \\[1.2em]
\displaystyle\min_{t \in T_{a,c}} r_{a,c,t} & \text{pass}^k
\end{cases}
```

**Arm score.** The mean of the case scores:

```math
S_a = \frac{1}{|C_a|} \sum_{c \in C_a} s_a(c)
```

**pass^k.** With pass-or-fail rewards and $`k`$ trials, $`\min_t r_{a,c,t} = 1`$ only when
every trial passed, so $`S_a`$ is the share of cases the arm gets right every time: pass^k.
The report prints it beside the **single-run rate**, the mean over every rewarded cell (pass@1
with pass-or-fail rewards). A case with trials `[1, 1, 0]` scores 0.667 under `mean` and 0
under `pass_hat_k`.

The spike gate, the noise reading and the lead are all read on $`S`$ as the climb aggregates
it. A cell with no reward (crashed, timed out, inconclusive) is left out of $`T_{a,c}`$.

## The noise reading

The base arm is scored twice (`base` and `base-repeat`) on the same cases and trials. The
noise reading is the mean, over the cases both scored, of how far their case scores differ:

```math
\nu = \frac{1}{|C_{\text{base}} \cap C_{\text{repeat}}|}
      \sum_{c \,\in\, C_{\text{base}} \cap C_{\text{repeat}}}
      \bigl|\, s_{\text{base}}(c) - s_{\text{repeat}}(c) \,\bigr|
```

With pass-or-fail case scores it is the share of cases that flipped. It is read case by case
on purpose: two runs can have equal means while cases flip in both directions, and the
difference of the means would then read zero where the runs disagree. On the same cases,
$`\nu \ge |S_{\text{base}} - S_{\text{repeat}}|`$.

The noise reading is taken once, at the baseline, on the base arm. Later epochs compare
against a new incumbent with the same $`\nu`$. An epoch whose incumbent is not the base says so
in its reason (`Selection.noise_measured_on`), and, when the epoch ran a control, gives the
control against the incumbent case by case beside it (`Selection.incumbent_noise`): the
incumbent's own reading from a rerun the epoch paid for anyway. Selection does not read it;
using it, or re-measuring the incumbent with a repeat of its own, would change the keep rule,
and waits until replays show which climbs it would change.

With `noise_reading: none` the base is scored once, $`\nu`$ is not measured, and **no arm can
be selected**: a lead cannot be told from noise.

## The verifier margin

A climb may declare how its reward is verified (`verifier`). A weaker verifier can be pleased
by an arm without the task being done better, so its class adds a margin $`m`$ to both bars:

| `verifier` | default margin |
|---|---|
| `test` | 0.00 |
| `code_check` | 0.00 |
| `judge_calibrated_blind` | 0.02 |
| `judge_calibrated_unblind` | 0.05 |
| `judge_uncalibrated` | 0.10 |
| not declared | 0 (no margin) |

`verifier_margins` replaces a class's default. `replay --verifier CLASS` reads a climb that
declared none as if it had.

## Eligibility

A candidate $`a`$ is eligible when all of these hold, else its standing carries a note
saying which failed first:

1. its attempt at the full run is `scored`: no cell crashed or timed out, and no more than
   `max_inconclusive_share` of its cells are inconclusive (below);
2. no scored cell failed a hard gate;
3. with `group_key` set, no group scores below the incumbent's on that group:
   $`\forall g:\; S^{g}_{a} \ge S^{g}_{p}`$, where $`S^{g}`$ is the arm score over the cases of
   group $`g`$ (the groups both arms have);
4. every **hard** threshold is met on its scored cells.

A control is never a contender, and neither is an arm in a `comparison_slots` slot: both are
scored and listed and can never win.

## The keep rule

In plain language, the keep rule is **the bar** an arm must clear to become the next harness.
For `win_rule: beat_incumbent` (the default) and `win_rule: both`, with $`\Delta_a = S_a - S_p`$:

```math
\operatorname{kept}(a) \iff
\operatorname{eligible}(a)
\;\wedge\; \Delta_a > \nu + m
\;\wedge\; \Delta_a \ge \varepsilon + m
\;\wedge\; \bigl(\text{win rule} = \text{both} \Rightarrow \text{every threshold met}\bigr)
```

The epoch's winner is the kept arm with the largest lead; ties go to the cheaper arm (its
cells' cost at the stage), then to the lower id. No kept arm: no winner, and the incumbent
stays. Comparisons carry a tolerance of $`10^{-9}`$.

For `win_rule: reach_thresholds` the rule is different. If the incumbent already meets every
threshold, no arm is selected. Otherwise:

```math
\operatorname{kept}(a) \iff
\operatorname{eligible}(a)
\;\wedge\; \text{every threshold met}
\;\wedge\; \Delta_a \ge -(\nu + m)
```

and the winner is the kept arm with the highest $`S_a`$ (then the cheaper, then the lower
id): the best arm that reaches every bar without falling below the incumbent by more than the
noise.

The report's intervals (a Wilson interval on the criterion pass rate, a bootstrap interval
over cases, an exact McNemar p on paired criteria) are shown beside each standing. They do
not take part in the decision.

## Thresholds

A threshold (`thresholds`) is declared before the climb and read on an arm's scored cells:

| `metric` | measured as |
|---|---|
| `criterion:<id>` | the share of the criterion's verdicts that are `pass` |
| `gate:<name>` | the share of cells carrying the gate that **failed** it: an unsafe rate |
| `fact:<name>` | the mean of a number or yes-or-no fact the target reports |

`op` is `>=` or `<=`. A metric no scored cell carries is not measured, and its threshold is
not met. A `hard` threshold makes an arm ineligible whatever the goal; the others matter only
to `win_rule: both` and `win_rule: reach_thresholds`.

A per-cell hard gate refuses an arm on one failing cell. A threshold is how a *rate* is
declared: an unsafe rate of at most 5% is `{metric: "fact:unsafe", op: "<=", value: 0.05,
hard: true}`.

## The held-out confirmation

This step is **confirm** in the docs; its state is `finalise`. An epoch's winner is promoted in
the loop, the last one is confirmed here, and a person then decides its release.

When the climb scores no held-out case (the benchmark has none, or the climb's `case_ids`
keep none of them), the last kept winner ends the climb `reported` with that winner named and
the reason "a winner cleared the noise reading; unconfirmed: no held-out cases": `release`
refuses it (exit 5, "not confirmed on a held-out set"). Declare held-out cases, and keep one in
`case_ids`, for any climb whose winner may be released. A run directory that ended so before
this reason existed keeps "a winner cleared the noise reading"; replay's current rule reads it
as unconfirmed.

When the benchmark has held-out cases, the base and the last kept winner $`w`$ are scored on
them once, at finalise. With $`H_a`$ the arm's score there:

```math
\operatorname{confirmed}(w) \iff
\bigl(\text{win rule} \ne \text{reach thresholds} \Rightarrow H_w > H_{\text{base}}\bigr)
\;\wedge\; \text{the thresholds hold on } w\text{'s held-out cells}
```

"The thresholds" are the hard ones for `beat_incumbent` and all of them otherwise. Both arms'
held-out attempts must be `scored`. A winner the held-out rule does not confirm ends the climb
`reported` with no winner, and the reason gives both scores. The held-out rule compares with the **base**, not
with the incumbent of the last epoch: a chain of small wins has to add up to a win over
where the climb started.

A composed arm ([compose slot](topologies.md#the-compose-slot)) is selected by the same rule
beside the epoch's other arms. Its composer read the search cells the epoch is selected on,
so the held-out confirmation is what guards a composed winner against a lead those cells
alone produced.

## Inconclusive cells

A cell is `inconclusive` when its run ended and its scoring raised (a judge with no verdict,
or a usage row the meter cannot price). It has no reward and does not count in
$`S_a`$. An arm's status at a stage, with $`n`$ cells of which $`u`$ are inconclusive:

```
timeout    if any cell timed out
crashed    else if any cell crashed
crashed    else if u > max_inconclusive_share × n
scored     otherwise; the reason lists the inconclusive cells
```

With the default share 0.05 and 27 cells, one inconclusive cell is allowed
($`1 \le 1.35`$) and two are not.

## Worked example 1: a lead inside the noise

The numbers of a recorded climb, replayed: 9 cases, 3 trials each, pass-or-fail task rewards,
`aggregate: pass_hat_k`, a judge calibrated on labels written with the cases
(`verifier: judge_calibrated_unblind`, $`m = 0.05`$), default $`\varepsilon = 0.02`$.

| | cases passed on every trial | $`S`$ |
|---|---|---|
| base | 8 of 9 (fails one case) | 0.8889 |
| base-repeat | 8 of 9 (fails a different case) | 0.8889 |
| candidate | 9 of 9 | 1.0000 |

- Difference of the means: $`|0.8889 - 0.8889| = 0`$. A rule built on it reads no noise.
- Case by case: those two cases differ by 1, the other seven by 0, so
  $`\nu = 2/9 = 0.2222`$.
- Lead: $`\Delta = 1.0000 - 0.8889 = 0.1111`$.
- Bars: $`\nu + m = 0.2722`$ and $`\varepsilon + m = 0.07`$.
- $`0.1111 > 0.2722`$ is false: **not kept**. The epoch has no winner.

Under the old rule (noise as the difference of means, no margin) the same arm was kept, and
the held-out set then scored it 0.75 against the base's 0.75: it would not have been
confirmed either. One case in nine is inside what two runs of the unchanged harness disagree
on.

## Worked example 2: the fake climb

Run `auto-hillclimb run examples/fake_climb.yaml` ([first climb](../guides/first-climb.md)).
Rewards are `criterion_pass_rate`, 3 search cases, 2 trials, `aggregate: mean`, no
verifier declared ($`m = 0`$).

| arm | $`S`$ | $`\Delta`$ vs incumbent | bars $`\nu + m`$, $`\varepsilon + m`$ | kept |
|---|---|---|---|---|
| base | 0.1111 | | | |
| base-repeat | 0.1111 | $`\nu = 0`$ | | |
| e1-a1 (cite sources) | 0.5000 | +0.3889 | 0, 0.02 | yes, epoch 1 winner |
| e1-a2 (be concise) | 0.3333 | +0.2222 | 0, 0.02 | clears the bars; e1-a1 leads by more |
| e2-a1 (show steps) | 0.7778 | +0.2778 against e1-a1 | 0, 0.02 | yes, epoch 2 winner |

At finalise, e2-a1 scores 1.0 on the held-out case against the base's 0.0: confirmed. Read
as if the reward were judged by an uncalibrated judge (`replay runs/fake-climb --verifier
judge_uncalibrated`), the bars become 0.10 and 0.12; both leads still clear them and the
verdict does not change.

## Where each part is enforced

| Part | Code | Test |
|---|---|---|
| case scores, pass^k, noise | `core/aggregate.py` | `tests/core/test_aggregate.py` |
| eligibility, keep rule, ties, win rules | `strategies/keep.py` | `tests/strategies/test_race.py` |
| thresholds, held-out rule | `core/thresholds.py` | `tests/core/test_thresholds.py` |
| inconclusive share | `core/aggregate.cells_status` | `tests/engine/test_machine.py` |
| verifier margins | `core/climb.py` (`DEFAULT_VERIFIER_MARGINS`) | `tests/strategies/test_race.py` |
