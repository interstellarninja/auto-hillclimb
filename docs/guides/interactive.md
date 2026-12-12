# Interactive steering: driving a climb with an agent

A person drives the climb from a coding-agent session: the agent runs the commands, shows the
person each batch, and records the person's answers. Everything here runs offline on the fake
target and benchmark of [your first climb](first-climb.md). The rules behind each step are in
[steering](../concepts/steering.md#interactive); every command and flag is in
[the command line](../reference/cli.md#auto-hillclimb-interactive).

## Start, and answer the first batch

```bash
uv run auto-hillclimb interactive examples/fake_climb.yaml --runs-dir /tmp/runs
```

The climb scores the base twice, the proposer writes epoch 1's arms, the engine checks and
builds them, and the climb pauses before any of epoch 1's cells runs. The scoreboard is
printed, then the batch:

```
paused during the spike run: epoch 1's arms wait for the owner's review

2 ask(s) to decide, batch epoch-1:
  epoch-1.e1-a1.392861a8  [review_arms]
    e1-a1: a candidate of epoch 1, from base; 1 file(s) changed (prompt.txt); +1 -0 lines;
    read the diff in arms/e1-a1/patch.diff; fingerprint ...
  epoch-1.e1-a2.6b215a19  [review_arms]
    ...
```

Arms the engine's check refused (outside the surface, a symlink, no manifest) are already
recorded as `refused` and are not asked about. The agent shows the person each
`arms/<id>/patch.diff`; the summary is a fixed template and never quotes the proposer.

```bash
uv run auto-hillclimb decide /tmp/runs/fake-climb \
    epoch-1.e1-a1=approve "epoch-1.e1-a2=refuse:brevity drops the steps"
uv run auto-hillclimb interactive examples/fake_climb.yaml --runs-dir /tmp/runs
```

An ask is named by its id or by a prefix only it has (`epoch-1.e1-a1`). The first answer
counts; answering again changes nothing. If the arm's diff changed since it was asked, the
answer is refused and the next run asks again. With `--ask-ttl HOURS`, an ask left unanswered
past its time is recorded `expired` and the arm is refused.

`asks <run_dir>` prints the open batch at any time; `asks <run_dir> --log` prints every
decision and message with who made it, and when each message took effect.

## Talk to a running climb

From a second terminal, while the climb runs:

```bash
uv run auto-hillclimb tell /tmp/runs/fake-climb "note prefer citations over brevity"
uv run auto-hillclimb tell /tmp/runs/fake-climb "last-epoch 1"
uv run auto-hillclimb tell /tmp/runs/fake-climb pause --interrupt
uv run auto-hillclimb tell /tmp/runs/fake-climb "set cap_usd 5"    # rejected, exit 2
```

- An enqueued message (the default) takes effect at the next epoch boundary: the running
  climb pauses before its next proposer call, admits it and carries on. The note reaches the
  proposer as `owner/notes.md` in its working copy.
- An interrupt stops every new cell; the cells in flight finish and are recorded, then the
  climb pauses. Run `interactive` again to resume.
- A message that names anything the climb froze (the cap, the surface, the cases, the scorer)
  is rejected and recorded. To change those, redirect.

## Add your own arm

Start from the files of the epoch's parent, not the base: the arm's files replace the
parent's whole, so a copy of the base would take the parent's change back out. At the epoch-1
pause above, epoch 2's parent is epoch 1's kept arm, `e1-a1`, built under `variants/`:

```bash
mkdir -p /tmp/mine && cp /tmp/runs/fake-climb/variants/e1-a1/prompt.txt /tmp/mine/
echo "Check each figure twice." >> /tmp/mine/prompt.txt
uv run auto-hillclimb arm /tmp/runs/fake-climb /tmp/mine \
    --changes "check figures" --provenance "the owner's own idea"
```

The files are copied now. The arm joins the next epoch with no proposal recorded as
`e<n>-o1`, built on that epoch's parent, and is checked, run and selected like the
proposer's. It is not reviewed: the owner wrote it. Given at the epoch-1 pause, it joins
epoch 2; given when no epoch is left, it is rejected, and `asks --log` says why (use `try`).

To ask "did this change help?" without a proposer at all, start from the base's files,
since a `try` runs on the declared base:

```bash
mkdir -p /tmp/mine-try && cp examples/fake_harness/prompt.txt /tmp/mine-try/
echo "Check each figure twice." >> /tmp/mine-try/prompt.txt
uv run auto-hillclimb try examples/fake_climb.yaml --arm /tmp/mine-try \
    --changes "check figures" --provenance "the owner's own idea" --runs-dir /tmp/runs
```

It runs one epoch (base twice, a control, the arm) under its own id, `fake-climb-try-<hash>`,
and prints a one-line answer.

## Redirect

To change the surface or the scenario, end this climb and start a child from its winner:

```bash
uv run auto-hillclimb redirect /tmp/runs/fake-climb --id fake-climb-2
uv run auto-hillclimb interactive examples/fake_climb.yaml --runs-dir /tmp/runs
uv run auto-hillclimb redirect /tmp/runs/fake-climb --id fake-climb-2
```

The first call queues the climb's end after the epoch in progress; the climb is run to its
terminal; the second call writes `redirect/fake-climb-2/climb.yaml` and its `surface/`. Edit
the declaration and run it as a new climb.

## Approve the winner

At a `reported` terminal whose winner the held-out set confirmed, the run ends with one
`release` ask. Only a person may answer it.

```bash
uv run auto-hillclimb release /tmp/runs/fake-climb          # shows the ask
uv run auto-hillclimb decide /tmp/runs/fake-climb release.e2-a1=approve
uv run auto-hillclimb release /tmp/runs/fake-climb          # writes release/e2-a1.patch
```

The approval is bound to the winner's fingerprint and its patch against the base; a changed
base or a blocked [release check](late-outcomes-and-traces.md#arm-outcomes-and-release)
refuses it (exit 5). Applying the patch to the harness is the person's act.

## A simulated owner

To run the steering unattended (in a test, or to rehearse a session), put a simulated owner in
the person's seat:

```yaml
# owner.yaml
name: careful-owner
persona: "Reads every diff; refuses an arm that only shortens the prompt."
goal: {terminal: reported, winner: any}
rules:
  - {kind: review_arms, subject: "e*-a2", answer: refuse, reason: "shorter loses the steps"}
  - {kind: review_arms, answer: approve}
try:
  files: {prompt.txt: "Answer the question that is asked.\nAlways cite sources.\n"}
  changes: "ask for citations"
  provenance: "the owner's own idea"
arms:
  - turn: 1
    files: {prompt.txt: "Answer the question that is asked.\nCheck each figure twice.\n"}
    changes: "check figures"
    provenance: "the owner's own idea"
messages:
  - {turn: 1, text: "note prefer citations over brevity"}
  - {turn: 1, text: "cap_usd 5"}
  - {before_cell: "e2-a1", text: "pause", policy: interrupt}
redirect: {turn: 2, id: fake-climb-child}
```

```bash
uv run auto-hillclimb interactive examples/fake_climb.yaml --runs-dir /tmp/runs \
    --owner scripted:owner.yaml
```

A turn is one pause or the end, counted from 1. The simulated owner answers each batch by
the first rule that matches, says its messages at a turn or while cells run, gives its arms,
redirects, and stops at the end. Every answer is recorded `by: simulated:careful-owner`; an
answer that breaks its own rules goes to `invalid-answers.jsonl` and is not a decision. It is
never shown the release: the run ends with that ask open for a person, and only a person's
approval writes the patch. What it may and may not answer: [steering](../concepts/steering.md#a-simulated-owner).

A model can sit in the seat instead (`--owner agent:owner.yaml`): the same `name`, `persona`,
`goal` and `rules`, plus the model it calls (`provider`, `model`, `max_tokens`) and
`estimate_usd`, what one turn is reserved at before one is measured. At each pause that shows
asks it answers them from its persona and rules; the audit holds every answer to the rules
like the scripted owner's. Each such turn is charged to the climb's cap and recorded in
`owner-calls.jsonl`, so a resumed run makes no call for a view it already answered
([adapters](../reference/adapters.md#agent-owner)). It needs the provider's key; never start
one live unless asked.
