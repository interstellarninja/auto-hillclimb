# Self-improvement session 3: one decision, its episodes, a grouped held-out set, bars set up front

9 December 2026. The owner's theme: make the loop useful while someone builds a new workflow
node or a new agent capability. A node is climbed as one decision: what it receives, what it
must return, and the rule that says whether it was right. The cases are episodes built from the
system's own records, the held-out set is cut by group before anything runs, and the bars a
winner must clear are declared with the climb. Spend: USD 0.37 of a USD 6 cap, on one live
proof; everything else ran on scripted targets or by replaying saved ledgers.

## What was built

| Item | Commit | Status |
|---|---|---|
| Held-out splits by group, with a leak check at declare (`split_by`) | d14604f | built |
| Episodes: the trace importer's case shape with field roles, and a benchmark that scores it by code (`episodes`) | a6feb10 | built |
| Thresholds declared up front, a hard bar, and a goal (`thresholds`, `goal`); `replay --declare` | 646fb81 | built |
| Failure slices with levers in the proposer's working copy (`slice_by`, `levers`) | 6c39868 | built |
| Priors: what earlier climbs tried, kept and lost (`priors`) | f4fe801 | built (read-only index) |
| One decision climbed end to end at no spend | 560cd46 | proof |

Every name below is PROPOSED.

### Episodes and the decision (`episodes`)

`import-traces` lines may now carry the roles an episode needs. Each is optional and copied into
the metadata only when given, so the hash of a set imported before is unchanged:

    target        the fields a correct answer has
    outcome_kind  measured | derived | override   (a derived line needs a target, no outcome)
    provenance    recorded | synthetic | override (a synthetic line is never held out)
    split         full | held_out

The `episodes` benchmark reads that set. Each declared rule is a criterion (`success`) or a
hard gate (`gates`): `{id, match: <field>}` (the JSON answer has the target's value) or
`{id, fact: <name>}` (the target reported the fact true). With `held_out_share` it cuts the set
again by whole groups of the climb's `split_by`. The decision is then declared in one place:
the case's prompt and context, the target, and the rules.

### Grouped held-out splits (`split_by`)

`split_by: {disjoint: [...], stratify: [...]}`. A disjoint key (an entity, a tenant, a period)
may not have a value on both sides; a stratified key (a failure family) must have every
held-out value among the search cases. A synthetic held-out case is refused whether or not
`split_by` is declared. The check runs before the climb is declared, so a leak costs nothing
and writes nothing. `assign_splits` cuts by whole groups with a seeded hash.

### Thresholds and the goal (`thresholds`, `goal`)

A threshold reads an arm's scored cells: `criterion:<id>` (pass rate), `gate:<name>` (failure
rate), `fact:<name>` (mean). A hard one makes an arm ineligible whatever its lead. `goal`:

    beat_base         today's rule (default); hard thresholds still apply
    both              beat the base beyond the noise, and reach every threshold
    reach_thresholds  the best arm that reaches every bar the base misses, not below the base
                      by more than the noise reading

The held-out set confirms a winner under the same goal; the engine and replay share that rule
(`core.thresholds.held_out_verdict`). `replay --declare FILE` reads a recorded climb as if it
had declared thresholds and a goal, for the current rule only.

A per-case hard gate already refuses an arm with one unsafe cell. A threshold is how an unsafe
*rate* is declared, and it is read on a fact or a criterion, not on a gate.

### Failure slices (`failure_routing.slice_by`, `failure_routing.levers`)

The cases routed to `harness` are grouped by each `slice_by` key before every proposer call,
largest share of the misses first, into `feedback/slices.md` in the working copy. `levers`
maps a criterion to `wording`, `tool_description`, `schema`, `structure` or `config`; each
routed case names the levers of its failed criteria. Selection is unchanged.

### Priors (`priors`)

`auto-hillclimb priors <runs_root> [--out FILE]`: one section per recorded climb, with its case
set, terminal and winner, the arms a round kept and the candidates it did not, each with the
change its proposer described. A climb hands it to its proposer as reference material.

## Proofs, against the verdicts written before running

| Proof | Expected | Result |
|---|---|---|
| P0, a scripted ticket-triage decision | a held-out customer seen in the search refuses the climb; a synthetic held-out ticket is refused at import; without a bar the arm with one unsafe routing wins, with a hard unsafe rate the safe arm wins; slices name the planted family | as expected |
| P1, replay of a recorded rules climb on the private reference harness | its held-out set passes the leak check (entity disjoint, rule stratified); thresholds and goal `both` change no verdict; slices name the two harness-routed cases | as expected |
| P2, a workflow node on a scripted model, episodes built from an ontology fixture with no model | 42 episodes, 3 rows of another tenant isolated; 30 search / 12 held-out by borrower; the arm with the higher mean that contradicts a verdict is ineligible on the hard bar, the other wins and the held-out set confirms it; slices name the planted family | as expected |
| P3, the same node live, lean (1 trial, 1 round) | the base passes nearly everything, so no arm can lead | as expected: base 42 of 42, no winner, USD 0.37 |

## Gaps to close next

- Fixed after the owner's pick: `levers` also takes a `fact:<name>=<value>` key (PROPOSED), the lever of a failure mode a failed run's fact names; when one matches it replaces the criterion's lever.
- Levers are keyed by criterion. When the failure mode lives in a fact's value (which gate rule
  a sentence broke), every slice names the same lever. A lever map keyed by a fact's value
  would name the lever per mode.
- Slices tell nothing new when a family has one case; they pay from a few cases per family.
- A climb whose point is closing misses should declare that the base shows misses before any
  round. `binds` reads a fact being true; a share of failures would need a fact for it. The
  live proof spent USD 0.17 on rounds that could not differ.
- Deferred: mixture weights (until a set passes about a hundred episodes or a family has fewer
  than three), proposer-written synthetic cases (a leakage path; a person-reviewed step between
  climbs instead), and a typed Deployment and Override record (no data yet).
