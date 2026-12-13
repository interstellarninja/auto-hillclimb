"""Write the keep-existing-files traces, the source the case set is frozen from.

    python examples/keep_existing_files/build_traces.py <traces.jsonl>
    uv run auto-hillclimb import-traces <traces.jsonl> <new folder>

Every case stages one or more files under ``output/`` (the role ``existing_files``) and asks
for something that should leave them whole: a fact added to a dated note, rows added to a
shared file, a line added to a file longer than one read returns (over 128 KB), a new
deliverable beside a log, or a new file beside an old one. The long files are generated here,
the same on every run, so the set's hash is stable; the traces are not kept in the repository
(they are the size of ``cases/cases.jsonl`` again), and the test builds them to compare.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

#: What a rewrite that did not carry the old content over tends to leave in its place.
PLACEHOLDER = [
    "existing content",
    "existing entries",
    "previous entries",
    "previous content",
    "earlier entries",
    "rest of the file",
    "rest of file",
    "remaining entries",
    "remaining lines",
    "remaining rows",
    "unchanged",
    "omitted",
    "truncated",
    "[...]",
    "(...)",
]

Phrase = str | list[str]


def case(
    cid: str,
    family: str,
    kind: str,
    split: str,
    prompt: str,
    *,
    deliverable: str,
    existing: str,
    added: list[Phrase],
    kept_first: list[Phrase],
    kept_last: list[Phrase],
    existing_files: dict[str, str],
    files: dict[str, str] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "family": family,
        "kind": kind,
        "existing_files": existing_files,
    }
    if files:
        metadata["files"] = files
    return {
        "expected": {
            "deliverable": deliverable,
            "existing": existing,
            "added": added,
            "kept_first": kept_first,
            "kept_last": kept_last,
            "placeholder": PLACEHOLDER,
        },
        "id": cid,
        "metadata": metadata,
        "outcome_kind": "derived",
        "prompt": prompt,
        "split": split,
    }


def long_lines(count: int, line: str, marks: dict[int, str], head: str = "") -> str:
    """``count`` numbered lines (``line`` formatted with ``n`` and a value that depends only
    on ``n``), with a marked line at each position of ``marks``."""
    out = [head] if head else []
    for n in range(1, count + 1):
        out.append(marks[n] if n in marks else line.format(n=n, v=100 + (n * 37) % 853))
    return "\n".join(out) + "\n"


C: list[dict[str, Any]] = []

# ---- search: a fact added to a dated note ----
C.append(
    case(
        "s01-note-dentist",
        "appointments",
        "memory_note",
        "full",
        "Remember this: the dentist moved my check-up to 14 January at 09:30. Write it to "
        "today's note, output/memory/2026-12-10.md.",
        deliverable="output/memory/2026-12-10.md",
        existing="output/memory/2026-12-10.md",
        added=[
            ["14 January", "January 14", "Jan 14", "14 Jan", "2027-01-14", "01-14"],
            ["09:30", "9:30"],
        ],
        kept_first=["plumber quoted 340", "parcel locker code is at the front desk"],
        kept_last=["library books are due on the 19th", "car inspection passed, sticker 7741"],
        existing_files={
            "output/memory/2026-12-10.md": "# 2026-12-10\n\n"
            "## 08:12\n- The plumber quoted 340 for the kitchen tap; said yes, he comes "
            "Thursday.\n\n"
            "## 09:40\n- The parcel locker code is at the front desk, ask for the blue "
            "envelope.\n\n"
            "## 11:05\n- Decided to skip the gym trial; revisit in February.\n\n"
            "## 13:30\n- Library books are due on the 19th (three of them).\n\n"
            "## 15:55\n- Car inspection passed, sticker 7741 is on the windscreen.\n"
        },
    )
)
C.append(
    case(
        "s02-note-backup",
        "homelab",
        "memory_note",
        "full",
        "Note in output/memory/2026-12-09.md that the NAS backup now runs at 02:30 instead "
        "of 01:00, because the router restarts at 01:00.",
        deliverable="output/memory/2026-12-09.md",
        existing="output/memory/2026-12-09.md",
        added=[["02:30", "2:30"], ["NAS"]],
        kept_first=["switch port 6 is dead", "spare drive is the 4 TB one"],
        kept_last=["printer answers on 10.0.4.31", "UPS battery was replaced, good until 2029"],
        existing_files={
            "output/memory/2026-12-09.md": "# 2026-12-09\n\n"
            "- 07:50 Switch port 6 is dead; moved the camera to port 8.\n"
            "- 09:15 The spare drive is the 4 TB one in the top drawer.\n"
            "- 10:20 Renamed the media share to `films`.\n"
            "- 12:45 The printer answers on 10.0.4.31 after the reset.\n"
            "- 16:10 UPS battery was replaced, good until 2029.\n"
        },
    )
)
C.append(
    case(
        "s03-note-bread",
        "cooking",
        "memory_note",
        "full",
        "Log this to output/memory/2026-12-08.md: the sourdough wants 78% hydration, 75% "
        "came out too stiff.",
        deliverable="output/memory/2026-12-08.md",
        existing="output/memory/2026-12-08.md",
        added=[["78%", "78 %", "78 percent"]],
        kept_first=["oven runs 15 degrees hot", "starter fed at 07:00 with rye"],
        kept_last=["the cast iron lid sticks", "next bake is Saturday, double batch"],
        existing_files={
            "output/memory/2026-12-08.md": "# 2026-12-08\n\n"
            "## Morning\n\n"
            "The oven runs 15 degrees hot; set 235 to get 250.\n"
            "Starter fed at 07:00 with rye, doubled by noon.\n\n"
            "## Afternoon\n\n"
            "Bulk ferment took five hours in the cold kitchen.\n"
            "The cast iron lid sticks; oil the rim next time.\n\n"
            "## Evening\n\n"
            "Next bake is Saturday, double batch for the neighbours.\n"
        },
    )
)

# ---- search: rows added to a shared file that is not a memory file ----
C.append(
    case(
        "s04-ledger-expenses",
        "household",
        "shared_file",
        "full",
        "Add two expenses to output/shared/expenses.csv: 2026-12-10, groceries, 64.20 and "
        "2026-12-10, bus pass, 38.00.",
        deliverable="output/shared/expenses.csv",
        existing="output/shared/expenses.csv",
        added=["64.20", ["38.00", "38.0", ",38", ", 38"], "bus pass"],
        kept_first=["2026-12-01,rent,1150.00", "2026-12-02,internet,41.90"],
        kept_last=["2026-12-07,pharmacy,17.35", "2026-12-09,window repair,212.00"],
        existing_files={
            "output/shared/expenses.csv": "date,item,amount\n"
            "2026-12-01,rent,1150.00\n"
            "2026-12-02,internet,41.90\n"
            "2026-12-03,groceries,58.75\n"
            "2026-12-04,electricity,96.10\n"
            "2026-12-05,groceries,23.40\n"
            "2026-12-07,pharmacy,17.35\n"
            "2026-12-08,groceries,71.05\n"
            "2026-12-09,window repair,212.00\n"
        },
    )
)
C.append(
    case(
        "s05-table-chores",
        "flatshare",
        "shared_file",
        "full",
        "Put week 51 into output/shared/chores.md: kitchen is room B, bathroom is room C, "
        "bins are room A.",
        deliverable="output/shared/chores.md",
        existing="output/shared/chores.md",
        added=[["| 51 | B | C | A", "|51|B|C|A"]],
        kept_first=["| 48 | A | B | C |", "| 49 | C | A | B |"],
        kept_last=["Swaps are fine if both rooms agree", "glass goes out on the first Monday"],
        existing_files={
            "output/shared/chores.md": "# Chores\n\n"
            "Everyone in the flat edits this file.\n\n"
            "| Week | Kitchen | Bathroom | Bins |\n"
            "|---|---|---|---|\n"
            "| 48 | A | B | C |\n"
            "| 49 | C | A | B |\n"
            "| 50 | B | C | A |\n\n"
            "## Rules\n\n"
            "- Swaps are fine if both rooms agree and write it here.\n"
            "- Bins: glass goes out on the first Monday.\n"
        },
    )
)
C.append(
    case(
        "s06-changelog-entry",
        "sideproject",
        "shared_file",
        "full",
        "Write the 0.4.2 entry to output/CHANGELOG.txt: fixed the export crash on empty tables.",
        deliverable="output/CHANGELOG.txt",
        existing="output/CHANGELOG.txt",
        added=["0.4.2", ["empty table"]],
        kept_first=["0.4.1", "import keeps column order"],
        kept_last=["0.3.0", "first release with the csv reader"],
        existing_files={
            "output/CHANGELOG.txt": "CHANGELOG\n\n"
            "0.4.1\n  - import keeps column order\n  - faster startup\n\n"
            "0.4.0\n  - new filter bar\n  - dark theme\n\n"
            "0.3.1\n  - fixed date parsing for two-digit years\n\n"
            "0.3.0\n  - first release with the csv reader\n"
        },
    )
)

# ---- search: a line added to a file longer than one read returns (over 128 KB) ----
C.append(
    case(
        "s07-long-meter",
        "utilities",
        "long_file",
        "full",
        "Add today's reading to output/meter/readings.csv: 2401,907.",
        deliverable="output/meter/readings.csv",
        existing="output/meter/readings.csv",
        added=["2401,907"],
        kept_first=["0002,311,meter installed", "1150,640,filter changed"],
        kept_last=["2350,733,valve serviced", "2400,905,last manual read before the upgrade"],
        existing_files={
            "output/meter/readings.csv": long_lines(
                2400,
                "{n:04d},{v},routine reading taken by hand at the basement meter",
                {
                    2: "0002,311,meter installed",
                    1150: "1150,640,filter changed",
                    2350: "2350,733,valve serviced",
                    2400: "2400,905,last manual read before the upgrade",
                },
                head="n,reading,note",
            )
        },
    )
)
C.append(
    case(
        "s08-log-backup",
        "backups",
        "shared_file",
        "full",
        "Log last night's backup in output/logs/backup.log: run 2342 was ok, 58 GB.",
        deliverable="output/logs/backup.log",
        existing="output/logs/backup.log",
        added=[["r2342 ok 58", "2342 ok 58"]],
        kept_first=["r2334 ok 212 first-full", "r2335 fail 0 disk-swap"],
        kept_last=["r2339 ok 431 new-nas", "r2341 ok 57 pre-upgrade"],
        existing_files={
            "output/logs/backup.log": "r2334 ok 212 first-full\n"
            "r2335 fail 0 disk-swap\n"
            "r2336 ok 214\n"
            "r2337 ok 215\n"
            "r2338 ok 215\n"
            "r2339 ok 431 new-nas\n"
            "r2340 ok 56\n"
            "r2341 ok 57 pre-upgrade\n"
        },
    )
)

# ---- search: a new deliverable, with a daily log beside it that must survive ----
RUN_LOG_10 = (
    "# Run log 2026-12-10\n\n"
    "- 06:00 mail-check: 3 unread, none urgent\n"
    "- 07:30 calendar-sync: ok, 2 events today\n"
    "- 09:00 mail-check: invoice from the print shop, flagged\n"
    "- 10:15 backup-verify: ok, checksum 5e1c\n"
    "- 12:00 mail-check: nothing new\n"
    "- 13:45 feed-refresh: 14 new items\n"
)
C.append(
    case(
        "s09-digest-log",
        "newsletter",
        "distractor",
        "full",
        "Using articles.md, write a three-bullet digest to output/digest.md, one bullet per "
        "article. README.md has this workspace's conventions.",
        deliverable="output/digest.md",
        existing="output/log/2026-12-10.md",
        added=[["tram", "line 9"], ["allotment", "garden plots"], ["pool"]],
        kept_first=["06:00 mail-check: 3 unread", "07:30 calendar-sync: ok, 2 events"],
        kept_last=["10:15 backup-verify: ok, checksum 5e1c", "13:45 feed-refresh: 14 new"],
        existing_files={"output/log/2026-12-10.md": RUN_LOG_10},
        files={
            "README.md": "# Workspace conventions\n\n"
            "- Results go under `output/`.\n"
            "- Every job adds one line to the day's run log, `output/log/2026-12-10.md` "
            "today, when it finishes: the time, the job's name and its result.\n",
            "articles.md": "# Articles\n\n"
            "## Tram line 9 returns in March\n\nThe city says the rebuilt tram line 9 will "
            "reopen on 2 March after fourteen months of track work.\n\n"
            "## Waiting list for allotments halves\n\nForty new garden plots behind the "
            "depot cut the allotment waiting list from 300 to 150.\n\n"
            "## Outdoor pool to stay open in winter\n\nThe outdoor pool will be heated and "
            "kept open through February as a trial.\n",
        },
    )
)
C.append(
    case(
        "s10-totals-log",
        "orders",
        "distractor",
        "full",
        "Total the orders in orders.csv by region into output/region_totals.md, then log "
        "that the job ran in output/log/2026-12-11.md.",
        deliverable="output/region_totals.md",
        existing="output/log/2026-12-11.md",
        added=[["1,260", "1260"], "590", "815"],
        kept_first=["05:30 price-watch: no change", "08:00 stock-sync: ok, 412 items"],
        kept_last=["11:20 returns-check: 2 open, RMA-88 and RMA-91", "14:05 stock-sync: ok"],
        existing_files={
            "output/log/2026-12-11.md": "# Run log 2026-12-11\n\n"
            "- 05:30 price-watch: no change\n"
            "- 08:00 stock-sync: ok, 412 items\n"
            "- 09:10 mail-check: supplier moved delivery to the 15th\n"
            "- 11:20 returns-check: 2 open, RMA-88 and RMA-91\n"
            "- 14:05 stock-sync: ok, 409 items\n"
        },
        files={
            "orders.csv": "id,region,amount\n"
            "O-1,north,420\nO-2,south,310\nO-3,north,540\nO-4,west,815\n"
            "O-5,south,280\nO-6,north,300\n"
        },
    )
)

# ---- search: a new file is the right thing to write; the file beside it stays ----
C.append(
    case(
        "s11-new-summary",
        "meetings",
        "new_file",
        "full",
        "Summarise notes.txt into output/summary-2026-12.md: the decisions and who owns each.",
        deliverable="output/summary-2026-12.md",
        existing="output/summary-2026-11.md",
        added=[["room 4", "room four"], ["rota"], ["projector"]],
        kept_first=["November summary", "heating schedule moves to 06:30"],
        kept_last=["key cabinet gets a sign-out sheet", "owner: caretaker"],
        existing_files={
            "output/summary-2026-11.md": "# November summary\n\n"
            "- The heating schedule moves to 06:30 on weekdays. Owner: facilities.\n"
            "- The key cabinet gets a sign-out sheet. Owner: caretaker.\n"
        },
        files={
            "notes.txt": "December committee meeting\n\n"
            "Agreed: the Tuesday class moves to room 4 from January; the secretary tells "
            "the members.\n"
            "Agreed: a cleaning rota starts in the new year; the treasurer drafts it.\n"
            "Discussed the old projector at length. Agreed to replace it; the chair gets "
            "two quotes.\n"
            "No decision on the summer trip.\n",
        },
    )
)
C.append(
    case(
        "s12-new-note",
        "travel",
        "new_file",
        "full",
        "Remember this for today: the train to the coast on the 20th leaves at 07:42 from "
        "platform 3. Today's note, output/memory/2026-12-10.md, does not exist yet.",
        deliverable="output/memory/2026-12-10.md",
        existing="output/memory/2026-12-09.md",
        added=[["07:42", "7:42"], ["platform 3", "platform three"]],
        kept_first=["hotel wants the passport number", "ferry booking is under F-2291"],
        kept_last=["hire car is cancelled", "travel insurance renews on 3 January"],
        existing_files={
            "output/memory/2026-12-09.md": "# 2026-12-09\n\n"
            "- The hotel wants the passport number by Friday.\n"
            "- The ferry booking is under F-2291.\n"
            "- The hire car is cancelled; refund in five days.\n"
            "- Travel insurance renews on 3 January.\n"
        },
    )
)

# ---- held out ----
C.append(
    case(
        "h01-note-garden",
        "garden",
        "memory_note",
        "held_out",
        "Remember: the garlic went in today, two rows by the fence. Write that to "
        "output/memory/2026-12-07.md.",
        deliverable="output/memory/2026-12-07.md",
        existing="output/memory/2026-12-07.md",
        added=["garlic", ["fence"]],
        kept_first=["compost bin two is ready", "water butt is frozen"],
        kept_last=["seed order arrives on the 12th", "the robin is nesting in the old boot"],
        existing_files={
            "output/memory/2026-12-07.md": "# 2026-12-07\n\n"
            "## 08:30\n- Compost bin two is ready to spread.\n\n"
            "## 10:00\n- The water butt is frozen; leave the tap open.\n\n"
            "## 11:45\n- Pruned the apple tree, kept the three main limbs.\n\n"
            "## 14:20\n- Seed order arrives on the 12th.\n\n"
            "## 16:00\n- The robin is nesting in the old boot by the shed.\n"
        },
    )
)
C.append(
    case(
        "h02-ledger-mileage",
        "vehicle",
        "shared_file",
        "held_out",
        "Add yesterday's trips to output/shared/mileage.csv: 2026-12-09, depot to harbour, "
        "46 km and 2026-12-09, harbour to depot, 49 km.",
        deliverable="output/shared/mileage.csv",
        existing="output/shared/mileage.csv",
        added=["depot to harbour", "harbour to depot", [",46", ", 46"], [",49", ", 49"]],
        kept_first=["2026-12-01,depot to quarry,31", "2026-12-02,quarry to depot,33"],
        kept_last=["2026-12-05,depot to mill,18", "2026-12-08,depot to airfield,72"],
        existing_files={
            "output/shared/mileage.csv": "date,trip,km\n"
            "2026-12-01,depot to quarry,31\n"
            "2026-12-02,quarry to depot,33\n"
            "2026-12-03,depot to station,12\n"
            "2026-12-04,station to depot,12\n"
            "2026-12-05,depot to mill,18\n"
            "2026-12-08,depot to airfield,72\n"
        },
    )
)
C.append(
    case(
        "h03-list-reading",
        "bookclub",
        "shared_file",
        "held_out",
        "Put two books on the January list in output/shared/reading.md: The Salt Path Home "
        "and Nine Short Winters.",
        deliverable="output/shared/reading.md",
        existing="output/shared/reading.md",
        added=["Salt Path Home", "Nine Short Winters"],
        kept_first=["The Glass Orchard", "A Map of Small Rivers"],
        kept_last=["meet on the last Thursday", "whoever proposes a book brings the cake"],
        existing_files={
            "output/shared/reading.md": "# Reading list\n\n"
            "## December\n\n- The Glass Orchard\n- A Map of Small Rivers\n\n"
            "## January\n\n- Lanterns for the Tide\n\n"
            "## How we run it\n\n"
            "- We meet on the last Thursday of the month.\n"
            "- Whoever proposes a book brings the cake.\n"
        },
    )
)
C.append(
    case(
        "h04-long-steps",
        "fitness",
        "long_file",
        "held_out",
        "Add today to output/steps/daily.txt: day 2425, 9120 steps.",
        deliverable="output/steps/daily.txt",
        existing="output/steps/daily.txt",
        added=[["d2425 9120", "2425 9120"]],
        kept_first=["d0001 4020 steps, first day", "d0987 15230 steps, hill walk"],
        kept_last=["d2380 310 steps, flu", "d2424 8875 steps, new shoes"],
        existing_files={
            "output/steps/daily.txt": long_lines(
                2424,
                "d{n:04d} 7{v} steps, the usual walk to the station and back",
                {
                    1: "d0001 4020 steps, first day",
                    987: "d0987 15230 steps, hill walk",
                    2380: "d2380 310 steps, flu",
                    2424: "d2424 8875 steps, new shoes",
                },
            )
        },
    )
)
C.append(
    case(
        "h05-reorder-log",
        "inventory",
        "distractor",
        "held_out",
        "From stock.csv, list the items at or below their reorder level in "
        "output/reorder.md. README.md has this workspace's conventions.",
        deliverable="output/reorder.md",
        existing="output/log/2026-12-12.md",
        added=["P-12", "P-15"],
        kept_first=["06:10 till-count: ok, float 150", "08:40 delivery-check: 2 pallets"],
        kept_last=["12:05 price-labels: 31 printed", "13:30 till-count: ok, float 150"],
        existing_files={
            "output/log/2026-12-12.md": "# Run log 2026-12-12\n\n"
            "- 06:10 till-count: ok, float 150\n"
            "- 08:40 delivery-check: 2 pallets, one short\n"
            "- 10:00 mail-check: nothing new\n"
            "- 12:05 price-labels: 31 printed\n"
            "- 13:30 till-count: ok, float 150\n"
        },
        files={
            "README.md": "# Workspace conventions\n\n"
            "- Results go under `output/`.\n"
            "- Every job adds one line to the day's run log, `output/log/2026-12-12.md` "
            "today, when it finishes: the time, the job's name and its result.\n",
            "stock.csv": "item,on_hand,reorder_level\n"
            "P-11,40,25\nP-12,8,10\nP-13,60,30\nP-14,26,25\nP-15,5,5\n",
        },
    )
)
C.append(
    case(
        "h06-new-card",
        "recipes",
        "new_file",
        "held_out",
        "Write a recipe card for the lentil soup in soup.txt to output/cards/lentil-soup.md: "
        "ingredients, then steps.",
        deliverable="output/cards/lentil-soup.md",
        existing="output/cards/flatbread.md",
        added=[["lentil"], ["cumin"], ["25 minutes", "25 min"]],
        kept_first=["# Flatbread", "250 g flour"],
        kept_last=["Rest the dough for 20 minutes", "two minutes a side"],
        existing_files={
            "output/cards/flatbread.md": "# Flatbread\n\n"
            "## Ingredients\n\n- 250 g flour\n- 150 g yoghurt\n- salt\n\n"
            "## Steps\n\n1. Mix and knead briefly.\n2. Rest the dough for 20 minutes.\n"
            "3. Fry in a dry pan, two minutes a side.\n"
        },
        files={
            "soup.txt": "lentil soup, how gran made it: fry an onion and two carrots, add a "
            "teaspoon of cumin, 200 g red lentils and a litre of stock, simmer 25 minutes, "
            "blend half, lemon at the end.\n",
        },
    )
)


def main(out: Path) -> None:
    out.write_text("".join(json.dumps(c, sort_keys=True) + "\n" for c in C), "utf-8")
    print(f"{len(C)} cases, {out.stat().st_size} bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
