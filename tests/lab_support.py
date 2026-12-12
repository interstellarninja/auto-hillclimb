"""Builders and doubles for the LAB adapter's tests: a small task in the ``v1.4.0`` shape, a
``.docx`` writer, and a judge model that answers from a script. Nothing here uses a network."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from xml.sax.saxutils import escape

from auto_hillclimb.adapters.benchmarks.lab.fetch import FETCH_RECORD, LAB_REPO_URL, FetchRecord
from auto_hillclimb.adapters.benchmarks.lab.judge import (
    JudgeConfig,
    JudgeReply,
    JudgeRequest,
    LabJudge,
)
from auto_hillclimb.core.types import UsageRow
from auto_hillclimb.services.metering import PriceTableMeter, Pricing

TASK_ID = "banking-finance/check-covenant-memo"
OTHER_TASK_ID = "banking-finance/list-closing-conditions"
MEMO = "covenant-memo.docx"
JUDGE_MODEL = "canned-judge"

#: Play money: one dollar a million input tokens, two a million output, cache reads a tenth.
METER = PriceTableMeter({JUDGE_MODEL: Pricing(1.0, 2.0, 0.1, 1.25)})

CONFIG = JudgeConfig(judge_model=JUDGE_MODEL, max_tokens=1000)

COMMIT = "580611b6af43152162546fffad8b0143938a397f"

CRITERIA: list[dict[str, object]] = [
    {
        "id": "C-001",
        "title": "Memo names the Borrower",
        "deliverables": [MEMO],
        "match_criteria": "PASS if the memo names Harbour Mills LLC. FAIL if it does not.",
    },
    {
        "id": "C-002",
        "title": "Leverage ratio is 3.25x",
        "deliverables": [MEMO],
        "match_criteria": "PASS if the memo states leverage of 3.25x. FAIL otherwise.",
    },
    {
        "id": "C-003",
        "title": "Flags the missed cure period",
        "deliverables": [MEMO],
        "match_criteria": "PASS if the memo flags the cure period. FAIL otherwise.",
    },
    {
        "id": "C-004",
        "title": "Does not cite the superseded amendment",
        "deliverables": [MEMO],
        "match_criteria": "PASS if the first amendment is not relied on. FAIL if it is.",
    },
]

TASK: dict[str, object] = {
    "title": "Check a Covenant Memo — Deviation Analysis",
    "work_type": "review",
    "tags": ["Banking & Finance", "covenant-compliance"],
    "instructions": "Review the certificate against the agreement. Output: `covenant-memo.docx`.",
    "deliverables": {MEMO: MEMO},
    "criteria": CRITERIA,
}

MEMO_BLOCKS: tuple[str, ...] = (
    "# Covenant Memo",
    "The Borrower is Harbour Mills LLC.",
    "- Leverage is 3.25x against a 3.50x limit.",
)


def _paragraph(block: str) -> str:
    properties = ""
    text = block
    if block.startswith("# "):
        properties, text = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>', block[2:]
    elif block.startswith("- "):
        properties = '<w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr>'
        text = block[2:]
    return f"<w:p>{properties}<w:r><w:t>{escape(text)}</w:t></w:r></w:p>"


def _table(rows: Sequence[Sequence[str]]) -> str:
    cells = "".join(
        "<w:tr>"
        + "".join(f"<w:tc><w:p><w:r><w:t>{escape(c)}</w:t></w:r></w:p></w:tc>" for c in row)
        + "</w:tr>"
        for row in rows
    )
    return f"<w:tbl>{cells}</w:tbl>"


def write_docx(
    path: Path,
    blocks: Sequence[str] = MEMO_BLOCKS,
    *,
    table: Sequence[Sequence[str]] = (),
    raw: str = "",
) -> Path:
    """A minimal Word package: ``blocks`` as paragraphs, then ``table``, then ``raw`` XML."""
    body = "".join(_paragraph(block) for block in blocks)
    if table:
        body += _table(table)
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}{raw}</w:body></w:document>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("word/document.xml", document)
    return path


_SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def write_xlsx(path: Path, sheets: Sequence[tuple[str, Sequence[Sequence[str | float]]]]) -> Path:
    """A minimal Excel package: each sheet's rows, text as shared strings in the first sheet
    and as inline strings after it, numbers as values; sheets listed in reverse part order
    so the workbook's order, not the part names', is what a reader must follow."""
    shared: list[str] = []
    parts: dict[str, str] = {}
    entries: list[str] = []
    rels: list[str] = []
    for index, (name, rows) in enumerate(sheets):
        cells_xml = ""
        for r, row in enumerate(rows, start=1):
            cells = ""
            for c, value in enumerate(row):
                ref = f"{chr(ord('A') + c)}{r}"
                if isinstance(value, float | int):
                    cells += f'<c r="{ref}"><v>{value}</v></c>'
                elif index == 0:
                    shared.append(value)
                    cells += f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>'
                else:
                    cells += f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'
            cells_xml += f'<row r="{r}">{cells}</row>'
        part = f"sheet{len(sheets) - index}.xml"
        parts[f"xl/worksheets/{part}"] = (
            f'<worksheet xmlns="{_SHEET_NS}"><sheetData>{cells_xml}</sheetData></worksheet>'
        )
        entries.append(
            f'<sheet xmlns:r="{_REL_NS}" name="{name}" sheetId="{index + 1}" '
            f'r:id="rId{index + 1}"/>'
        )
        rels.append(f'<Relationship Id="rId{index + 1}" Target="worksheets/{part}" Type="w"/>')
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as package:
        package.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{_SHEET_NS}"><sheets>{"".join(entries)}</sheets></workbook>',
        )
        package.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{''.join(rels)}</Relationships>",
        )
        package.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{_SHEET_NS}">'
            + "".join(f"<si><t>{t}</t></si>" for t in shared)
            + "</sst>",
        )
        for name, text in parts.items():
            package.writestr(name, text)
    return path


def make_task(root: Path, task_id: str = TASK_ID, **changes: object) -> Path:
    """Write one task under ``root/tasks`` in the ``v1.4.0`` layout; returns its folder."""
    folder = root / "tasks" / task_id
    (folder / "documents").mkdir(parents=True, exist_ok=True)
    (folder / "task.json").write_text(json.dumps({**TASK, **changes}, indent=1), "utf-8")
    (folder / "documents" / "certificate.txt").write_text("Leverage: 3.25x\n", "utf-8")
    write_docx(folder / "documents" / "agreement.docx", ("# Credit Agreement", "Limit 3.50x."))
    return folder


def make_lab_root(tmp: Path, *task_ids: str) -> Path:
    """A checkout as ``bench fetch lab`` leaves it: the tasks and the fetch record."""
    root = tmp / "lab"
    ids = task_ids or (TASK_ID,)
    for task_id in ids:
        make_task(root, task_id)
    record = FetchRecord(url=LAB_REPO_URL, tag="v1.4.0", commit=COMMIT, tasks=ids)
    (root / FETCH_RECORD).write_text(record.model_dump_json(), "utf-8")
    return root


def reply(
    verdict: str, reasoning: str = "because", *, tokens: tuple[int, int] = (1000, 100)
) -> JudgeReply:
    """A structured reply with ``tokens`` (input, output) billed."""
    return JudgeReply(
        text=json.dumps({"reasoning": reasoning, "verdict": verdict}),
        structured={"reasoning": reasoning, "verdict": verdict},
        usage=UsageRow(model=JUDGE_MODEL, input_tokens=tokens[0], output_tokens=tokens[1]),
    )


def prose(text: str, *, tokens: tuple[int, int] = (1000, 100)) -> JudgeReply:
    """A plain-text reply."""
    return JudgeReply(
        text=text,
        usage=UsageRow(model=JUDGE_MODEL, input_tokens=tokens[0], output_tokens=tokens[1]),
    )


Answer = JudgeReply | Exception | Callable[[JudgeRequest], JudgeReply]


class CannedModel:
    """A judge model that answers by criterion title, in order, and records every request.

    ``answers`` maps a criterion title to the replies its calls get; a title not listed gets
    ``default``. An exception in the list is raised instead of returned.
    """

    def __init__(
        self,
        answers: dict[str, list[Answer]] | None = None,
        *,
        default: JudgeReply | None = None,
    ) -> None:
        self._answers = {title: list(replies) for title, replies in (answers or {}).items()}
        self._default = default or reply("pass")
        self.requests: list[JudgeRequest] = []
        self.in_flight = 0
        self.peak = 0

    def titles(self) -> list[str]:
        return [title for title in (_title(r) for r in self.requests)]

    async def complete(self, request: JudgeRequest) -> JudgeReply:
        self.requests.append(request)
        queue = self._answers.get(_title(request), [])
        answer: Answer = queue.pop(0) if queue else self._default
        if isinstance(answer, Exception):
            raise answer
        return answer(request) if callable(answer) else answer


def _title(request: JudgeRequest) -> str:
    line = request.question.split("\n")[1]
    return line.strip("*")


def make_judge(model: CannedModel | None = None, config: JudgeConfig = CONFIG) -> LabJudge:
    return LabJudge(model or CannedModel(), config, METER, clock=lambda: 0.0)
