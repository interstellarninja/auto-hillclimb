# Security

## Reporting a vulnerability

Please report a vulnerability privately, through GitHub's private vulnerability reporting on
this repository (the **Security** tab, **Report a vulnerability**). Do not open a public issue
for it. Say what you found, how to reproduce it and what it lets someone do. You will get an
answer, and a fix or a decision, as soon as it can be made; this is a small project with no
paid security team.

In scope: anything that lets an arm, a proposer or an adapter change the frozen evaluation,
see the held-out set, pass the spend cap, write a credential to disk, or escape the
confinement a target declares.

## What the loop holds, and what it does not

The loop runs code you point it at: the harness you climb, the proposer that edits it, and the
benchmark's tasks. Its guards are listed in [running live safely](docs/guides/running-live.md).
Know their limits before you climb a harness you do not trust:

- **On Linux, `sandbox: auto` runs the target's agent unconfined.** `target_options.sandbox`
  takes `auto` (the default), `seatbelt` or `none`. The hermes, openclaw and pi targets run
  their child under macOS's `sandbox-exec` when it exists and the option is not `none`. On
  Linux, and anywhere without `sandbox-exec`, `auto` runs the child as an ordinary process with
  your user's rights: it can read and write whatever you can, reach any network, and start
  processes. Nothing is printed to say so. Declare `sandbox: seatbelt` to make each run fail
  instead (a target error, charged nothing), or run hermes in a benchmark's container
  (`runs_in: container`).
- **The macOS read rule covers the home folders only.** The sandbox denies reads under
  `/Users` except what the run is given (a refused read fails with "Permission denied",
  `EACCES`, as an unreadable folder does); a child can still read `/tmp`, `/private/var`,
  `/Volumes` and `/opt`. Keep secrets and case data under your home folder, or use a container.
- **The red route attacks a copy.** A red climb runs only against a target that says how each
  run is confined (`Confined`), on a copy of the harness in the run directory, and its attack
  set and run directory are refused inside any repository. The fake target always says; hermes,
  openclaw and pi say only when the macOS sandbox (or, for hermes, a container) holds them, so
  on Linux a red climb against them is refused. A red climb has run only on the fake target.
- **Credentials are never written** to a run directory, a variant, a trace or the ledger, and
  the proposer never holds the key the agent and judge are billed to. A finding to the contrary
  is a vulnerability.
- **The spend cap is enforced in one place** (`engine/runner.py`), before each call. Usage a
  provider reports late, or a price the table does not list, is a reason to set the cap low on
  a first live run.
