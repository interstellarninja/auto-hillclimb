from __future__ import annotations

import pytest
from pydantic import JsonValue, ValidationError

from auto_hillclimb.core.errors import ClimbRefused
from auto_hillclimb.core.splits import assign_splits, check_split
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import SplitBy


def case(case_id: str, split: str = "full", **metadata: JsonValue) -> Case:
    return Case.model_validate({"id": case_id, "prompt": "p", "split": split, "metadata": metadata})


SEARCH = (
    case("e1", entity="acme", family="ltv"),
    case("e2", entity="birch", family="obligor"),
)


class TestSplitBy:
    def test_given_a_key_both_disjoint_and_stratified_when_declared_then_it_is_refused(
        self,
    ) -> None:
        with pytest.raises(ValidationError, match="both disjoint and stratified: entity"):
            SplitBy(disjoint=("entity",), stratify=("entity",))

    def test_given_no_key_when_declared_then_it_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="names no key"):
            SplitBy()


class TestCheckSplit:
    def test_given_disjoint_entities_and_shared_families_when_checked_then_it_passes(
        self,
    ) -> None:
        held = (case("h1", "held_out", entity="cedar", family="ltv"),)
        check_split(SEARCH, held, SplitBy(disjoint=("entity",), stratify=("family",)))

    def test_given_an_entity_on_both_sides_when_checked_then_the_leak_is_named(self) -> None:
        held = (case("h1", "held_out", entity="acme", family="ltv"),)
        with pytest.raises(ClimbRefused, match=r"entity 'acme' is in both .* e1 and h1"):
            check_split(SEARCH, held, SplitBy(disjoint=("entity",)))

    def test_given_a_list_valued_key_sharing_one_value_when_checked_then_it_leaks(
        self,
    ) -> None:
        held = (case("h1", "held_out", entity=["cedar", "birch"]),)
        with pytest.raises(ClimbRefused, match=r"entity 'birch' is in both .* e2 and h1"):
            check_split(SEARCH, held, SplitBy(disjoint=("entity",)))

    def test_given_a_held_out_family_the_search_lacks_when_checked_then_it_is_refused(
        self,
    ) -> None:
        held = (case("h1", "held_out", entity="cedar", family="sector"),)
        with pytest.raises(
            ClimbRefused, match=r"family 'sector' of held-out case h1 is in no search case"
        ):
            check_split(SEARCH, held, SplitBy(stratify=("family",)))

    def test_given_a_case_without_a_declared_key_when_checked_then_it_is_refused(
        self,
    ) -> None:
        held = (case("h1", "held_out", family="ltv"),)
        with pytest.raises(ClimbRefused, match="case h1 has no 'entity'"):
            check_split(SEARCH, held, SplitBy(disjoint=("entity",)))

    def test_given_a_synthetic_held_out_case_when_checked_then_it_is_refused_even_undeclared(
        self,
    ) -> None:
        held = (case("h1", "held_out", provenance="synthetic"),)
        with pytest.raises(ClimbRefused, match="held-out case h1 is synthetic"):
            check_split(SEARCH, held, None)

    def test_given_synthetic_search_cases_when_checked_then_they_are_allowed(self) -> None:
        search = (case("s1", provenance="synthetic"),)
        check_split(search, (case("h1", "held_out", provenance="recorded"),), None)


class TestAssignSplits:
    def test_given_groups_when_assigned_then_a_group_never_spans_both_sides(self) -> None:
        cases = tuple(
            case(f"c{i}", entity=f"e{i // 3}", family=("a", "b")[i % 2]) for i in range(24)
        )
        out = assign_splits(cases, SplitBy(disjoint=("entity",)), held_out_share=0.25, seed=0)
        sides: dict[str, set[str]] = {}
        for c in out:
            sides.setdefault(str(c.metadata["entity"]), set()).add(c.split)
        assert all(len(s) == 1 for s in sides.values())
        assert {c.id for c in out} == {c.id for c in cases}
        check_split(
            [c for c in out if c.split != "held_out"],
            [c for c in out if c.split == "held_out"],
            SplitBy(disjoint=("entity",)),
        )

    def test_given_the_same_cases_and_seed_when_assigned_twice_then_the_split_is_the_same(
        self,
    ) -> None:
        cases = tuple(case(f"c{i}", entity=f"e{i}") for i in range(10))
        by = SplitBy(disjoint=("entity",))
        first = assign_splits(cases, by, held_out_share=0.3, seed=7)
        assert first == assign_splits(cases, by, held_out_share=0.3, seed=7)
        assert sum(c.split == "held_out" for c in first) == 3

    def test_given_synthetic_cases_when_assigned_then_none_is_held_out(self) -> None:
        cases = tuple(case(f"c{i}", entity=f"e{i}", provenance="synthetic") for i in range(6))
        out = assign_splits(cases, SplitBy(disjoint=("entity",)), held_out_share=0.5, seed=0)
        assert {c.split for c in out} == {"full"}
