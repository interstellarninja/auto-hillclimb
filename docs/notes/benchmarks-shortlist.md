# Benchmarks shortlist (2026-12-09)

Which agent benchmarks are in use for improving agents, what each costs per case, how it is
scored, what it needs to run, and whether the loop can run it today. Licences were read on
2026-12-09 at the places named in the last column: a repository's LICENSE file, or a dataset
card's licence field. Calls per case are estimates from each harness's defaults, not
published averages. No dataset was fetched for this note.

## The table

| Benchmark | Code / data licence | Cost per case | Scorer | Needs | Size | Licence checked at |
|---|---|---|---|---|---|---|
| SWE-bench Verified | MIT / no licence stated | 20 to 100 agent calls; no judge | the repository's tests in a container | Docker, x86_64 (arm64 experimental), about 120 GB of disk | 500 (a 50-task subset is common) | `SWE-bench/SWE-bench` LICENSE; dataset cards `SWE-bench/SWE-bench_Verified`, `princeton-nlp/SWE-bench_Verified` (no licence field) |
| SWE-bench Pro | MIT / task content under the 11 source repositories' licences | 30 to 150 agent calls; no judge | tests; the patch replayed in a clean container | Docker images; no network while solving | 642 (a hard subset of 51) | `scaleapi/SWE-bench_Pro-os` LICENSE; dataset card `ScaleAI/SWE-bench_Pro`, section "License" |
| Terminal-Bench 2.0 / 2.1 | Apache-2.0 / Apache-2.0 (tasks are in the repository) | 10 to 100+ agent calls; no judge | the task's hidden tests | Docker; some tasks heavy | 89 | `harbor-framework/terminal-bench-2` and `terminal-bench-2-1` LICENSE |
| τ²-bench | MIT / MIT (data in the repository) | 10 to 30 agent calls, plus a user-simulator call per turn and a judge for written assertions | mixed: the database's end state checked by code, plus a model judge | a key for the simulator and judge models; no Docker | 50 frozen tasks in each of 3 domains | `sierra-research/tau2-bench` LICENSE |
| BrowseComp-Plus | MIT / MIT | 5 to 100 searches, plus one judge call | model judge against a short answer | a local corpus of about 100,000 documents (about 1.8 GB) with its index; no search API | 830 | `texttron/BrowseComp-Plus` LICENSE; dataset cards `Tevatron/browsecomp-plus`, `Tevatron/browsecomp-plus-corpus` (licence field `mit`) |
| BrowseComp | MIT / MIT (as the repository's README states) | 10 to 100+ agent calls, plus a judge | model judge | a live web-search API | 1,266 | `openai/simple-evals` LICENSE and README |
| BFCL v3 | Apache-2.0 / Apache-2.0 | 1 to 20 agent calls; no judge | syntax-tree and rule checks in code | nothing heavy | 17 categories | `ShishirPatil/gorilla` LICENSE; dataset card `gorilla-llm/Berkeley-Function-Calling-Leaderboard` (licence field `apache-2.0`) |
| GAIA | none / no licence stated; gated, not to be reshared | 5 to 40 agent calls; no judge | quasi-exact match | the live web and file tools | more than 450 (the card's figure) | dataset card `gaia-benchmark/GAIA` (no licence field; the gate's terms) |

**The search or browsing pick is BrowseComp-Plus.** It asks the same kind of question as
BrowseComp, but over a fixed corpus, so a score depends on the harness rather than on a
search engine that drifts; it needs no paid search API; and it is far from its ceiling,
where BrowseComp is not.

**Not shortlisted.** OSWorld (virtual machines; Apache-2.0 code, data licence not checked)
and MLE-bench (GPUs and competition data; MIT code, the external datasets excluded by its
LICENSE file): too heavy for a loop's case.

**Not settled here.** SWE-bench Verified is reported less often than it was: one model
maker stopped reporting it in February 2026 for contamination and flawed tests, and points
to SWE-bench Pro. The datasets of SWE-bench Verified, SWE-bench Pro and GAIA state no
licence: running them locally to evaluate is the usual use; copying them on is not
settled.

## What the loop can run today

| Benchmark | How |
|---|---|
| Terminal-Bench 2.0 | `terminal_bench` (built) |
| Environments written to the public environment spec that hand the agent one prompt and score one reply by code | `environments` (built against a stub of the spec; the proof on the real library is pending) |
| Every other row above | not yet: each is multi-turn, gives the agent tools, runs in a container, or calls a judge or a user simulator. Its published spec environment is refused by `environments` with that reason |

The `environments` bridge refuses rather than approximates: a benchmark that drives the agent
itself (a user simulator, a game, several agents), gives it tools, or calls a judge model
needs a direct adapter, so that the agent loop stays the target's and every model call
reserves through the loop's spend gate. The next direct adapter, deferred from this session:
BrowseComp-Plus (fixed local corpus; its judge's calls through the gate), then τ²-bench (its
simulator's calls through the gate).

## Suggested order for climbing

BFCL v3 first (cheapest, scored by code), then τ²-bench, Terminal-Bench 2.x and
BrowseComp-Plus. SWE-bench Verified's 50-task subset as a regression check only; SWE-bench
Pro as the coding headline, on an x86_64 machine.
