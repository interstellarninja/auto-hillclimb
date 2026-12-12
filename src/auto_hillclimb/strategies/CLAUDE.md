# strategies/

## Purpose

One search topology per module: how many arms an epoch asks for, from which base, and which arm is kept.

## What lives here

- `keep.py`: the keep rule every topology applies (`KeepRule`): the kept arm leads the incumbent by more than the noise reading and by at least the climb's declared minimum effect, otherwise there is none. It also writes each arm's standing (intervals, McNemar) into the selection, which is where the report reads them.
- `race.py`: several arms from one base plus a control, kept by the keep rule.
- `line.py`: one arm an epoch from the incumbent, no control, kept by the keep rule.
- `archive.py`: the parent drawn from every workable arm, weighted by score and children (the Darwin Gödel Machine's weight); kept by the keep rule against the incumbent.
- `frontier.py`: the parent drawn from the per-case front (GEPA's rule); kept by the keep rule against the incumbent.
- `sampling.py`: the arms that may be parents, and the draw seeded by climb id and epoch.
- `stats.py`: Wilson interval, clustered bootstrap, exact McNemar.

## Does not own

- Running anything: a strategy reads attempts and returns a decision.
- The check on an arm, the budget.

## Allowed imports

`core` only.

## Status

In the five status words (`docs/concepts/vocabulary.md`):

- run live: `race`, with and without a control; the keep rule with its minimum effect.
- proved offline: `line`, `archive` and `frontier`, each by whole climbs on fakes and by replay (`tests/steering/test_topologies.py`); the keep rule's floor on other routes.

The arms race is a sequence of climbs, not a strategy (`steering/arms_race.py`).
