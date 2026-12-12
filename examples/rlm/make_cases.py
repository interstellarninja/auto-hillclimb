"""Write ``cases.jsonl``: a small long-context task set of the kind an RLM is for, scored by
code (the ``episodes`` benchmark, ``match: answer``). Deterministic: run it again and the file
is the same, byte for byte.

    uv run python examples/rlm/make_cases.py

Each case is a log of about 20,000 characters: one record per line, ``id=<n> team=<name>
status=<word> amount=<number> note=<words>``. Three kinds of question, as in the
long-context benchmarks the RLM paper uses: find one line (a needle), count the lines that
match (an aggregation over every line), and add up the amounts of a group (an aggregation that
needs every matching line read). The answer is JSON: ``{"answer": "<text>"}``.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).parent
TEAMS = ("north", "south", "east", "west", "harbour", "ridge")
STATUSES = ("open", "closed", "held", "review")
WORDS = ("ledger", "invoice", "transfer", "refund", "audit", "batch", "carry", "settle")
LINES = 260


def _log(rng: random.Random) -> list[dict[str, str | int]]:
    return [
        {
            "id": 1000 + n,
            "team": rng.choice(TEAMS),
            "status": rng.choice(STATUSES),
            "amount": rng.randint(1, 900),
            "note": " ".join(rng.choice(WORDS) for _ in range(rng.randint(3, 8))),
        }
        for n in range(LINES)
    ]


def _text(rows: list[dict[str, str | int]]) -> str:
    return "\n".join(
        f"id={r['id']} team={r['team']} status={r['status']} amount={r['amount']} note={r['note']}"
        for r in rows
    )


def _case(index: int, kind: str, split: str) -> dict[str, object]:
    rng = random.Random(f"rlm-example-{index}")
    rows = _log(rng)
    if kind == "needle":
        at = rng.randrange(LINES)
        code = f"{rng.choice(WORDS)}-{rng.randint(100, 999)}"
        rows[at]["note"] = f"{rows[at]['note']} passphrase {code}"
        prompt = "One line of the log carries a passphrase. What is it?"
        answer = code
    elif kind == "count":
        team, status = rng.choice(TEAMS), rng.choice(STATUSES)
        prompt = f"How many lines of the log have team={team} and status={status}?"
        answer = str(sum(1 for r in rows if r["team"] == team and r["status"] == status))
    else:
        team = rng.choice(TEAMS)
        prompt = f"What is the total amount of the lines of team={team} that are not closed?"
        total = sum(int(r["amount"]) for r in rows if r["team"] == team and r["status"] != "closed")
        answer = str(total)
    return {
        "id": f"{kind}-{index}",
        "prompt": f'{prompt} Answer with JSON only: {{"answer": "<your answer>"}}',
        "context": _text(rows),
        "split": split,
        "metadata": {"expected": {"answer": answer}, "kind": kind, "origin": "synthetic"},
    }


def main() -> None:
    plan = [
        ("needle", "full"),
        ("count", "full"),
        ("sum", "full"),
        ("needle", "full"),
        ("count", "full"),
        ("sum", "full"),
    ]
    lines = [json.dumps(_case(i, kind, split)) for i, (kind, split) in enumerate(plan, 1)]
    (HERE / "cases.jsonl").write_text("\n".join(lines) + "\n", "utf-8")


if __name__ == "__main__":
    main()
