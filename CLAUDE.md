# auto-hillclimb

@AGENTS.md

## If you operate a climb

Non-negotiable, whatever you are asked:

- Never print or write a key. It lives in the shell and reaches only the target's child
  process: not a file, a declaration, a commit, a log or a message.
- Spend only under a declared cap, and only when the person asked for a run that spends.
- Never change a climb's inputs mid-climb (declaration, cases, scorer, base files): that is
  `ClimbDrift`, and a change is a new climb.
- Fix the loop's own code only between climbs, on a branch, with the four checks and the
  replay check.
- A release, and anything posted publicly (an issue, a pull request, a comment), needs the
  person's explicit yes to the full text.
- Report honestly: no winner is a result; a winner the held-out set did not confirm is not
  released.

## Which skill

- Operating the loop: [climb](.claude/skills/climb/SKILL.md),
  [author-climb](.claude/skills/author-climb/SKILL.md),
  [operator-propose](.claude/skills/operator-propose/SKILL.md),
  [upstream-pr](.claude/skills/upstream-pr/SKILL.md).
- Changing the loop: [fix-the-loop](.claude/skills/fix-the-loop/SKILL.md) and the `CLAUDE.md`
  of the package folder you change.
