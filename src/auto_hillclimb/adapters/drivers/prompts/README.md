# The model driver's prompts

`--driver agent:<driver.yaml>` (`agent.py` beside this folder): a model takes auto steering's seat, from the persona and policy its file declares.

**Role.** Given a goal and a budget, choose the next step: start a climb from a template, ask a person to decide a hold, or stop.

**Shown.** Its persona and its policy (in `system.md`), and one user turn (`turn.md`) holding the `DriverView` as JSON: the goal in the person's words, the step number and the most steps, the cap, what is committed, spent and left, the templates, the steps so far with auto steering's verdict on each, the goal's climbs (their search stages: status, winner, leader, epochs, the kept lead, spend) and the holds with their answers.

**Must answer.** One JSON object and nothing else, one `DriverStep`: `{"kind": "climb", "template", "overrides", "source_climb"}`, `{"kind": "hold", "hold", "subject"}` or `{"kind": "stop", "reason"}`. Auto steering judges every step; a refused step is recorded and shown next time. A reply that is not one step ends the goal `failed`.

**Cannot see.** A held-out score or case; a terminal's text; any climb's run directory, traces or working copy. It can ask a hold, never answer one.

| Template | Sent as | Blanks |
|---|---|---|
| `system.md` | the system prompt | `$persona`, `$policy` (the policy file's text as written), `$overrides` (the keys an override may set, comma-separated) |
| `turn.md` | the one user turn | `$view` (the `DriverView` as indented JSON) |

A template's last newline is not sent. `tests/adapters/test_agent_prompts.py` holds what is sent, byte for byte.
