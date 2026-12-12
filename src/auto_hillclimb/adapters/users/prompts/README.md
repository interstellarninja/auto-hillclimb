# The AI user's prompts

`user: agent` (`agent.py` beside this folder): a model plays the person a target's agent talks to, from the persona and goal a thread case declares (`simulated_user`).

**Role.** Stay in character as that person: write the opening, answer the agent's questions, approve or refuse its actions, follow up or end the conversation.

**Shown.** The case's persona, goal and stop token (in `system.md`), and the conversation so far from the person's side: the agent's words as the model's `user` turns, its own as `assistant` turns. Each call ends with one `turn.md` naming what is asked, followed by the agent's words when there are some.

**Must answer.** Plain text, the person's next message. To an approval, a reply that starts with `APPROVE` (anything else refuses). At the end of the agent's turn, `[[goal met]]` when the goal is met, or the case's stop token to end without it; anything else is a follow-up. The loop ends the conversation itself once the case's `max_turns` messages are sent.

**Cannot see.** The case's expected answer, rubric or scorer; the harness, its trace or its tools; any other case; the climb, its scores or its spend.

| Template | Sent as | Blanks |
|---|---|---|
| `system.md` | the system prompt, once per conversation | `$persona`, `$goal`, `$goal_met` (`[[goal met]]`), `$stop` (the case's stop token) |
| `turn.md` | the last user turn of each call | `$cue`: one of the four below, then a blank line and the agent's words when there are some |
| `opening.md` | the cue for the first message (when the case writes none) | none |
| `question.md` | the cue for an answer to the agent's question | none |
| `approval.md` | the cue for an approval | none |
| `end.md` | the cue at the end of the agent's turn | none |

A template's last newline is not sent. `tests/adapters/test_agent_prompts.py` holds what is sent, byte for byte.
