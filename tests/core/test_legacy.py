"""The one table of renamed names: an old key or value reads as the new one, a hash is taken
over the old spelling, and a directory keeps the file name it was written with."""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.core import legacy
from auto_hillclimb.core.legacy import Renamed, either_file, old_spelling, upgrade

ROWS = (
    Renamed("old_key", "new_key", "key", "Model"),
    Renamed("old_value", "new_value", "value", "Model", key="new_key"),
    Renamed("old.jsonl", "new.jsonl", "file", "a run directory"),
)


@pytest.fixture
def rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(legacy, "RENAMED", ROWS)


@pytest.mark.usefixtures("rows")
class TestUpgrade:
    def test_given_an_old_key_and_value_when_read_then_both_carry_the_new_names(self) -> None:
        assert upgrade("Model", {"old_key": "old_value", "other": 1}) == {
            "new_key": "new_value",
            "other": 1,
        }

    def test_given_another_model_when_read_then_nothing_is_moved(self) -> None:
        assert upgrade("Other", {"old_key": "old_value"}) == {"old_key": "old_value"}

    def test_given_both_spellings_of_one_key_when_read_then_it_is_refused(self) -> None:
        with pytest.raises(ValueError, match="holds both old_key"):
            upgrade("Model", {"old_key": 1, "new_key": 2})

    def test_given_a_value_that_is_not_a_body_when_read_then_it_is_left_alone(self) -> None:
        assert upgrade("Model", ["old_key"]) == ["old_key"]


@pytest.mark.usefixtures("rows")
class TestOldSpelling:
    def test_given_a_dump_with_new_names_when_spelled_old_then_keys_and_values_go_back(
        self,
    ) -> None:
        assert old_spelling("Model", {"new_key": "new_value", "other": 1}) == {
            "old_key": "old_value",
            "other": 1,
        }

    def test_given_a_epoch_trip_when_upgraded_and_spelled_old_then_it_is_unchanged(
        self,
    ) -> None:
        body = {"old_key": "old_value", "other": [1]}
        assert old_spelling("Model", upgrade("Model", body)) == body


@pytest.mark.usefixtures("rows")
class TestEitherFile:
    def test_given_only_the_old_file_when_asked_then_the_old_one_is_used(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "old.jsonl").write_text("")
        assert either_file(tmp_path, "new.jsonl") == tmp_path / "old.jsonl"

    def test_given_neither_file_when_asked_then_the_new_name_is_used(self, tmp_path: Path) -> None:
        assert either_file(tmp_path, "new.jsonl") == tmp_path / "new.jsonl"

    def test_given_both_files_when_asked_then_the_new_one_is_used(self, tmp_path: Path) -> None:
        (tmp_path / "old.jsonl").write_text("")
        (tmp_path / "new.jsonl").write_text("")
        assert either_file(tmp_path, "new.jsonl") == tmp_path / "new.jsonl"


class TestReadsOldNames:
    def test_given_a_subclass_of_a_renamed_model_when_read_then_the_old_key_still_reads(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(legacy, "RENAMED", (Renamed("old", "new", "key", "Parent"),))

        class Parent(legacy.ReadsOldNames):
            new: int = 0

        class Child(Parent):
            pass

        assert Child.model_validate({"old": 3}).new == 3


class TestCriterionPrefix:
    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("path:asked", "pattern:asked"),
            ("criterion:path:asked", "criterion:pattern:asked"),
            ("outcome:path", "outcome:path"),
            ("gate:path:x", "gate:path:x"),
            ("stopped", "blocked"),
            ("criterion:stopped", "criterion:blocked"),
        ],
    )
    def test_given_a_criterion_when_renamed_and_undone_then_both_ways_hold(
        self, old: str, new: str
    ) -> None:
        assert (legacy.new_criterion(old), legacy.old_criterion(new)) == (new, old)


class TestOptions:
    def test_given_an_old_option_of_an_adapter_when_read_and_hashed_then_both_ways_hold(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            legacy, "RENAMED", (Renamed("old", "new", "key", "bench benchmark_options"),)
        )
        body = {"benchmark": "bench", "benchmark_options": {"old": 1, "other": 2}}
        read = upgrade("Model", body)
        assert read == {"benchmark": "bench", "benchmark_options": {"new": 1, "other": 2}}
        assert old_spelling("Model", read) == body
        assert upgrade("Model", {"benchmark": "other", "benchmark_options": {"old": 1}}) == {
            "benchmark": "other",
            "benchmark_options": {"old": 1},
        }


class TestTable:
    def test_given_the_table_when_read_then_no_old_name_is_renamed_twice(self) -> None:
        olds = [(r.kind, r.where, r.key, r.old) for r in legacy.RENAMED]
        assert len(olds) == len(set(olds))

    def test_given_a_value_row_when_read_then_it_names_its_key(self) -> None:
        assert [r for r in legacy.RENAMED if r.kind == "value" and not r.key] == []
