# Running live safely

A live climb spends real money and runs an agent you are trying to change. This guide is the
order to do things in: price the run, cap it, keep the key out of everything, confine what
runs, look before you race, and clean up. Every control named here exists in the code; what
is *not* confined is said plainly.

Terms are in the [vocabulary](../concepts/vocabulary.md); the cap is explained in
[spend](../concepts/spend.md); which model runs where, and on which key, in
[providers and models](providers-and-models.md).

## 1. Price one cell before you declare a budget

- Run one case by hand on the target, or score one stored run (`bench score lab` prints an
  estimate first and makes no call over its cap).
- Set `budget.cell_estimate_usd` from that measurement. It is what the first cells are
  reserved at, before any has been measured.
- Set `budget.cell_ceiling_usd`: the most one cell (agent plus judge) may cost. The target is
  told it; the judge is told what is left.
- A model is priced only from the table in `services/metering.py`, which cites its source and
  date. A model not in it makes every cell `inconclusive`: report `cost_usd` from the target,
  or add the price with its source. The hermes, pi and openclaw targets refuse such a model
  when the climb is declared, before anything is spent.

A climb's cost is roughly:

```
baseline   2 × cases × trials × cell            (1 × with noise_reading: none)
per epoch  (arms + 1 control) × cases × trials × cell  +  one proposer call
finalise   2 × held-out cases × trials × cell
carry-over 2 × cases × trials × cell per model
```

Price each base home separately: the same tasks cost what the harness's prompt makes them
cost. In [pre-flight 1](../notes/preflight-1.md) openclaw's own workspace template doubled
openclaw's cost per cell against a short test `AGENTS.md`.

## 2. Cap it

```yaml
budget:
  cap_usd: 6.00               # the hard cap for the whole climb, across every resume
  baseline_cap_usd: 2.00      # optional: the base arm's own cells
  epochs_cap_usd: 4.00        # optional: every proposer call and every other arm's cells
  cell_estimate_usd: 0.60
  cell_ceiling_usd: 1.00
  proposer_estimate_usd: 0.50
  concurrency: 2              # cells in flight at once
```

Nothing a proposer, a target or a benchmark does can raise the cap. A run past it ends
`stopped`, with what was spent in the report.

## 3. Look before you race

Cheap first readings, in order:

| Step | How |
|---|---|
| prove the scorer with no agent | `bench check terminal-bench --tasks T` marks the task's own solution a pass and an untouched container a fail |
| one cell | `run climb.yaml --max-cells 1`: pauses after one cell; read `runs/<id>/` |
| the base alone, once | `noise_reading: none` and `control: false`: no noise, no winner, the cheapest look at a new target |
| does the mechanism bind | `binds: {fact: <name>, min_share: 0.5}`: the climb ends after the baseline unless the base shows the fact |
| read the arms before they run | `run --review`: pauses after the epoch's arms are built; refuse one with `--refuse ARM=REASON` |
| one epoch | `run --last-epoch 1` |
| the baseline only, then decide | `run --max-cells N` with N the baseline's cells (it pauses before the epoch 1 proposer call); read `report`; if the base leaves no headroom, `run <run_dir> --last-epoch 0` ends the climb `reported` at no further cost, else `run <run_dir>` goes on |

A target with a `preflight` checks the built base once before any cell (a setting its model
refuses, a reader that is not installed) and fails the climb at no spend.

## 4. Keep the key out

- The key for the agent and the judge is read from the environment (`ANTHROPIC_API_KEY` for
  the bundled adapters; `OPENAI_API_KEY` for a hermes, pi or openclaw agent declared with
  `provider: openai`). A process target hands its child the chosen provider's key and no
  other. It is never written to the run directory, a trace or the ledger.
  `adapters/common/trace.py` writes traces with any credential's value replaced.
- The `claude_code` proposer runs with `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and
  `ANTHROPIC_AUTH_TOKEN` removed from its environment, on Claude Code's own login.
- No `.env` is written by the bundled targets: the hermes target hands the key to its child
  process's environment only.
- `examples/lab_hermes/probe_fake_key.py` runs the hermes target with a key that cannot work
  and checks that nothing was registered on the machine and nothing was left behind. pi and
  openclaw have the same probe beside their examples; all three call `run_probe` in
  `adapters/common/probe.py`, which a new process target's probe calls too. The hermes and pi
  probes take a provider (`probe_fake_key.py [runs] [anthropic|openai]`): with `openai` the
  home is copied and pinned to a GPT model and the agent is given a fake `OPENAI_API_KEY`
  alone.

## 5. Confine what runs

What holds each party today:

| Party | Held by | Not held |
|---|---|---|
| proposer (`claude_code`) | file tools only (no shell, no web, no MCP), `--restricted` to the working copy, permission prompts denied, no settings read; the working copy holds only the surface and read-only evidence | its own process is not in a container |
| hermes target on this machine | one child process in a throwaway home outside the run directory, owner-only, deleted after; under `sandbox-exec` on macOS: writes only its root and `output/`, reads nothing under the home folder but what it is given (a refused read fails with "Permission denied", as an unreadable folder does outside the sandbox), network on port 443 only, no `launchctl`, `crontab`, `osascript` or `security` | on another operating system the child is **not confined** |
| openclaw target | the same confinement as the hermes target on this machine (one child, a throwaway root, `sandbox-exec` on macOS); `agent exec --isolated` with the file tools only, no shell, no web, no MCP, no plugin but the provider's | on another operating system the child is **not confined** |
| hermes target in a container (`runs_in: container`) | the benchmark's container: labelled, memory- and time-limited, no folder of this machine mounted, no credential passed to Docker | the container's own network |
| benchmark containers (Terminal-Bench) | the same Docker rules; a container whose process is gone is removed on the next start | |

`target_options.sandbox` for hermes, pi and openclaw is `auto` (the macOS sandbox where there is one),
`seatbelt` (required) or `none`. Each says so when asked (`confinement()`): a confinement
statement under the sandbox, and none without it, so a red climb runs only against a run the
sandbox holds.

## 6. The hermes target's processes

Every `hermes` command that runs a turn goes through hermes's gateway owner process, and on
macOS a client that finds none starts one as a launchd job: a process the adapter did not
start and cannot be sure to stop. So the adapter never uses the `hermes` command line. A small
driver builds the agent in-process, the way hermes's own batch runner does: one process, no
gateway, nothing registered.

- The child gets its own session and a deadline; hermes is asked to end its turn a little
  before the adapter's deadline, and the adapter kills the whole process group a little
  before the engine's timeout.
- Its `HOME` is inside the throwaway root, so `~` never means your home.
- `launchctl`, `crontab`, `osascript`, `security` and their like are shadowed on `PATH`; a
  call is recorded and fails the cell.
- A root left by a killed process is swept by the next run.
- Hermes is installed into its own environment from an export of a checkout, never
  globally. `target fetch hermes --ref REF` makes both and prints three `export` lines
  (`AUTO_HILLCLIMB_HERMES_PYTHON`, `_EXPORT`, `_TEST_PYTHON`); export them for every command on
  a climb that must read that ref (`run`, `interactive`, `release-check`, `release`, `widen`),
  since the default paths under the cache may hold another hermes
  ([where it finds hermes](../reference/adapters.md#hermes-target)). Never import hermes with your own home as `HOME`: importing it creates
  `~/.hermes`.
- The pinned part of its `config.yaml` turns off borrowing another program's login, the
  session-title model call, telemetry and the update check.

Setup commands are in `src/auto_hillclimb/adapters/targets/hermes/CLAUDE.md`.

### The openclaw target

The openclaw target runs `openclaw agent exec`: one embedded turn with no gateway, which is
not the path that starts a service. It never runs `openclaw onboard`, `gateway` or `daemon`,
which write `~/.openclaw` and can register a launchd job.

- The same child rules as above: its own session, a deadline (openclaw's `--timeout` ends
  the turn first), `HOME` and openclaw's state folder inside the throwaway root, the guarded
  programs shadowed on `PATH`, a stale root swept by the next run.
- `--isolated`: no ambient openclaw config is read and no installed plugin is loaded. openclaw
  still enables most of the plugins bundled with it (the browser, canvas, github, device
  pairing and more), so the pinned part of the variant's `openclaw.json` allows only the
  providers' plugins (`plugins.allow`). It also turns off the update check, statistics, the
  import of a login shell's environment, the memory plugin, bundled skills and tool search,
  and denies every tool that starts a process or reaches the network.
- Its environment stops openclaw's launcher from looking for or downloading another Node and
  from re-running itself.
- The variant's `AGENTS.md` (with `TOOLS.md` appended) and `SOUL.md` are copied into the case
  folder for the run, because openclaw reads them from its workspace, and removed after it. A
  case folder holding a file openclaw would inject (`IDENTITY.md`, `USER.md` and their like)
  is refused.
- Before the first real call, run `examples/openclaw_smoke/probe_fake_key.py`: the real
  launcher with a key that cannot work, and a before-and-after reading of launchd, the login
  agents folder, the crontab, the processes, the temp folder and `~/.openclaw`.

Setup commands are in `src/auto_hillclimb/adapters/targets/openclaw/CLAUDE.md`.

## 7. Climbs on a trigger

A cron line, a CI schedule or a queue may start `run`; the loop supplies the stops, not the
schedule. Set them on the runs folder before the first trigger fires:

```bash
uv run auto-hillclimb window runs --usd 20 --days 7          # the standing cap
uv run auto-hillclimb halt runs --reason "spend review"      # stop every new or paused climb
uv run auto-hillclimb halt runs --clear                      # a person resumes them
```

- The window and the halt are read before a new climb is declared, and the halt again before
  a paused one resumes; a refusal writes nothing. Stopping the climb that is running does not
  stop the next trigger: the halt does.
- One climb runs at a time per target and surface (`locks/`), so a trigger cannot start a
  second climb on a base the first is about to replace.
- A trigger may start a climb, never pass a hold: the issue to climb, anything public (a push,
  a pull request, a post) and release (`auto-hillclimb release-check`) wait for a person.
- A trigger may run `auto` again to resume a goal ([auto steering](auto.md)): the halt stops the
  next driver call and the next climb, and a hold keeps the goal until a person answers.
- A climb started when enough reviewed captures are waiting is the planned **watch**
  topology ([ratchet](../concepts/topologies.md#ratchet-a-sequence-of-climbs)).

## 8. Clean up

- Run directories live under `runs/` (ignored by git). They hold every answer the target
  gave (`outputs/`) and every trace: treat them as you would the data the cases came from.
- Containers and images the Terminal-Bench adapter starts carry the label `auto-hillclimb=1`:
  `docker ps -a --filter label=auto-hillclimb=1`.
- Hermes source clones for source arms are kept under `<run>/hermes-sources/` for the life of
  the run directory.
