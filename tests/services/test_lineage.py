from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.core.types import BASE_ARM_ID, Arm, FileChange, Surface
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.lineage import (
    ancestor_ids,
    lineage,
    lineage_files,
    surface_paths,
)


def _arm(arm_id: str, parent: str | None, **files: str | None) -> Arm:
    changes = tuple(FileChange(path=p.replace("_", ".", 1), content=c) for p, c in files.items())
    return Arm(id=arm_id, parent_id=parent, kind="candidate", files=changes, fingerprint=arm_id)


def _ledger(tmp_path: Path, *arms: Arm) -> FileLedger:
    ledger = FileLedger(tmp_path / "run")
    for arm in (Arm(id=BASE_ARM_ID, kind="base", fingerprint="b"), *arms):
        ledger.save_arm(arm)
    return ledger


class TestLineage:
    def test_given_a_chain_of_arms_when_walked_then_it_is_base_first_without_the_base(
        self, tmp_path: Path
    ) -> None:
        ledger = _ledger(tmp_path, _arm("e1-a1", BASE_ARM_ID), _arm("e2-a1", "e1-a1"))
        assert [a.id for a in lineage(ledger, "e2-a1")] == ["e1-a1", "e2-a1"]
        assert ancestor_ids(ledger, "e2-a1") == ["e2-a1", "e1-a1"]
        assert lineage(ledger, BASE_ARM_ID) == []

    def test_given_arms_that_name_each_other_when_walked_then_the_walk_ends(
        self, tmp_path: Path
    ) -> None:
        ledger = _ledger(tmp_path, _arm("x", "y"), _arm("y", "x"))
        assert ancestor_ids(ledger, "x") == ["x", "y"]

    def test_given_a_lineage_when_its_files_are_read_then_the_latest_change_of_each_wins(
        self, tmp_path: Path
    ) -> None:
        ledger = _ledger(
            tmp_path,
            _arm("e1-a1", BASE_ARM_ID, prompt_txt="one", notes_md="kept"),
            _arm("e2-a1", "e1-a1", prompt_txt="two", notes_md=None),
        )
        assert lineage_files(ledger, "e2-a1") == {"prompt.txt": "two", "notes.md": None}


class TestSurfacePaths:
    def test_given_a_folder_when_read_then_only_surface_files_are_listed_in_path_order(
        self, tmp_path: Path
    ) -> None:
        (tmp_path / "b.txt").write_text("b")
        (tmp_path / "a.txt").write_text("a")
        (tmp_path / "skip.md").write_text("x")
        surface = Surface(kind="prompt", root=str(tmp_path), include=("*.txt",))
        assert surface_paths(tmp_path, surface) == {
            "a.txt": tmp_path / "a.txt",
            "b.txt": tmp_path / "b.txt",
        }


class TestIncumbentTreeOfABuiltBase:
    """A source surface (hermes's ``hermes-src/``) is laid by the target into each variant;
    the declaration's surface root does not hold it. The base a release diffs against is the
    base the climb built and scored."""

    async def test_given_a_surface_root_without_the_files_when_read_then_the_built_base_is_used(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.engine.checks import surface_hash
        from auto_hillclimb.services.lineage import incumbent_tree
        from tests.support import make_climb, run_climb

        climb = make_climb(tmp_path)
        run = tmp_path / "run"
        terminal = await run_climb(climb, run)
        assert terminal.winner_id is not None
        built = (run / "variants" / BASE_ARM_ID / "prompt.txt").read_text("utf-8")
        # The declaration's root no longer holds the surface file, as a source surface's home.
        root = Path(climb.surface.root)
        for path in surface_paths(root, climb.surface).values():
            path.unlink()
        ledger = FileLedger(run)
        ledger.save_state(
            ledger.load_state().model_copy(update={"base_hash": surface_hash(climb.surface)})
        )
        base, files = incumbent_tree(run, terminal.winner_id, surface_hash=surface_hash)
        assert base == {"prompt.txt": built}
        assert files["prompt.txt"] != built

    async def test_given_recorded_sources_when_one_changed_then_the_release_is_refused(
        self, tmp_path: Path
    ) -> None:
        from auto_hillclimb.engine.checks import surface_hash
        from auto_hillclimb.services.decisions import DecisionRefused
        from auto_hillclimb.services.lineage import incumbent_tree
        from tests.support import make_climb, run_climb

        climb = make_climb(tmp_path)
        run = tmp_path / "run"
        terminal = await run_climb(climb, run)
        # Where the climb read its base, as a target with a second source records it.
        export = tmp_path / "export"
        export.mkdir()
        (export / "loop.py").write_text("NOTICE = 1\n", "utf-8")
        surface = climb.surface.model_copy(update={"include": ("prompt.txt", "src/*.py")})
        sources = {"": Path(climb.surface.root), "src": export}
        ledger = FileLedger(run)
        (run / "climb.json").write_text(
            climb.model_copy(update={"surface": surface}).model_dump_json(), "utf-8"
        )
        ledger.save_state(
            ledger.load_state().model_copy(
                update={
                    "base_hash": surface_hash(surface, sources),
                    "base_sources": {k: str(v) for k, v in sources.items()},
                }
            )
        )
        incumbent_tree(run, terminal.winner_id, surface_hash=surface_hash)
        (export / "loop.py").write_text("NOTICE = 2\n", "utf-8")
        with pytest.raises(DecisionRefused, match="the base's surface changed"):
            incumbent_tree(run, terminal.winner_id, surface_hash=surface_hash)
