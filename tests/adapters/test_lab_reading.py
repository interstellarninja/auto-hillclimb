from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.benchmarks.lab.reading import (
    TRUNCATION_MARKER,
    PackageReader,
    looks_unreadable,
)
from tests.lab_support import write_docx

DELETED = (
    "<w:p><w:r><w:t>Kept</w:t></w:r>"
    "<w:del><w:r><w:delText> struck out</w:delText></w:r></w:del>"
    "<w:ins><w:r><w:t> and added</w:t></w:r></w:ins></w:p>"
)


class TestPackageReader:
    reader = PackageReader()

    def test_given_a_word_file_when_read_then_headings_lists_and_tables_become_text(
        self, tmp_path: Path
    ) -> None:
        path = write_docx(
            tmp_path / "memo.docx",
            ("# Covenant Memo", "The Borrower is Harbour Mills LLC.", "- Leverage is 3.25x."),
            table=(("Covenant", "Limit"), ("Leverage", "3.50x | max")),
        )
        assert self.reader.read_as_text(path) == (
            "# Covenant Memo\n\n"
            "The Borrower is Harbour Mills LLC.\n\n"
            "- Leverage is 3.25x.\n\n"
            "| Covenant | Limit |\n| --- | --- |\n| Leverage | 3.50x \\| max |"
        )

    def test_given_tracked_changes_when_read_then_every_change_is_accepted(
        self, tmp_path: Path
    ) -> None:
        path = write_docx(tmp_path / "memo.docx", (), raw=DELETED)
        assert self.reader.read_as_text(path) == "Kept and added"

    def test_given_a_text_file_when_read_then_it_is_decoded(self, tmp_path: Path) -> None:
        path = tmp_path / "memo.md"
        path.write_text("# Memo\nLeverage 3.25x — fine.", "utf-8")
        assert self.reader.read_as_text(path) == "# Memo\nLeverage 3.25x — fine."

    def test_given_a_file_longer_than_the_ceiling_when_read_then_it_is_cut_with_a_marker(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("a" * 50, "utf-8")
        assert PackageReader(max_chars=10).read_as_text(path) == "a" * 10 + TRUNCATION_MARKER

    def test_given_files_that_cannot_be_read_when_read_then_each_is_a_marked_placeholder(
        self, tmp_path: Path
    ) -> None:
        broken = tmp_path / "broken.docx"
        broken.write_bytes(b"not a zip package")
        empty = tmp_path / "empty.md"
        empty.write_bytes(b"")
        sheet = tmp_path / "model.xlsx"
        sheet.write_bytes(b"PK\x03\x04")
        binary = tmp_path / "notes.txt"
        binary.write_bytes(b"\xff\xfe\x00bad")
        texts = [
            self.reader.read_as_text(path)
            for path in (broken, empty, sheet, binary, tmp_path / "gone.docx")
        ]
        assert texts == [
            "(could not read broken.docx: BadZipFile: File is not a zip file)",
            "(could not read empty.md: file is empty)",
            "(could not read model.xlsx: this build has no reader for .xlsx files)",
            "(could not read notes.txt: UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff "
            "in position 0: invalid start byte)",
            "(could not read gone.docx: file not found)",
        ]
        assert all(looks_unreadable(text) for text in texts)
        assert looks_unreadable("# Memo") is False
