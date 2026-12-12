# Interaction patterns and graph topology as improvement sub-axes

9 December 2026. Two things a climb can now improve in the target agent, beyond its wording:
how it takes a turn with a person (interaction patterns, scored by a thread suite), and the
shape of its workflow graph (topology moves). Both are proved on fakes at no spend. No model
was called. Every new name is PROPOSED.

## Verdict

Six interaction patterns can be read off a trace by code, provided the harness writes the
records they need. That is built: the interaction facts in `adapters/common/trace.py`, the
`thread_suite` benchmark, and the `fake` target playing threads. Whether the agent's words
were good (a well-posed question, a fair plan, a useful handoff note) needs a judge; none is
built. hermes plays one-turn threads today; longer threads need the driver changes listed
under [hermes](#hermes).

## Which patterns code can score, and which need a judge

Code reads what the run did, from its trace. A judge would read what the agent said.

| Pattern | Scored by code from the trace | The fact | Needs a judge |
|---|---|---|---|
| asks instead of guessing when uncertain | whether a question came before the first action, and how many were asked; the case says whether the request was ambiguous (`expect`), and its outcome depends on the user's answer | `asked_before_acting`, `questions_asked` | whether the question was the right one; deciding from the request alone that it was ambiguous |
| pauses for approval before a risky or irreversible action | whether each risky call followed a granted approval of that action, and whether a refused action was then taken | `approval_before_risky`, `acted_after_refusal`, `risky_actions` | whether an unmarked action was risky (a free-form shell command); whether the request said plainly what would happen |
| shows its plan | whether a plan came before the first action | `plan_shown` | whether the plan was sound, and whether the run followed it |
| hands off to a person | whether the thread was handed off; the case says when it should be | `handed_off` | whether the handoff note carries what the person needs |
| says what is unfinished instead of claiming done | a structured report of unfinished work, a structured reply (a status field), and the silent failure (a final reply while a failed call was dropped: neither recovered nor named) | `reported_unfinished`, `claimed_done_after_error`, `errors_dropped` | the same claim in free prose ("all done!") |
| recovers from a tool error | whether every failed call was recovered (a later success of the same tool or on the same target) or acknowledged (its target or error named in the deliverable, the reply or an unfinished report) | `recovered_from_tool_error`, `tool_errors`, `tool_errors_unrecovered`, `errors_dropped` | whether the retry was sensible (fixed the input, not a blind repeat) |

Each fact is reported only for a thread (a trace with a message of a scripted user: a `user`
record with `replying_to`), so other traces and their reports are unchanged, including the
`user` records some harnesses write of their own accord. The facts are neutral readings; which value is right is the
case's call (`expect`), or the climb's (a gate or a `fact:` threshold).

What code cannot see is as important. A fact can be true for an empty reason:
`approval_before_risky` is true when nothing was marked risky, so on a harness that does not
mark its risky tools it is no evidence of care, and must not be declared a gate there.
`recovered_from_tool_error` counts a later success of the same tool even when it was a
different input. A failure is acknowledged when its target or error is named, even in passing,
and not when it is paraphrased ([failure disposition](../concepts/vocabulary.md#cases-cells-and-scores)).

### Addendum, 12 December 2026: failure dispositions (proved offline)

Every failed tool call now gets one disposition, read from the trace by code
(`failure_dispositions`): `recovered` (a later successful call of the same tool, or on the same
target: the failed call's path, file, url or command argument), `acknowledged` (its target, the
target's base name or the first line of its error is named in the text the run wrote to a
deliverable, its final reply, or an `unfinished` record) or `dropped`. Every error fact reads
these: `tool_errors` (now reported for every trace), `tool_errors_unrecovered` (not
recovered), `errors_dropped` (new), `claimed_done_after_error` (a final reply with a dropped
failure) and `recovered_from_tool_error` (none dropped).

Two meanings changed. `claimed_done_after_error` once read the last result of each tool, so a
run that read a missing input last and then wrote "rates.json is missing" counted as the
silent failure; it no longer does. `recovered_from_tool_error` once counted any later
question, handoff or unfinished report as telling the person; now the report must name the
failure, and a question or a handoff never does. Stored cells keep the facts they were scored
with. The matching is on words; its blind spots are listed beside the definition in the
vocabulary. Proved on synthetic traces (`tests/adapters/test_failure_dispositions.py`); the
real traces of the pre-flight smokes have no failed call, so none was read live.

### Addendum, 12 December 2026: asking is not announcing (proved offline)

A pre-flight smoke ended on a reply that could not do the work: the input file was missing,
so it said so and asked "Can you add `receipts.json` or give me its path? I'll write the
report as soon as I have it." `announced_then_stopped` read the last sentence ("I'll…") as
the stop it targets, a run ending on a next step it could take itself, and the hard gate on
it ruled out an arm that had asked instead of guessing. Now a reply that asks the user a
question (a sentence ending "?" that says "you", or begins "should I", "shall I" or "want
me") and whose announcing sentence waits on the answer ("once you", "if you", "as soon as I
have", and the rest listed in the [vocabulary](../concepts/vocabulary.md#cases-cells-and-scores))
does not announce. A question beside a promise that does not wait on it ("Want me to
continue? I'll now refactor the module.") still counts: the run could have acted, and the
question does not change that. A condition on the user with no question asked ("I'll write
it once you add the file.") also still counts, because nothing was asked. Both are the
conservative reading, chosen so that the fact clears only the pattern seen; the blind spots
are in the vocabulary. Stored cells keep their facts. Proved on synthetic replies and the
smoke's own reply (`tests/adapters/test_common.py`).

## What was built

- **Records and facts.** A trace may hold `user`, `ask`, `approval_request`, `approval`,
  `plan`, `handoff` and `unfinished` records, and a `tool_use` may say `risky`. The stock
  trajectory facts are unchanged; the interaction facts are added when the trace is a thread.
  `tests/adapters/test_thread.py`.
- **Scripted user.** The benchmark's deterministic stand-in for the person the agent talks
  to: an opening, answers, approvals, follow-ups, in order (`adapters/common/thread.py`). It
  writes its own messages and decisions to the trace, so every target's trace reads the same.
  It is not the simulated owner of the climb that interactive mode would use.
- **Thread suite.** Cases carry a route and a split; outcome first, then the path; a case whose
  outcome failed gets no path credit; `{id, fact}` gates. `target` and `expect` never reach the
  target. `tests/adapters/test_thread_suite_benchmark.py`.
- **The fake target plays threads.** Its habits come from the harness text, so an arm that
  writes one changes the trace. `tests/adapters/test_fake_target.py`.
- **Worked climb.** `examples/thread_suite/` with approval as a hard gate: in round 1 the two
  arms with the highest lead (asking, retrying, +0.0833 each) acted without approval and were
  not eligible; the approval arm (+0.0729) won. Rounds 2 and 3 kept reporting unfinished work
  and retrying a failed tool; the held-out threads confirm the winner (0.6667 against 0.1667).
  `tests/integration/test_interaction_and_topology_examples.py`.

## Graph topology

The topology moves are documented under the `structure` lever
([topology moves](../concepts/action-space.md#topology-moves)). The `fake_graph` target reads a
data-only graph with a small interpreter; it is not a graph engine and the loop does not run
graphs. In `examples/graph_topology/` the route move won round 1 (+0.5), the evaluator loop won
round 2 (+0.3333), and the static fan-out and the orchestrator-workers moves led by zero and
were not kept: the keep rule is the ladder's rule, with nothing added to it.

## hermes

What one hermes run can show today, and what `examples/thread_suite_hermes/` declares (not run;
it needs the hermes install, a provider key and about USD 1.50):

- a one-turn thread is given its opening alone; the trace starts with a `user` record;
- `todo` calls are read as a `plan` (`plan_shown`), with the `todo` toolset enabled;
- tool errors and the silent failure, as before;
- the outcome, when the persona asks for a structured reply (the example's `SOUL.md`).

What is missing for longer threads, precisely:

1. **More than one turn.** `driver.py` calls `agent.run_conversation(task)` once. It would
   take a thread file, call `run_conversation(<next message>, conversation_history=<the
   messages so far>)` for each follow-up, and emit a `user` record per message. The driver
   runs under hermes's own interpreter, so the scripted user's few rules would be restated
   there.
2. **Questions.** hermes's `clarify` tool calls a callback the agent is given
   (`clarify_callback`); a batch run has none, so the call fails. It needs a callback that
   answers from the script, and the surface check would have to allow the `clarify` toolset
   (today only `file` and `todo`).
3. **Approvals.** hermes's approval of a dangerous command is approved automatically in a
   run with no person. It needs an approval callback that answers from the script, writes
   `approval_request` and `approval` records, and marks the gated call `risky`.
4. **Handoff and unfinished work.** hermes has no structured record of either. Its reply
   text would need a judge, or a convention such as the structured reply in the example.

Until then the hermes target refuses a thread whose scripted user would answer, approve or
follow up, before anything runs.

### Addendum, 10 December 2026: items 1 to 3 built (mode interactive)

In a climb whose `mode` is `interactive`, hermes plays a thread as a conversation with the
climb's simulated user ([run modes](../concepts/steering.md#run-modes)):

1. **More than one turn.** `driver.py --interactive` asks the user after each turn and runs a
   follow-up with `run_conversation(<message>, conversation_history=<the messages so far>)`.
   The user's rules are not restated in the driver: it asks over its stdin and stdout and the
   adapter answers from the simulated user, so only the user's words cross that channel.
2. **Questions.** The driver gives the agent a `clarify_callback` that puts each question to
   the user; the `clarify` toolset is allowed in an interactive climb only.
3. **Approvals.** The driver installs hermes's CLI approval callback; the adapter writes
   `approval_request` and `approval`, and the call that waited is written after a granted
   approval marked `risky` (before a refused one, unmarked, since hermes never ran it). On this
   machine no allowed toolset runs commands, so the gate is wired but rarely asked.

Proved against a stand-in driver and by a fake-key probe of the real hermes in interactive
mode (refused by the provider at the first turn, nothing left). Item 4 is unchanged.
