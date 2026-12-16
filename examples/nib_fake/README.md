# nib on the fake benchmark

A whole climb of the [nib](https://github.com/mudler/nib) target (`target: nib`) on the `fake`
benchmark, end to end, with no model and no spend. nib talks to `mock_openai.py`, a stand-in for
an OpenAI-compatible server (LocalAI) that answers with what the user said; a keyword
benchmark can then tell one arm's instructions from another's. The proposer is the scripted
`fake` one, so what the climb shows is the plumbing: the task on stdin, the usage row, the
$0 price of a `localai` model in the engine's meter, the sandbox, scoring and selection.

```bash
python examples/nib_fake/mock_openai.py --port 18081 &
export LOCALAI_BASE_URL=http://127.0.0.1:18081/v1 LOCALAI_API_KEY=local-not-a-secret
uv run auto-hillclimb run examples/nib_fake/climb.yaml --runs-dir /tmp/runs
uv run auto-hillclimb report /tmp/runs/nib-fake
```

nib needs the `nib` program on `PATH` (a release from github.com/mudler/nib). It runs with
`--yolo`, so each run is held by the macOS sandbox (the mock's loopback address is the only
network it reaches) or by a container; on any other host the climb is refused before it starts.

`budget.max_wall_s` bounds the climb: a local model costs $0, so `cap_usd` stops nothing.

## The scoreboard

Recorded on macOS (arm64), nib v0.14.2, under `sandbox-exec`:

```
climb      nib-fake
target     nib   benchmark fake   route capabilities   reward criterion_pass_rate   topology race
terminal   reported: a winner cleared the noise reading
winner     v2 (e2-a1)
versions   v0 (base), v1 (e1-a1), v2 (e2-a1)
noise      0.0000   (case-by-case, base vs base-repeat)
spend      $0.0520 of $1.00   (agent $0.0000, judge $0.0520, proposer $0.0000)

arm          parent  epoch  stage     status    cells  reward  vs base  criteria  cost $  note
base         -       0      baseline  scored    6      0.1111  -        2/16      0.0060
base-repeat  base    0      baseline  scored    6      0.1111  +0.0000  2/16      0.0060
e1-proposer  base    1      propose   proposed  0      -       -        0/0       0.0000  3 arm(s) proposed
e1-control   base    1      full      scored    6      0.1111  +0.0000  2/16      0.0060
e1-a1        base    1      full      scored*   6      0.5000  +0.3889  8/16      0.0060  Ask for citations
e1-a2        base    1      full      scored    6      0.3333  +0.2222  6/16      0.0060  Ask for brevity
e1-a3        base    1      full      scored    6      0.3889  +0.2778  6/16      0.0060  Ask for worked steps
e2-proposer  e1-a1   2      propose   proposed  0      -       -        0/0       0.0000  1 arm(s) proposed
e2-control   e1-a1   2      full      scored    6      0.5000  +0.3889  8/16      0.0060
e2-a1        e1-a1   2      full      scored*   6      0.7778  +0.6667  12/16     0.0060  Ask for both

* promoted: the epoch's winner, the next harness. 'vs base' is the paired
  difference in reward over the cells both arms scored.

epoch 1: e1-a1 leads base by +0.3889, more than the noise reading 0.0000 and at least the minimum effect 0.0200
arm         lead     reward 95%    pass rate 95%  McNemar p  note
e1-control  +0.0000  0.000..0.333  0.035..0.360   1.000
e1-a1       +0.3889  0.333..0.667  0.280..0.720   0.031
e1-a2       +0.2222  0.000..0.667  0.185..0.614   0.125
e1-a3       +0.2778  0.333..0.500  0.185..0.614   0.125

epoch 2: e2-a1 leads e1-a1 by +0.2778, more than the noise reading 0.0000 and at least the minimum effect 0.0200; the noise reading was measured on base, not on e1-a1 (e2-control against e1-a1: 0.0000)
arm         lead     reward 95%    pass rate 95%  McNemar p  note
e2-control  +0.0000  0.333..0.667  0.280..0.720   1.000
e2-a1       +0.2778  0.667..1.000  0.505..0.898   0.125

held-out set (scored once, at finalise):
arm    reward  criteria  status
base   0.0000  0/4       scored
e2-a1  1.0000  4/4       scored
```

The default mock only echoes the task, so `tool_calls` is 0 throughout. Each scripted arm
writes one line of instructions because `nib --json` reads one message per stdin line.

## Reproduce the tool events

Start the mock with `--read probe.txt` alongside `--port 18081` in a disposable container.
Point nib's `base_url` at that mock and set its model to `mock-model`. The mock requests one
read, then echoes the user message after receiving the tool result.

Run `printf 'Read probe.txt\n' | nib --json --yolo` in a fresh directory, first with a file
`probe.txt` containing the line `marker`, then with the file absent. The two
`tests/adapters/nib/read-*.jsonl` fixtures contain the tool lines from nib v0.14.2.
Each has one `tool_start` and one `tool_result`. Only the missing file has `success: false`.

A separate probe requested a write without `--yolo`. Its pending approval event is in
`write-approval.jsonl`. A `tool_call` alone does not count as an execution.
