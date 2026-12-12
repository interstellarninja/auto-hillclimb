# The model owner's prompts

`--owner agent:<owner.yaml>` (`agent.py` beside this folder): a model sits in the person's seat of an interactive climb, from the persona and rules its policy file declares.

**Role.** At a pause that shows asks, answer each ask it may answer by its rules: the first rule that matches an ask is the answer it must give.

**Shown.** Its persona and its numbered rules (in `system.md`), and one user turn (`turn.md`) holding the `OwnerView` as JSON: the climb's id and phase, the pause's reason, the terminal and winner once it ends, the latest epoch, the asks it may answer with their fixed-template summaries, and the diffs those asks are about.

**Must answer.** One JSON object and nothing else: `answers` (per ask: `ask_id`, `answer` `approve` or `refuse`, the number of the `rule` it follows, a `reason`, required to refuse), `messages` (notes to the loop) and `stop`. Interactive steering audits every answer against the rules; one that breaks them is recorded as invalid, never a decision. A reply that is not one turn stops the owner.

**Cannot see.** Any score, held-out or not; the working copy; its own end state (`goal` in the policy, read by the final check only); an ask only a person may answer (the release, anything public), which is taken out of the view before the call.

| Template | Sent as | Blanks |
|---|---|---|
| `system.md` | the system prompt | `$persona`, `$rules` (one `rule.md` line per rule) |
| `rule.md` | one line of `$rules` | `$index`, `$kind`, `$subject` (quoted as Python writes a string), `$answer`, `$reason` (` (<reason>)`, or empty for none) |
| `turn.md` | the one user turn | `$view` (the `OwnerView` as indented JSON) |

A template's last newline is not sent. `tests/adapters/test_agent_prompts.py` holds what is sent, byte for byte.
