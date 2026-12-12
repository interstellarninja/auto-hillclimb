# adapters/benchmarks/lab/

## Purpose

Harvey's LAB (`harveyai/harvey-labs`, MIT) as a benchmark, in its faithful form: the agent is given a task's documents and instructions, writes a deliverable file, and a judge marks that file against the task's rubric, one call per criterion.

## What lives here

- `fetch.py`: a blob-less sparse checkout of the pinned tag (`v1.4.0`) into `~/.cache/auto-hillclimb/lab/<tag>/`, holding only the tasks asked for, `LICENSE` and `CHANGELOG.md`; records the tag and the resolved commit in `FETCH.json`. `DEFAULT_SUBSET` is the declared eight banking and finance tasks.
- `task.py`: loads and validates a `task.json`.
- `deliverables.py`: matches the file names a task asks for against what the agent wrote.
- `reading.py`: turns a deliverable into text (`.docx` and plain text, standard library only); and `copy_text` (`.docx`, `.xlsx`) for the readable copies `readable_copies` stages beside the documents, never used to grade.
- `prompts/rubric_criterion.md`: upstream's rubric prompt, word for word, with its `{name}` blanks (filled by `str.format`, not `$name`: the text is hashed as written); `prompts/README.md` says what the judge is shown, what it must answer, what it cannot see and the blanks.
- `judge.py`: upstream's rubric prompt (read from `prompts/`), the `JudgeModel` port, the verdict parser, the cost ceiling, and `LabJudge`, which records tokens and cost for every call.
- `anthropic_judge.py`: the one `JudgeModel`, over the `anthropic` SDK (optional extra), with the shared part of the prompt cached.
- `scoring.py`: one run against one rubric; the two figures (`all_passed`, `criterion_pass_rate`).
- `estimate.py`: what judging a run is expected to cost, before any call.
- `adapter.py`: `LabBenchmark`, the `BenchmarkAdapter`.

## Does not own

- Running the agent, or producing the deliverable.
- The reward: it returns per-criterion verdicts; `criterion_pass_rate` in `core` turns them into a number.
- The spend cap: it is handed a ceiling and stays under it.

## Rules

- A missing deliverable is a scored failure (every criterion scoped to it fails, with no judge call), never an error.
- An unparseable judge reply, a failed call, an unreadable file and a criterion the ceiling cannot afford are all `ungraded`, which counts as not passed.
- The checkout is outside this repository and is only read. Nothing in it is imported or run.
- `content_hash` covers the pinned commit, each `task.json` and each document, and `COPIES_ID` only when `readable_copies` is on (a declaration without it hashes as before). `scorer_hash` covers the judge (model, prompt, schema, effort, caps), the reader, the scoring rules and every rubric line.

## Allowed imports

`core`, this package's own modules, and `anthropic` (lazily, in `anthropic_judge.py` only).

## Status

M2: built; one task fetched and one stored deliverable judged live. Not comparable with published LAB figures: one Sonnet judge instead of upstream's averaged pair, a different `.docx` reader, no `.xlsx`, `.pptx` or `.pdf` reader, and no model-assisted file-name matching.
