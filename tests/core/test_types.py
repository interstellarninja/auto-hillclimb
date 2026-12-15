from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from auto_hillclimb.core.types import (
    DEFAULT_VERIFIER_MARGINS,
    Arm,
    Binds,
    CaseInput,
    CaseResult,
    Climb,
    Environment,
    FailureRouting,
    FileChange,
    LedgerRow,
    Selection,
    Surface,
    WidenedFrom,
    arm_fingerprint,
)
from tests.support import make_climb


class TestSurface:
    surface = Surface(
        kind="config", root="/h", include=("prompt.txt", "skills/**/*.md", "a/*.yaml")
    )

    def test_given_a_listed_file_when_asked_then_it_is_inside(self) -> None:
        assert self.surface.contains("prompt.txt") is True

    def test_given_a_double_star_glob_when_asked_then_any_depth_is_inside(self) -> None:
        assert [
            self.surface.contains(p)
            for p in ("skills/a.md", "skills/x/y/a.md", "skills/a.txt", "other/skills/a.md")
        ] == [True, True, False, False]

    def test_given_a_single_star_glob_when_asked_then_it_stays_in_one_folder(self) -> None:
        assert [self.surface.contains(p) for p in ("a/b.yaml", "a/b/c.yaml")] == [True, False]

    def test_given_a_path_that_climbs_out_when_asked_then_it_is_outside(self) -> None:
        assert [
            self.surface.contains(p)
            for p in ("../prompt.txt", "skills/../../x.md", "/prompt.txt", "skills//a.md")
        ] == [False, False, False, False]

    def test_given_no_include_glob_when_built_then_it_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            Surface(kind="config", root="/h", include=())


class TestClimb:
    def test_given_two_equal_climbs_when_fingerprinted_then_the_hashes_match(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        assert climb.fingerprint() == climb.model_copy().fingerprint()
        assert len(climb.fingerprint()) == 64

    def test_given_a_changed_budget_when_fingerprinted_then_the_hash_changes(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        richer = climb.model_copy(
            update={"budget": climb.budget.model_copy(update={"cap_usd": 99.0})}
        )
        assert climb.fingerprint() != richer.fingerprint()

    def test_given_the_later_fields_at_their_defaults_when_fingerprinted_then_they_are_left_out(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        body = climb.model_dump(mode="json")
        assert (body.pop("noise_reading"), body.pop("control")) == ("repeat", True)
        assert (body.pop("judge_reasons"), body["surface"].pop("reference")) == (True, [])
        assert (body.pop("spike_gate_over_incumbent"), body.pop("spike_carries")) == (False, {})
        assert body.pop("comparison_slots") == []
        assert (body.pop("aggregate"), body.pop("group_key")) == ("mean", None)
        assert (body.pop("max_inconclusive_share"), body.pop("binds")) == (0.05, None)
        assert body.pop("quarantine") == {}
        assert (body.pop("verifier"), body.pop("verifier_margins")) == (None, {})
        assert (body.pop("failure_routing"), body.pop("carry_over")) == (None, None)
        assert body.pop("split_by") is None
        assert (body.pop("thresholds"), body.pop("win_rule")) == ([], "beat_incumbent")
        assert (body.pop("scope"), body.pop("harness"), body.pop("floor")) == ([], None, None)
        assert (body.pop("priors"), body.pop("reflect"), body.pop("compose")) == (False,) * 3
        assert body.pop("mode") == "workflow"
        assert body.pop("widened_from") is None
        assert (body.pop("user"), body.pop("user_options")) == ("golden", {})
        assert body.pop("max_axes_per_arm") == 1
        assert body.pop("id_scheme") == "epoch"
        # Hashed under the names they were first written with.
        body["arms_per_round"] = body.pop("arms_per_epoch")
        body["cheap_gate"] = body.pop("spike_gate")
        body["budget"]["max_rounds"] = body["budget"].pop("max_epochs")
        body["budget"]["rounds_cap_usd"] = body["budget"].pop("epochs_cap_usd")
        assert body["budget"].pop("classifier_estimate_usd") == 0.0
        caps = ("max_depth", "max_fan_out", "max_steps", "max_wall_s")
        assert [body["budget"].pop(c) for c in caps] == [None] * 4
        assert body["surface"].pop("components") == []
        earlier = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
        assert climb.fingerprint() == earlier

    def test_given_a_later_field_off_its_default_when_fingerprinted_then_the_hash_changes(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        single = climb.model_copy(update={"noise_reading": "none"})
        bare = climb.model_copy(update={"control": False})
        blind = climb.model_copy(update={"judge_reasons": False})
        surface = climb.surface.model_copy(update={"reference": ("notes/**",)})
        fingerprints = {
            climb.fingerprint(),
            single.fingerprint(),
            bare.fingerprint(),
            blind.fingerprint(),
            climb.model_copy(update={"surface": surface}).fingerprint(),
            climb.model_copy(update={"spike_gate_over_incumbent": True}).fingerprint(),
            climb.model_copy(update={"spike_carries": {"a3": ("a1", "a2")}}).fingerprint(),
            climb.model_copy(update={"comparison_slots": ("a4",)}).fingerprint(),
            climb.model_copy(update={"aggregate": "pass_hat_k"}).fingerprint(),
            climb.model_copy(update={"group_key": "rule"}).fingerprint(),
            climb.model_copy(update={"max_inconclusive_share": 0.0}).fingerprint(),
            climb.model_copy(update={"binds": Binds(fact="budget_reached")}).fingerprint(),
            climb.model_copy(update={"quarantine": {"c3": "a defect"}}).fingerprint(),
            climb.model_copy(update={"verifier": "test"}).fingerprint(),
            climb.model_copy(update={"verifier_margins": {"test": 0.01}}).fingerprint(),
            climb.model_copy(update={"failure_routing": FailureRouting()}).fingerprint(),
        }
        assert len(fingerprints) == 16

    def test_given_a_declared_climb_when_a_field_is_assigned_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        with pytest.raises(ValidationError):
            climb.reward_id = "other"  # type: ignore[misc]


class TestWidenedFrom:
    """A climb widened from a narrowed one runs every case or a strict superset of its cases."""

    def _climb(self, tmp: Path, case_ids: list[str]) -> Climb:
        body = make_climb(tmp).model_dump(mode="json")
        source = {"climb": "narrow", "arm_id": "e1-a1", "case_ids": ["c1", "c2"]}
        body.update(case_ids=case_ids, widened_from=source)
        return Climb.model_validate(body)

    @pytest.mark.parametrize("case_ids", [[], ["c1", "c2", "c3"]])
    def test_given_a_wider_case_set_when_declared_then_it_is_accepted(
        self, tmp_path: Path, case_ids: list[str]
    ) -> None:
        climb = self._climb(tmp_path, case_ids)
        assert (climb.widened_from, climb.case_ids) == (
            WidenedFrom(climb="narrow", arm_id="e1-a1", case_ids=("c1", "c2")),
            tuple(case_ids),
        )

    @pytest.mark.parametrize("case_ids", [["c1", "c2"], ["c1", "c3", "h1"], ["c3"]])
    def test_given_a_case_set_no_wider_when_declared_then_it_is_refused(
        self, tmp_path: Path, case_ids: list[str]
    ) -> None:
        with pytest.raises(ValidationError, match="case_ids must hold all of them and more"):
            self._climb(tmp_path, case_ids)

    def test_given_an_empty_source_case_set_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(ValidationError, match="at least 1 item"):
            WidenedFrom(climb="narrow", arm_id="e1-a1", case_ids=())

    def test_given_no_widened_from_when_fingerprinted_then_the_hash_is_as_before_the_field(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        body = climb.model_dump(mode="json")
        body.pop("widened_from")
        stored = Climb.model_validate(body)
        assert stored.fingerprint() == climb.fingerprint()
        widened = self._climb(tmp_path, [])
        assert widened.fingerprint() != climb.model_copy(update={"case_ids": ()}).fingerprint()


GOLDEN = Path(__file__).parent / "golden"


def _recorded(raw: object) -> str:
    """The fingerprint a run directory recorded: the hash of the declaration as written then."""
    return hashlib.sha256(json.dumps(raw, sort_keys=True).encode("utf-8")).hexdigest()


class TestFingerprintStability:
    """A field added to ``Climb`` with a default must be left out of the fingerprint at that
    default (``_LATER_FIELDS``), or every run directory written before it is refused on resume.
    """

    def test_given_the_earliest_climb_json_still_held_when_read_today_then_its_hash_holds(
        self,
    ) -> None:
        raw = json.loads((GOLDEN / "climb-earliest-held.json").read_text("utf-8"))
        assert _recorded(raw) == (
            "f610b5b2aa1f8dfa541630df2c256428703558518d348e2324e1a2205e2eedd4"
        )
        assert Climb.model_validate(raw).fingerprint() == _recorded(raw)

    @pytest.mark.xfail(
        strict=True,
        reason="min_effect and the budget's cell_ceiling_usd, baseline_cap_usd and "
        "epochs_cap_usd were added with defaults that are hashed, so a climb.json written "
        "before them no longer matches its recorded fingerprint and is refused on resume",
    )
    def test_given_a_climb_json_from_before_min_effect_when_read_today_then_its_hash_holds(
        self,
    ) -> None:
        raw = json.loads((GOLDEN / "climb-first-format.json").read_text("utf-8"))
        assert _recorded(raw) == (
            "c6bd28e89c9ae6123b9e1465675a487e21ed8c9fd7531eb2959d4c0a1ae27092"
        )
        assert Climb.model_validate(raw).fingerprint() == _recorded(raw)


class TestVerifierMargin:
    def test_given_no_declared_verifier_when_asked_for_its_margin_then_it_is_zero(
        self, tmp_path: Path
    ) -> None:
        assert make_climb(tmp_path).verifier_margin() == 0.0

    def test_given_each_verifier_class_when_asked_for_its_margin_then_the_default_is_given(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        assert {
            name: climb.model_copy(update={"verifier": name}).verifier_margin()
            for name in DEFAULT_VERIFIER_MARGINS
        } == {
            "test": 0.0,
            "code_check": 0.0,
            "judge_calibrated_blind": 0.02,
            "judge_calibrated_unblind": 0.05,
            "judge_uncalibrated": 0.1,
        }

    def test_given_a_declared_margin_for_the_class_when_asked_then_it_overrides_the_default(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path).model_copy(
            update={
                "verifier": "judge_uncalibrated",
                "verifier_margins": {"judge_uncalibrated": 0.2, "test": 0.5},
            }
        )
        assert climb.verifier_margin() == 0.2


class TestArmFingerprint:
    def test_given_the_same_files_in_another_order_when_hashed_then_it_is_the_same(self) -> None:
        a, b = FileChange(path="a", content="1"), FileChange(path="b", content=None)
        assert arm_fingerprint("p", (a, b)) == arm_fingerprint("p", (b, a))

    def test_given_another_parent_or_content_when_hashed_then_it_differs(self) -> None:
        a = FileChange(path="a", content="1")
        prints = {
            arm_fingerprint("p", (a,)),
            arm_fingerprint("q", (a,)),
            arm_fingerprint("p", (FileChange(path="a", content="2"),)),
            arm_fingerprint("p", (FileChange(path="a", content=None),)),
        }
        assert len(prints) == 4


class TestKeys:
    def test_given_a_case_result_when_keyed_then_it_is_arm_case_trial(self) -> None:
        result = CaseResult(
            arm_id="a", case_id="c", trial=2, route="capabilities", split="full", status="scored"
        )
        assert result.key == ("a", "c", 2)

    def test_given_a_epoch_row_and_a_finalise_row_when_keyed_then_they_differ(self) -> None:
        row = LedgerRow(
            arm_id="a",
            parent_id=None,
            kind="base",
            epoch=0,
            stage="baseline",
            status="scored",
            fingerprint="f",
        )
        assert row.key == ("a", False)
        assert row.model_copy(update={"stage": "finalise"}).key == ("a", True)

    def test_given_an_arm_when_asked_for_its_paths_then_they_are_its_files(self) -> None:
        arm = Arm(
            id="a",
            kind="candidate",
            fingerprint="f",
            files=(FileChange(path="x", content="1"), FileChange(path="y", content=None)),
        )
        assert arm.changed_paths == ("x", "y")


class TestTopology:
    def test_given_a_climb_naming_no_topology_when_read_then_it_is_a_race_with_the_same_hash(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        body = climb.model_dump(mode="json")
        del body["topology"]
        read = Climb.model_validate(body)
        assert (read.topology, read.fingerprint()) == ("race", climb.fingerprint())

    def test_given_another_topology_when_fingerprinted_then_the_hash_changes(
        self, tmp_path: Path
    ) -> None:
        climb = make_climb(tmp_path)
        hashes = {
            climb.model_copy(update={"topology": name}).fingerprint()
            for name in ("race", "line", "archive", "frontier")
        }
        assert len(hashes) == 4

    def test_given_an_unknown_topology_when_declared_then_it_is_refused(
        self, tmp_path: Path
    ) -> None:
        body = make_climb(tmp_path).model_dump(mode="json")
        with pytest.raises(ValidationError):
            Climb.model_validate({**body, "topology": "tree"})


class TestSelectionRecord:
    def test_given_a_selection_written_before_incumbent_id_when_read_then_it_is_none(
        self,
    ) -> None:
        written = {"epoch": 1, "base_id": "base", "winner_id": "e1-a1", "noise_reading": 0.0}
        assert Selection.model_validate(written).incumbent_id is None

    def test_given_a_selection_written_with_base_id_when_read_then_it_is_the_prior_incumbent(
        self,
    ) -> None:
        written = {"epoch": 2, "base_id": "e1-a1", "winner_id": None, "noise_reading": 0.1}
        selection = Selection.model_validate(written)
        assert (selection.prior_incumbent_id, selection.incumbent_id) == ("e1-a1", None)
        assert "base_id" not in selection.model_dump(mode="json")


class TestCaseInput:
    def test_given_the_old_environment_name_when_built_and_read_then_it_is_the_container(
        self,
    ) -> None:
        box = Environment(container="c1", workdir="/app")
        case = CaseInput.model_validate(
            {"case_id": "c", "prompt": "p", "workdir": "/w", "environment": box.model_dump()}
        )
        assert (case.container, case.environment) == (box, box)
