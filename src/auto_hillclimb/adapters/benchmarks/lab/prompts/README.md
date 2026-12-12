# The LAB judge's prompt

The `lab` benchmark's judge (`judge.py` beside this folder): a model marks one deliverable against one rubric criterion, one call per criterion.

**Role.** Decide whether the agent's deliverable satisfies one criterion: pass or fail, nothing in between.

**Shown.** The task's title, the text of the agent's deliverable as the reader extracted it, and one criterion's title and match criteria, in `rubric_criterion.md`. It is sent in two parts, split before the `## Criterion` line, so the part every criterion of a task shares can be cached by the provider; joined, they are the one prompt.

**Must answer.** JSON with `reasoning`, then `verdict` (`pass` or `fail`); structured output on every attempt but the last. A reply with neither verdict, a failed call or a call the cost ceiling cannot afford leaves the criterion `ungraded`, which counts as not passed.

**Cannot see.** The other criteria; the agent's trace, tools or harness; the climb, its arms or its scores; which arm wrote the deliverable.

| Template | Sent as | Blanks |
|---|---|---|
| `rubric_criterion.md` | one user message (shared head, then the criterion) | `{task_description}`, `{agent_output}`, `{criterion_title}`, `{match_criteria}` |

This template alone keeps upstream's form: it is LAB's `lab_core/evaluation/prompts/rubric_criterion.txt` at `v1.4.0`, word for word, with `{name}` blanks filled by `str.format` (`{{` and `}}` are literal braces). The text is in the judge's hash (`JudgeConfig.identity`), and so in the scorer hash: a change to one character here is a different judge, and a climb declared with the old one is refused. Its last newline is not part of the prompt. `tests/adapters/test_lab_judge.py` pins the text's hash and the judge's id.
