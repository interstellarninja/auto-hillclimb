from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from auto_hillclimb.adapters.common.deliverables import (
    OUTPUT_DIR,
    SOURCES_DIR,
    finish_docx,
    make_root,
    scrub,
    sweep_stale_roots,
    written,
)
from auto_hillclimb.adapters.common.trace import REDACTED

#: A process id no process has: far above any system's limit.
DEAD_PID = 99_999_999


def rendered(markdown: str, path: Path) -> None:
    path.write_text(f"RENDERED\n{markdown}", "utf-8")


class TestFinishDocx:
    def test_given_markdown_for_a_docx_when_finished_then_it_is_rendered_and_kept_aside(
        self, tmp_path: Path
    ) -> None:
        output = tmp_path / OUTPUT_DIR
        (output / "sub").mkdir(parents=True)
        (output / "sub" / "memo.docx.md").write_text("# Memo\n", "utf-8")
        (output / "plain.docx").write_text("text, not a package\n", "utf-8")
        (output / "real.docx").write_bytes(b"PK\x03\x04rest")
        (output / "notes.md").write_text("left alone\n", "utf-8")
        converted = finish_docx(tmp_path, rendered)
        assert converted == ["output/plain.docx", "output/sub/memo.docx"]
        assert (output / "sub" / "memo.docx").read_text("utf-8") == "RENDERED\n# Memo\n"
        assert not (output / "sub" / "memo.docx.md").exists()
        assert (tmp_path / SOURCES_DIR / "sub" / "memo.docx.md").read_text("utf-8") == "# Memo\n"
        assert (tmp_path / SOURCES_DIR / "plain.docx.md").read_text("utf-8") == (
            "text, not a package\n"
        )
        assert (output / "real.docx").read_bytes() == b"PK\x03\x04rest"
        assert (output / "notes.md").read_text("utf-8") == "left alone\n"

    def test_given_no_output_folder_when_finished_then_nothing_is_converted(
        self, tmp_path: Path
    ) -> None:
        assert finish_docx(tmp_path, rendered) == []


class TestScrub:
    def test_given_a_secret_in_output_and_sources_when_scrubbed_then_each_file_is_named(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / OUTPUT_DIR).mkdir()
        (tmp_path / SOURCES_DIR).mkdir()
        (tmp_path / OUTPUT_DIR / "a.txt").write_text("key=sk-secret-123\n", "utf-8")
        (tmp_path / OUTPUT_DIR / "b.txt").write_text("clean\n", "utf-8")
        (tmp_path / SOURCES_DIR / "c.md").write_text("sk-secret-123 and tok-0987654\n", "utf-8")
        (tmp_path / "trace.jsonl").write_text("sk-secret-123\n", "utf-8")
        changed = scrub(tmp_path, ("sk-secret-123", "tok-0987654"))
        assert changed == ["output/a.txt", "sources/c.md"]
        assert (tmp_path / OUTPUT_DIR / "a.txt").read_text("utf-8") == f"key={REDACTED}\n"
        assert (tmp_path / SOURCES_DIR / "c.md").read_text("utf-8") == (
            f"{REDACTED} and {REDACTED}\n"
        )
        assert (tmp_path / "trace.jsonl").read_text("utf-8") == "sk-secret-123\n"


class TestWritten:
    def test_given_files_under_output_when_listed_then_they_come_sorted_and_relative(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / OUTPUT_DIR / "z").mkdir(parents=True)
        (tmp_path / OUTPUT_DIR / "z" / "b.txt").write_text("", "utf-8")
        (tmp_path / OUTPUT_DIR / "a.txt").write_text("", "utf-8")
        (tmp_path / "elsewhere.txt").write_text("", "utf-8")
        assert written(tmp_path) == ("output/a.txt", "output/z/b.txt")

    def test_given_no_output_folder_when_listed_then_nothing(self, tmp_path: Path) -> None:
        assert written(tmp_path) == ()


class TestThrowawayRoot:
    def test_given_a_parent_when_made_then_the_root_is_owner_only_and_named_for_this_process(
        self, tmp_path: Path
    ) -> None:
        root = make_root(tmp_path, "ahc-test-", outside=(tmp_path / "run",))
        assert root.parent == tmp_path.resolve()
        assert root.name.startswith(f"ahc-test-{os.getpid()}-")
        assert stat.S_IMODE(root.stat().st_mode) == 0o700

    def test_given_a_parent_inside_the_run_dir_when_made_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        run = (tmp_path / "run").resolve()
        (run / "temp").mkdir(parents=True)
        with pytest.raises(ValueError) as caught:
            make_root(run / "temp", "ahc-test-", outside=(run,))
        assert str(caught.value) == (
            f"the throwaway root would be inside {run}: it must be outside the run directory, "
            "because it sits beside the key's process"
        )
        assert list((run / "temp").iterdir()) == []

    def test_given_dead_and_living_roots_when_swept_then_only_the_dead_go(
        self, tmp_path: Path
    ) -> None:
        dead = tmp_path / f"ahc-test-{DEAD_PID}-x"
        living = tmp_path / f"ahc-test-{os.getpid()}-y"
        other = tmp_path / f"ahc-other-{DEAD_PID}-z"
        odd = tmp_path / "ahc-test-notapid-w"
        for folder in (dead, living, other, odd):
            folder.mkdir()
        assert sweep_stale_roots(tmp_path, "ahc-test-") == [dead.name]
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
            [living.name, other.name, odd.name]
        )

    def test_given_a_stale_root_when_a_new_one_is_made_then_the_stale_one_is_swept(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / f"ahc-test-{DEAD_PID}-x").mkdir()
        root = make_root(tmp_path, "ahc-test-", outside=())
        assert [p.name for p in tmp_path.iterdir()] == [root.name]
