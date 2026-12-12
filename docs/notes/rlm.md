# The rlm target: a recursive language model as a harness

What the bundled `rlm` target is, where its shape comes from, and what is proved.

Status: **proved offline, not run live.** Its code is ours; nothing is imported from the
paper's code.

## Sources read

- Alex L. Zhang, Tim Kraska, Omar Khattab, "Recursive Language Models", arXiv 2512.24601
  (first version 31 December 2025): the method at a high level, an inference-time scaffold in
  which the long prompt is an object of an environment the model examines and decomposes in
  code, calling itself on slices of it.
- Alex Zhang and Omar Khattab, "Recursive Language Models", blog post, 15 October 2025
  (`alexzhang13.github.io/blog/2025/rlm/`): the context is preloaded as a variable of a Python
  REPL and the root model never sees it whole; the root model writes code, sees a truncated
  version of its output, and calls a model from its code over any string held in a variable;
  the experiments use depth 1 (the root calls models, not other RLMs), with deeper recursion
  named as future work; the answer is `FINAL(answer)` or `FINAL_VAR(variable)`; the tasks are
  long-context ones (OOLONG's `trec_coarse` split, BrowseComp-Plus over 10 to 1,000
  documents).
- The authors' minimal reference code, `alexzhang13/rlm-minimal`, its prompt module
  (`rlm/utils/prompts.py`): the variable is named `context`, the function `llm_query`, code is
  fenced as ```` ```repl ````, the REPL's output is shown truncated, and the two final-answer
  forms are written as above.

## What was taken, and what was decided here

| Taken from the sources | Decided here |
|---|---|
| the context as the REPL variable `context`, never in the root prompt | the first user message gives the question and the context's length only |
| code in ```` ```repl ```` blocks, run in one namespace that persists | a block's last expression is printed, as at a REPL prompt |
| `llm_query(prompt)` calls a model from the code | it is answered by the parent process: every call is a nested call through the choke point, and the REPL never holds the key |
| depth 1 | root turns are depth 1, sub-calls depth 2: `max_depth: 2` is the paper's setting; a sub-call that is itself an RLM is planned |
| `FINAL(...)` and `FINAL_VAR(...)` | read only on a line of its own outside the code blocks; no answer by `max_iterations` is an empty answer, with the fact `final_given: false` |
| output truncated | to `output_chars`, an arm key |
| a sandboxed environment | two walls: an audit hook in the REPL, and on macOS a sandbox profile with no network, no other program and only the case folder to read and write |

## What a climb can change

The root's system prompt (`instruction.md`, the `instruction` axis) and the loop's settings
(`config.yaml`, the `config` axis): turns, output shown, tokens per call, time per block. The
models are the declaration's, so a winner is a better harness on the same models, and a carry
over to other models asks whether it holds.

## What is proved, and what a live run needs

Proved offline (`tests/adapters/test_rlm_target.py`): the convention; a scripted search whose
calls are metered with their depth and parent; a fan-out cap stopping the loop before the
refused call starts; a block that never ends replaced by a fresh REPL; the REPL refusing a
socket, a raw socket, a read, a write and a listing outside the case folder, a shell, a new
process and `ctypes`, with and without the sandbox; the sandbox alone refusing the network, a
read and a write outside the case folder and another program, without the hook; no process
and no profile folder left; a refused fake key spending nothing and leaving no trace of the
key.

A live run needs the owner's go, the `anthropic` extra, `ANTHROPIC_API_KEY` in the shell, and
the declaration in `examples/rlm/` run under its cap. The fake-key probe against the real
provider (a key that cannot work, so every call is refused at no spend) is the step before
that; it reaches the network, so it is not run by the tests.
