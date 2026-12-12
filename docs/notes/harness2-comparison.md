# Harness² vs auto-hillclimb: what to port

10 December 2026. Read-only comparison. Harness² at commit 6868817 (shallow clone) plus the
paper (arXiv 2610.14224v1, read in full from the PDF). auto-hillclimb at `integrate/release`
2258b3e. Paths: `h2:` is the Harness² repo root, `ahc:` is the auto-hillclimb worktree root
(`ahc:src/...` for code). Every new name below is PROPOSED.

**Owner's picks (10 Dec 2026):** port candidates 1 to 5 (priors in the working copy, procedure and
domain slots, the `reflect` state with `lessons.jsonl`, a compose slot, the grader-content tripwire)
go into the axes stream, beside typed components: a harness is a set of components, each of one
*axis* (its kind), one axis per arm by default, carried memory only inside an episode. "Axis"
means a component's kind only.

## 1. Verdict

- Same object (the files around a frozen model), different place in the stack. Harness² is a
  **test-time, label-free, per-task** improver: for each arriving task it edits the harness,
  re-runs the *same* task, and ships one deliverable; a benchmark score is never read in the
  loop. auto-hillclimb is a **pre-deployment, label-backed, per-benchmark** selector: it races
  arms on a frozen scored case set and keeps a change only past noise, effect, margin and a
  held-out check.
- So they are complementary, not rivals. Harness² is strong where we are thin (the proposer
  side: scoped proposals, a compose step, a persistent lessons store fed back to the
  proposer); we are strong where it is thin (the decision side: statistics, spend, ledger,
  held-out, freeze, steering).
- The cheapest wins are on the proposer side and change no selection rule: feed priors and
  lessons into the working copy, scope the slots, and add a compose slot that still has to
  pass the keep rule.

## 2. Harness² as built

### The loop

```
stream of tasks q1..qN (per domain, order fixed by seed)          h2:harness2/core/schedule.py:130
  │
  ▼ task q_t                                                      run_task  schedule.py:619
  roll k base executions of H0 ("base1..k")                       schedule.py:673-680
  │
  ├── parallel ("agg"), recursion.py:354 ──────────────────────────────────────────────┐
  │   PROPOSE  2k editor sessions: inv1..k (procedure), dom1..k (domain)   :379-398   │
  │            each reads base rollouts + library, edits context/harness/              │
  │            invalid tree -> one retry with validator text -> else fall back :187-262│
  │   PROBE    roll each of the 2k candidate trees once on the same task  :403-413    │
  │   COMPOSE  k composer sessions, each sees base + all 2k (tree, rollout,           │
  │            notes) and writes agg_j                                    :415-440    │
  │   roll agg1..k once each                                              :446-456    │
  ├── sequential ("seq"), recursion.py:463: k rounds of {inv_t, dom_t, probe, c_t},    │
  │   history carried forward                                                         │
  └───────────────────────────────────────────────────────────────────────────────────┘
  │
  SELECT   k=1: deliver the single final, no session            selection.py:360
           k>1: blind selector session over anonymised finals   selection.py:268
  REFLECT  experience session over the whole task record         selection.py:402, :454
           -> <edits> rows (helped|hurt|no observed effect|confounded) + one
              <experience> {cue, lesson, evidence, confidence} or NO_ENTRY
  UPDATE   library.add(adopted tree + EXPERIENCE.md), INDEX.md   schedule.py:608, library.py:106
  │
  ▼ next task starts again from H0; only the library carries over
  (score: a separate `harness2-judge` pass after the run)       h2:harness2/cli/judge.py:130
```

Budget identity per task and mode: R = 4k rollouts, P = 3k improver sessions
(`h2:harness2/core/ledger.py:26-33`), asserted at the end of each mode (`ledger.py:89`,
`recursion.py:459`, `:576`). Selector and reflector sessions are outside the identity.

### Core types

| Type | Holds | Where |
|---|---|---|
| `Stage` | one improver stage: label, dim (INV/DOM/AGG/COMPOSE), tree, kept_base, fell_back, usd, notes | `h2:harness2/core/recursion.py:41` |
| `ModeResult` | one mode on one task: stages, trees, rollouts, finals, ledger, similarity | `recursion.py:59` |
| `Ledger`, `Entry` | rollout/session counts and USD for one mode on one task | `core/ledger.py:41`, `:50` |
| `Selection` | chosen label, anonymised id map, why, experience, usd | `core/selection.py:47` |
| `Library` | one (run, domain) store: `harnesses/<task>/harness/` + `EXPERIENCE.md` + `INDEX.md` | `core/library.py:58` |
| `SurfaceSpec` | the editable surface of one executor: always-on files and cap, skill dir, plugin dir, hooks | `core/tree.py:41` |
| `Tree` | `rel path -> text`, the harness as data | `core/tree.py` (alias) |
| `BenchSpec`, `BenchmarkAdapter` | benchmark config (incl. `leak_globs`) and port: tasks, execute, trajectory, deliverables, score | `core/spec.py:133`, `:201` |
| `RunView` | one rollout: label, run id, dir, ok, delivered | `core/spec.py:177` |
| `Substrate` | executor port: surface, materialise, execute, read_trajectory | `h2:harness2/substrate/base.py:48` |
| `Proposer`, `Reply` | one agentic improver session with cache and audit | `core/proposer.py:81`, `:61` |

### What is the harness / surface

Eight typed components mounted as files: system prompt, guardrails, memory, tool guidance,
subagents, skills, scripts, plugins (paper §2.1, Fig. 2, App. D.3; `SurfaceSpec`
`core/tree.py:41`). The validator is component-aware: always-on size cap (24,000 chars on
OpenCode, `h2:harness2/substrate/opencode.py:50`), skills must have a trigger sentence, scripts
must compile, a skill may not call a helper it does not ship, hooks checked
(`core/tree.py:336-391`); `autotrigger` repairs missing skill triggers before validating
(`core/tree.py:192`). Executors: OpenCode and Codex (`substrate/opencode.py`, `substrate/codex.py`).

### Evaluate, select, adopt

- **Evaluate (in loop):** no score. Probes are compared with the reference by an LLM composer
  reading trajectories and deliverables ("behavioural contrast", paper §2.2.1). Paper: the
  contrasts "inform subsequent composition rather than verify task correctness".
- **Select:** for k>1 an LLM selector sees anonymised deliverables, the task and the source
  material, and must output one id (`core/selection.py:268-357`; rubric in
  `core/prompts.py:1040-1102`: delivery, conformance, fidelity to source, consistency,
  fitness, finish). A selector failure falls back to a delivered base (`selection.py:237`).
  At k=1 there is no selector (`selection.py:360`).
- **Adopt:** the selected final's tree is the adopted harness H★ ("the star indicates adoption
  rather than verified optimality", paper §2.2.2). It is stored only if reflection returned a
  lesson with all of cue, lesson and evidence (`selection.py:500`, `library.py:120`).
- **Score (out of loop):** `harness2-judge` scores the delivered run with the benchmark's own
  judge afterwards (`cli/judge.py:130`, `core/judge.py:89`). Nothing in the loop reads it.

### How lessons persist

Per domain and per mode, a folder of full adopted trees plus `EXPERIENCE.md` (why chosen,
per-edit rows, one transferable lesson) and an `INDEX.md` with each entry's cue
(`core/library.py:106-182`). The improver sees it as `context/library/` read-only, and the
prompts tell it to copy components in and re-verify workspace facts
(paper App. H, Prompt 1). The library is pruned to the stream prefix before each task, so a
resume sees exactly what an uninterrupted run saw (`schedule.py:769`, `library.py:101`).
Executable components are kept, not summarised (paper App. D.2).

### Budget and cost

No spend cap anywhere in code. Control is structural: k fixes the count (R=4k, P=3k), the
ledger asserts it, and improver sessions record USD (`recursion.py:209`, `ledger.py:75`).
Rollout USD is never recorded: `ledger.rollout(label)` is called without a cost
(`recursion.py:310`, `:349`). Concurrency is capped by `PHASE_WIDTH = 2` and a proposer
semaphore (`h2:harness2/config.py:177-179`, `core/proposer.py:41-42`). Each executor rollout is
capped at 200 turns and 3,600 s (paper App. D.1). The compute-performance trade-off is a paper
figure only (Fig. 6, Pareto plot in tokens).

### Noise and statistics

- In code: k base rollouts as shared reference (`schedule.py:673`); the reflector is told to
  prefer `confounded` "when a single rollout is all that stands behind the difference"
  (`core/prompts.py:1126-1129`); a line-Jaccard diversity of the finals is recorded
  (`core/tree.py:407`). No interval, test or threshold anywhere.
- Paper only: mean ± SD over three streams with shuffled order (§3.1); the failure analysis
  names outcome variability and asks for "repeated executions to distinguish editing effects
  from outcome variation" (App. E.6).

### Safety and freeze of the evaluator

- The evaluator is never in the loop at all, which is the main freeze. Tripwires stop it
  leaking in: `assert_no_grader_verdicts` scans every context directory by name and content for
  grader markers (`core/context.py:419`, `:454`); the same check runs on every agent-written
  tree before it can be rolled or stored (`context.py:493`, called at `recursion.py:135`,
  `library.py:121-122`); benchmark-declared answer-key globs are refused
  (`context.py:399`, `spec.py:142`).
- Scorers are third-party, pinned and patched (`h2:dependencies/PINNED.md`,
  `h2:third_party/patches/`); no hash of the scorer is checked at run time.
- Proposer isolation is weak: the Claude CLI channel runs with
  `--dangerously-skip-permissions` in a temp copy of the context (`core/proposer.py:207`,
  `:151`); host secrets are scrubbed from its environment (`h2:harness2/config.py:193-229`).
  Executors have unrestricted network and Codex runs unsandboxed; the docs ask the user to
  firewall rubric hosts themselves (`h2:docs/EXPERIMENTS.md:93-108`, README "Web access").
- Resume: a rollout is reused when its harness and inputs fingerprints match
  (`core/runmark.py:42`, `:65`, `:93`); an improver session is reused from a cache keyed on
  (label, mission, system, context dir) (`core/proposer.py:134`, `:500`).

### Benchmarks shipped

JobBench (65 tasks, frozen 31/34 split, test 34), LAB (100-task test stream, 24-task dev used
only by a baseline), WorkBuddy-Bench (Code/Web/Office) (`h2:harness2/benchmarks/jobbench.py`,
`lab.py`, `workbuddy.py`; paper App. B). A no-credential demo with deterministic editors
(`h2:harness2/demo.py`).

### Paper only versus code

| Claim | Status |
|---|---|
| Two-level recursion, Propose–Probe–Compose, parallel and sequential | code (`recursion.py`) |
| Blind final selection | code (`selection.py:268`) |
| Library update after each task (Eq. 4) | code (`schedule.py:608`, `library.py:106`) |
| "Lessons retained only when supported by execution contrasts" | code enforces the *shape* (three fields, NO_ENTRY); support is the reflector model's judgement (`prompts.py:1143-1147`) |
| Improver instructions or decision rule updated | neither: fixed by design (paper §2.3: "Model weights, stage instructions, and the decision rule remain fixed") |
| Ablations (library, scoping, composition), budget scaling, transfer | paper only (§4, Table 3, Fig. 7); the code ships flags to reproduce, not the numbers |
| Three-stream means and SD; compute Pareto | paper only |
| Network restriction against rubric leakage | neither; documented as the user's job |

## 3. Formalism

| Paper item | Paraphrase | Our term |
|---|---|---|
| H = (c1..cK), K=8 (§2.1) | a harness is a tuple of typed, file-mounted components | **surface** (`Surface`, `ahc:src/auto_hillclimb/core/climb.py:106`) is globs over files, untyped; the **lever** is the closest typed notion. No counterpart for typed components with per-component validation |
| A(·; M, H), M frozen (§2.1) | agent = frozen model + harness | **target** + **harness**; our freeze is the *evaluation*, not the model (the model is declared per climb; **carry-over** moves it) |
| Definition, recursive agent harnessing (§2.1) | two coupled recursions: refine the execution harness; update the improvement harness | first half = a **climb**; second half: no counterpart (priors is read-only, `reflect` is planned) |
| Quote | "the execution harness is the system being improved, and the improvement harness is the mechanism that improves it" (§2.1) | loop vs harness split in `ahc:AGENTS.md:5-8`; we never call the loop a harness |
| Eq. 1: (H′, e′, ξ) = Φ(q_t, H, E; R_t) | one step returns a successor, its execution, and a step record | one **round**; ξ ≈ the round's **ledger** rows + `Selection` + `ProposalRecord` |
| Eq. 2: H′_j = Compose_j(q, H, B, P; R) | k independent compositions over the full probe pool | no counterpart; nearest is a **combined arm** (`cheap_carries`), but that is proposer-written up front, not composed from probe evidence |
| Eq. 3: k chained steps with history | iterative refinement | **line** topology / successive rounds from the **incumbent** |
| H★_t | adopted, explicitly not "verified optimal" | sits between our **leader** (kept, unconfirmed) and **winner** (confirmed on held-out); Harness² has no confirmation step |
| Eq. 4: R_{t+1} = Update(R_t, H★_t, D_t) | improver memory grows from each task's full record | planned `reflect` (`ahc:docs/notes/persistent-agents-topologies.md:211-212`) |
| RSI per Duan et al. 2026 (§2.1) | changes also affect how later improvements are generated, evaluated and retained | our self-improvement sessions change the loop's code by hand; Harness² changes only "retained" (the library), not "evaluated" |
| A.1 taxonomy: Object, Stage, Label, Streaming, Scaling, Improver Update | six axes for placing harness-improvement methods | worth adopting as a doc table: we are Object=files on a surface, Stage=offline, Label=yes (scorer), Streaming=no, Scaling=arms×rounds×trials, Improver Update=no (planned) |
| Edit verdicts (App. H, `prompts.py:1126`) | helped / hurt / no observed effect / confounded, per changed component | no counterpart; we avoid attribution by **one change per arm** (`ahc:src/auto_hillclimb/adapters/proposers/prompts/propose.md:29`) |
| "Label" vs "self-judgement" (A.1) | correctness feedback vs model judgement | our **verifier class** ladder; Harness²'s selector is `judge_uncalibrated` in our terms |

Related papers named in the brief: the Harness² paper does not cite arXiv 2609.24972 (RRSI)
or 2611.22299 (the latter postdates it). It cites instead RHI (Lee et al., 2607.15524), HSI
(Zhou, 2608.08466) and the RSI definition (Duan et al., 2609.11873). Per the brief they were
not read; no formalism here comes from them.

## 4. Side by side

| Dimension | Harness² | auto-hillclimb | Note |
|---|---|---|---|
| What is improved | 8 typed components of an OpenCode/Codex harness (`tree.py:41`) | any files matching `Surface.include`, ≤ `max_files_changed` per arm (`climb.py:106-116`) | theirs is typed and validated per component; ours is generic |
| Who proposes | LLM editor sessions, scoped INV / DOM (`recursion.py:379`) | one proposer call per round, n slots (`machine.py:751-807`) | both agentic Claude-class sessions |
| Recursion levels | task-level (k candidates/steps) + harnessing-level (library) | rounds inside a climb; climbs in a ratchet (planned); loop code by hand | we have no automatic improver-level update |
| Evaluation | label-free: behavioural contrast read by an LLM; score only afterwards | frozen benchmark scorer per cell (`core/ports.py`, `BenchmarkAdapter`) | different problem settings |
| Selection / statistics | blind LLM pick among finals (`selection.py:268`); no statistics | keep rule: lead > noise + margin and ≥ min effect + margin, Wilson, bootstrap, exact McNemar (`ahc:src/auto_hillclimb/strategies/keep.py:1-21`, `stats.py:17-51`) | theirs failed 96→55 on a pick (paper App. E.6) |
| Noise | k base rollouts as reference, "confounded" verdict; no number | base run twice, `case_disagreement` (`machine.py:361`, `:387-394`), control arm per round (`:661`) | |
| Held-out | none inside the method; frozen test splits for reporting only (paper App. B) | `held_out` split, scored once at finalise, confirms or drops the winner (`machine.py:409-422`, `:616`) | |
| Lessons across runs | library of adopted trees + cue/lesson/evidence (`library.py:106`) read by every later improver session | `priors` command (`ahc:src/auto_hillclimb/services/priors.py:56`), not fed to the proposer; within a climb, earlier arms' diffs and the ledger are (`machine.py:777-790`, `services/sandbox.py:224-227`) | their biggest lever we lack |
| Person in the loop | none (batch CLI) | workflow / interactive / auto steering, owner asks, person-only holds (`ahc:src/auto_hillclimb/steering/`) | |
| Spend control | count identity R=4k, P=3k; rollout USD not recorded (`recursion.py:310`) | one choke point, reserve/settle every cell and call, hard cap, spend window, halt (`engine/runner.py:111`, `services/budget.py:110-130`) | |
| Provenance / ledger / replay | `summary.json` per task, audit of each session, fingerprinted resume and session cache (`runmark.py:93`, `proposer.py:134`) | append-only ledger, one row per attempt, one terminal, zero-spend replay of decisions (`services/ledger.py:57`, `steering/replay.py:363`) | they resume; we replay decisions |
| Proposer sandbox | temp copy, env scrub, `--dangerously-skip-permissions`, shell allowed (`proposer.py:207`, `config.py:193`) | file tools only, no shell, restricted, per-call USD cap, read-only evidence, engine computes the diff (`claude_code.py:53`, `:113-132`; `sandbox.py:178-232`) | |
| Targets | OpenCode, Codex executors (`substrate/`) | hermes, pi, openclaw, fakes, via entry points (`ahc:AGENTS.md:93`) | both drive third-party agents |
| Benchmarks | JobBench, LAB, WorkBuddy-Bench | LAB, terminal_bench, thread_suite, attacks, env_spec, episodes, fake | **LAB is shared**: a direct comparison is possible |
| Extensibility | Protocols for benchmark and substrate (`spec.py:201`, `substrate/base.py:48`); modes hard-coded to two (`recursion.py:580`) | six entry-point groups; topologies, routes, steering | |

## 5. Port candidates (ranked by leverage per unit of work)

Status for every row: **planned**.

### 1. Priors and lessons into the working copy (S)

- **Harness²:** the library is handed to every improver session as `context/library/` with an
  index of cues (`library.py:79`, `:154`); ablation: removing it costs 3.1 and 1.8 points
  (paper Table 3).
- **Ours:** `priors` already renders what earlier climbs under a folder tried, kept and lost
  (`services/priors.py:56`, `:82`), but the engine never shows it to the proposer; the working
  copy already accepts named notes (`services/sandbox.py:186`, `:216-219`). Write
  `feedback/priors.md` from the runs folder at `propose`, filtered to climbs on the same base
  hash.
- **Behaviour:** proposer input only; selection unchanged. **Risk:** a prior from a different
  base or case set misleads; filter on base hash and case set hash (both recorded).

### 2. Scoped slots: procedure and domain (S)

- **Harness²:** two editors per step with disjoint jobs, INV (how the agent works) and DOM
  (subject matter) (`recursion.py:379`, `prompts.py:824`; paper App. H Prompts 1-2); removing
  scoping costs 2.9 and 3.7 points (Table 3).
- **Ours:** a new value for the existing **slot aim** (`slots_from`, today `slices`): brief
  `a1` on procedure (tool use, completion, verification) and `a2` on domain, through
  `feedback/slots.md`.
- **Behaviour:** proposer input only. **Risk:** low; the one-change rule still holds per slot.

### 3. Lesson record from each round: the `reflect` state (M)

- **Harness²:** a reflector session after adoption writes per-component rows
  (helped / hurt / no observed effect / confounded) and at most one lesson with cue, lesson,
  evidence, confidence, or NO_ENTRY (`selection.py:402-505`, `prompts.py:1105-1163`).
- **Ours:** a `reflect` state after `record`, writing `lessons.jsonl` in the run directory
  (append-only), metered through the runner like any proposer call. Our gate is stronger than
  theirs and should stay: a lesson may cite only arms whose standing is known, and enters a
  later brief only from an arm kept beyond the noise and confirmed on held-out
  (`persistent-agents-topologies.md:211-212`). Rows for losing arms are still worth keeping:
  they are our "lost" priors with a reason.
- **Behaviour:** new state, new file, extra spend; selection unchanged. **Risk:** a wrong
  lesson poisons later climbs (their own warning, `prompts.py:1129-1130`). Replay must treat
  the reflect call as recorded, never re-asked.

### 4. Compose slot (M to L)

- **Harness²:** after probing, a composer reads all candidates' diffs, trajectories and notes
  and writes a successor that may merge, revise, pick one, or keep the parent
  (`recursion.py:415-440`, `:547-566`; paper §2.2.1). Removing composition costs 1.6 and
  1.9 points (Table 3).
- **Ours:** after `full`, an optional second proposer call (`compose: true`, PROPOSED) sees
  the round's arms, diffs and scored cells, and writes one arm `r<n>-c1` whose parts are the
  round's arms. It then runs as a **combined arm** with `cheap_carries` to its parts
  (`ahc:docs/concepts/topologies.md:81-99`) and must pass the same keep rule against the
  incumbent. The one-change rule is kept by the parts: the composed arm is the declared
  exception that combined arms already are.
- **Behaviour:** yes, a new sub-stage and more cells per round. **Risk:** spend (another full
  stage), and selecting on the same cells the composer read; the held-out check is the
  guard. Unlike Harness², the composer here sees scores, so it is a stronger, not weaker,
  signal.

### 5. Grader-content tripwire on the working copy and on arms (S)

- **Harness²:** every context directory and every agent-written tree is scanned by name and
  content for grader markers before it reaches a model or is stored (`context.py:419-519`).
- **Ours:** we freeze by hash and keep held-out cells out (`engine/checks.py:70`,
  `machine.py:759-760`), but nothing scans an arm's text for rubric or scorer content (an arm
  could paste judge reasons back into the harness when `judge_reasons` is on,
  `climb.py:437`). Add a benchmark-declared marker list checked at `check`.
- **Behaviour:** refuses some arms (a ledger row each). **Risk:** false positives; markers come
  from the benchmark, not a guess.

### 6. One repair retry for a refused arm (S)

- **Harness²:** an invalid tree is retried once with the validator's message, then falls back
  (`recursion.py:187-262`).
- **Ours:** `check_arm` refuses and records (`engine/checks.py:32`); the slot is lost for the
  round. A repair call would be a second, metered proposer call with the refusal text.
- **Behaviour:** yes; one more recorded proposal per refused arm. **Risk:** replay must key it.

### 7. Arm diversity in the report (S)

- **Harness²:** pairwise line-Jaccard and distinct count over finals (`tree.py:407-427`), to see
  collapse to one body.
- **Ours:** a column in the round report over the round's arm diffs. **Behaviour:** none.
  **Risk:** none.

### 8. Component-aware surface checks (M)

- **Harness²:** skills need triggers, scripts must compile, helpers must ship, always-on cap
  (`tree.py:336-391`).
- **Ours:** a target's own check already can refuse an arm (`ArmRefused` at build). Offer the
  same checks as a shared helper in `adapters/common` for targets whose surface has skills or
  scripts. **Behaviour:** per target. **Risk:** low.

### 9. A label-free run mode (L, later)

- **Harness²:** per-task adaptation with no score; the whole method.
- **Ours:** a reserved **mode** value (how the target is exercised) where a case is solved by
  several arms and a blind pick ships one; it cannot use the keep rule, so it would be a
  separate path with `verifier: judge_uncalibrated`. Only worth it for deployment-time use.
  **Risk:** high; their own failure analysis shows the blind pick taking a 55 over a 95.

Not portable: "recursion on the improver". Harness² does not update its improver's
instructions or decision rule (paper §2.3); only the library grows. Our by-hand
self-improvement sessions already go further. The honest port is #3 (a memory), not a
self-editing proposer.

## 6. Where auto-hillclimb is ahead (checked in code)

| Feature | Ours | Harness² |
|---|---|---|
| Noise reading | base twice, `case_disagreement` (`machine.py:361`, `:387`) | none; k base rollouts are evidence for a model, not a number (`schedule.py:673`) |
| Control arm per round | `control_arm` (`machine.py:661`, `engine/checks.py:54`) | none |
| Minimum effect, verifier margin | `climb.py:380`, `:415-419`; `keep.py:1-12` | none |
| Statistics | Wilson, bootstrap, exact McNemar (`strategies/stats.py:17-51`) | none in code; SD over three streams in the paper |
| Held-out confirmation | `machine.py:409-422`, `_confirmed` `:616` | none in the method |
| Spend gate | one choke point, reserve/settle, hard cap (`engine/runner.py:111`, `services/budget.py:110`) | no cap; rollout cost unrecorded (`recursion.py:310`) |
| Frozen evaluator, checked | scorer and case-set hashes re-verified per stage (`engine/checks.py:70`) | structural (scorer out of loop); no run-time hash |
| Ledger and replay | append-only, one row per attempt, one terminal, zero-spend replay (`services/ledger.py:57`, `steering/replay.py:363`) | resume and a session cache; no decision replay |
| Proposer sandbox | file tools only, no shell, restricted, own USD cap (`claude_code.py:53`, `:113-132`) | skip-permissions, shell, env scrub only (`proposer.py:207`) |
| Engine-computed diffs | the arm is what the files say, not the proposer (`services/sandbox.py:234`) | the tree read back is the arm too (`recursion.py:220`); comparable |
| Steering | workflow, interactive, auto; person-only holds (`steering/`) | none |
| Gates, thresholds, routes, red/blue | `keep.py:8-20`; vocabulary "route", "floor" | none |
| External targets confined | hermes, pi, openclaw declare confinement (`ahc:docs/notes/self-improve-5.md:259`) | executors unconfined, network open (`h2:docs/EXPERIMENTS.md:93-108`) |

Harness² is ahead on: proposer-side structure (scoping, compose), a lessons store that feeds
back, typed surface validation, cross-benchmark transfer of what was learned (paper Fig. 7),
and label-free operation.

## 7. Gaps neither has

- **A test that a lesson helps.** Harness² measures it after the fact (paper Fig. 7, a
  retrospective study); neither gates a lesson on a controlled comparison (same climb with and
  without it, under the keep rule).
- **Lesson upkeep.** No eviction, merge or staleness rule (Harness² lists it as future work,
  App. G); a lesson from a superseded base lives forever.
- **Adaptive stopping.** Both fix the budget up front (k; `max_rounds`). Neither stops a round
  early when the evidence is already decisive, or adds trials when it is close.
- **Per-part attribution with numbers.** Harness² attributes by model judgement
  ("confounded"); we avoid attribution by one change per arm, and combined arms are only proved
  offline. Neither measures a composed change's parts with intervals in a live run.
- **Shared-model bias.** Harness² notes executor, editor and selector biases may coincide
  (App. F); neither refuses a climb whose proposer and judge are the same model.
- **Answer-key egress.** Harness² leaves network open; LAB rubrics are public on both sides.
  Whether our confinement blocks egress to rubric hosts was not checked here.
- **Compute–score front.** Harness² plots one in the paper only (Fig. 6); neither computes it
  in code.

## 8. Names (all PROPOSED, clash-checked against `ahc:docs/concepts/vocabulary.md`)

| Harness² term | Proposed for us | Clash check | Lean |
|---|---|---|---|
| improvement harness | **lessons store** | "harness" means the target's files only; `AGENTS.md:7` says never call the loop a harness | reject theirs; use "lessons store" |
| experience / lesson | **lesson** (`Lesson`: cue, lesson, evidence, confidence) | "lesson" 0 hits; only in the topologies note | adopt |
| cue | **cue** | 0 hits | adopt as a field name |
| reflect | **reflect** (state) | 0 hits in vocabulary; already the planned name in the note | adopt |
| compose / composed harness | **compose slot**, **composed arm** | "compos" 0 hits; must be defined as a kind of **combined arm** | adopt |
| edit verdict (helped, hurt, no observed effect, confounded) | **part reading** | "verdict" has 5 hits (criterion verdict, `CarryVerdict`); "reading" pairs with **noise reading** | adopt under the new name |
| invariant / domain scope | **slot aim** values `procedure`, `domain` | "scope" is `Climb.scope` (attack categories, vocabulary line 351) | extend slot aim, not "scope" |
| probe | none | "probed" is a status qualifier ("real program probed") | do not adopt |
| behavioural contrast | none needed | 0 hits, but our evidence is scored cells | do not adopt |
| adopted harness (H★) | none | our **leader** / **winner** already split kept from confirmed | do not adopt |
| library | none | 0 hits, but too generic beside "lessons store" | do not adopt |
| stream | none | 0 hits; only needed if #9 is built | hold |
