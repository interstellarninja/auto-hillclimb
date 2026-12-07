from __future__ import annotations

from pathlib import Path

from auto_hillclimb.adapters.benchmarks.lab.deliverables import (
    DeliverableResolution,
    resolve_deliverables,
)


def output(tmp_path: Path, *names: str) -> Path:
    folder = tmp_path / "output"
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", "utf-8")
    return folder


class TestResolveDeliverables:
    def test_given_the_exact_name_when_resolved_then_it_is_matched_exactly(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "memo.docx", "notes.md")
        assert resolve_deliverables({"memo.docx": "memo.docx"}, folder) == DeliverableResolution(
            resolved={"memo.docx": "memo.docx"}, extra=("notes.md",)
        )

    def test_given_a_file_in_a_subfolder_when_resolved_then_it_is_found(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "drafts/memo.docx")
        assert resolve_deliverables(["memo.docx"], folder).resolved == {"memo.docx": "memo.docx"}

    def test_given_one_file_with_the_extension_when_resolved_then_it_is_an_inexact_match(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "final.docx", "data.xlsx")
        resolution = resolve_deliverables(["memo.docx"], folder)
        assert resolution.resolved == {"memo.docx": "final.docx"}
        assert resolution.inexact == {
            "memo.docx": ("final.docx", "only file with a .docx extension")
        }
        assert (resolution.complete, resolution.extra) == (True, ("data.xlsx",))

    def test_given_two_candidates_when_resolved_then_the_most_shared_words_win(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "deviation_memo_v2.docx", "cover-letter.docx")
        resolution = resolve_deliverables(["deviation-analysis-memo.docx"], folder)
        assert resolution.inexact == {
            "deviation-analysis-memo.docx": (
                "deviation_memo_v2.docx",
                "keyword overlap on 2 word(s)",
            )
        }

    def test_given_nothing_that_matches_when_resolved_then_the_name_is_unresolved(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "alpha.docx", "beta.docx")
        resolution = resolve_deliverables(["memo.docx"], folder)
        assert (resolution.resolved, resolution.unresolved, resolution.complete) == (
            {},
            ("memo.docx",),
            False,
        )

    def test_given_only_the_thread_export_when_resolved_then_it_is_not_the_deliverable(
        self, tmp_path: Path
    ) -> None:
        folder = output(tmp_path, "output.docx")
        resolution = resolve_deliverables(["memo.docx"], folder)
        assert (resolution.unresolved, resolution.extra) == (("memo.docx",), ())

    def test_given_no_output_folder_when_resolved_then_everything_is_unresolved(
        self, tmp_path: Path
    ) -> None:
        resolution = resolve_deliverables(["memo.docx"], tmp_path / "output")
        assert resolution == DeliverableResolution(unresolved=("memo.docx",))
