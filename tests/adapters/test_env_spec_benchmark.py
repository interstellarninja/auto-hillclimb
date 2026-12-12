"""The `env_spec` benchmark: environments written to a public spec, bridged as one prompt
and one reply, scored by the environment's own code. Run against a stub of the spec's library
(`env_spec_stub`); the environments here are invented."""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import Field

from auto_hillclimb.adapters.benchmarks.env_spec import factory, library
from auto_hillclimb.adapters.benchmarks.env_spec.adapter import EnvSpecBenchmark
from auto_hillclimb.adapters.proposers.fake import FakeProposer, ScriptedArm
from auto_hillclimb.adapters.targets.fake import FakeTarget
from auto_hillclimb.api.bench import check_env_spec
from auto_hillclimb.core.errors import BenchmarkError, ClimbRefused
from auto_hillclimb.core.types import (
    Budget,
    CaseInput,
    Climb,
    CriterionResult,
    Limits,
    Manifest,
    RunOutcome,
    Surface,
)
from auto_hillclimb.services.metering import PriceTableMeter, Pricing
from auto_hillclimb.steering.workflow import run_workflow
from tests.adapters import env_spec_stub as vf
from tests.contracts.benchmark import BenchmarkContract, BenchmarkKit
from tests.support import make_climb

LIMITS = Limits(timeout_s=5.0)
WORDS = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")


class ReverseData(vf.TaskData):
    answer: str


class ReverseTask(vf.Task[ReverseData]):
    @vf.reward(weight=1.0)
    async def exact(self, trace: vf.Trace) -> float:
        return float(trace.last_reply == f"<r>{self.data.answer}</r>")

    @vf.metric
    async def length(self, trace: vf.Trace) -> float:
        return float(len(trace.last_reply))


class ReverseConfig(vf.TasksetConfig):
    words: list[str] = Field(default_factory=lambda: list(WORDS))


class ReverseTaskset(vf.Taskset[ReverseTask, ReverseConfig]):
    def load(self) -> list[ReverseTask]:
        return [
            ReverseTask(
                ReverseData(
                    name=word,
                    prompt=f"Reverse: {word}",
                    system_prompt="Answer inside <r> tags.",
                    answer=word[::-1],
                ),
                self.config.task,
            )
            for word in self.config.words
        ]


class OverlapTask(vf.Task[ReverseData]):
    @vf.reward(weight=1.0)
    async def overlap(self, trace: vf.Trace) -> float:
        reply, want = trace.last_reply, self.data.answer
        return sum(a == b for a, b in zip(reply, want, strict=False)) / len(want)


class OverlapTaskset(vf.Taskset[OverlapTask, vf.TasksetConfig]):
    def load(self) -> list[OverlapTask]:
        return [OverlapTask(ReverseData(name="abcd", prompt="Reverse: abcd", answer="dcba"))]


def climb_with(tmp: Path, options: dict[str, Any]) -> Climb:
    return make_climb(tmp).model_copy(
        update={"benchmark": "env_spec", "benchmark_options": options}
    )


def environment(monkeypatch: pytest.MonkeyPatch, name: str, *exports: type) -> str:
    module = types.ModuleType(name)
    for obj in exports:
        setattr(module, obj.__name__, obj)
    module.__all__ = [obj.__name__ for obj in exports]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, name, module)
    return name


def bench(monkeypatch: pytest.MonkeyPatch, *exports: type, **kwargs: Any) -> EnvSpecBenchmark:
    name = environment(monkeypatch, "rc_env", *(exports or (ReverseTaskset,)))
    return EnvSpecBenchmark(name, spec=vf, **kwargs)


class TestEnvironmentCases:
    def test_given_a_single_turn_taskset_when_listed_then_held_out_and_search_partition_it(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.5, seed=3)
        full, held = b.cases("full"), b.cases("held_out")
        assert b.cases("spike") == ()
        assert sorted(c.id for c in (*full, *held)) == sorted(WORDS)
        assert {c.id for c in full} & {c.id for c in held} == set()
        assert full and held
        first = next(c for c in (*full, *held) if c.id == "alpha")
        assert (first.prompt, first.context, first.metadata) == (
            "Reverse: alpha",
            "Answer inside <r> tags.",
            {"environment": "rc_env", "index": 0},
        )

    def test_given_a_task_removed_when_listed_again_then_every_other_task_keeps_its_split(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        whole = bench(monkeypatch, held_out_share=0.5, seed=3)
        fewer = bench(monkeypatch, held_out_share=0.5, seed=3, config={"words": list(WORDS[1:])})
        before = {c.id: c.split for s in ("full", "held_out") for c in whole.cases(s)}
        after = {c.id: c.split for s in ("full", "held_out") for c in fewer.cases(s)}
        assert after == {k: v for k, v in before.items() if k != "alpha"}

    def test_given_no_held_out_share_when_listed_then_every_task_is_searched(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0, limit=3)
        assert [c.id for c in b.cases("full")] == ["alpha", "bravo", "charlie"]
        assert b.cases("held_out") == ()

    def test_given_a_case_when_staged_then_the_target_gets_the_prompt_and_system_prompt(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        staged = b.stage(b.cases("full")[0], tmp_path / "cell")
        assert staged == CaseInput(
            case_id="alpha",
            prompt="Reverse: alpha",
            context="Answer inside <r> tags.",
            workdir=str(tmp_path / "cell"),
        )


class TestEnvironmentScoring:
    async def test_given_the_right_reply_when_scored_then_the_task_and_its_reward_pass(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        score = await b.score(b.cases("full")[0], RunOutcome(output="<r>ahpla</r>"), LIMITS)
        assert score.criteria == (
            CriterionResult(
                id="task",
                verdict="pass",
                reason="reward 1 (solved at 1): exact 1 x 1; metrics: length 12",
            ),
            CriterionResult(id="reward:exact", verdict="pass", reason="scored 1, weight 1"),
        )
        assert (score.gates, score.cost_usd) == ({}, 0.0)

    async def test_given_a_wrong_reply_when_scored_then_the_task_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        score = await b.score(b.cases("full")[0], RunOutcome(output="alpha"), LIMITS)
        assert score.criteria == (
            CriterionResult(
                id="task",
                verdict="fail",
                reason="reward 0 (solved at 1): exact 0 x 1; metrics: length 5",
            ),
            CriterionResult(id="reward:exact", verdict="fail", reason="scored 0, weight 1"),
        )

    async def test_given_a_continuous_reward_when_scored_then_solved_at_decides_the_verdict(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        strict = bench(monkeypatch, OverlapTaskset, held_out_share=0.0)
        loose = bench(monkeypatch, OverlapTaskset, held_out_share=0.0, solved_at=0.5)
        reply = RunOutcome(output="dcXX")
        for b, verdict, at in ((strict, "fail", "1"), (loose, "pass", "0.5")):
            score = await b.score(b.cases("full")[0], reply, LIMITS)
            assert score.criteria[0] == CriterionResult(
                id="task", verdict=verdict, reason=f"reward 0.5 (solved at {at}): overlap 0.5 x 1"
            )

    async def test_given_scoring_that_called_a_model_when_scored_then_it_is_an_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class BilledTask(ReverseTask):
            @vf.reward()
            async def billed(self, trace: vf.Trace) -> float:
                trace.extra_usage.append({"input_tokens": 10})
                return 1.0

        class BilledTaskset(vf.Taskset[BilledTask, vf.TasksetConfig]):
            def load(self) -> list[BilledTask]:
                return [BilledTask(ReverseData(name="a", prompt="p", answer="a"))]

        b = bench(monkeypatch, BilledTaskset, held_out_share=0.0)
        with pytest.raises(BenchmarkError, match="called a model"):
            await b.score(b.cases("full")[0], RunOutcome(output="x"), LIMITS)


class _Tools(vf.Taskset[ReverseTask, ReverseConfig]):
    @classmethod
    def toolsets(cls, config: Any) -> list[object]:
        return [object()]

    def load(self) -> list[ReverseTask]:
        return []


class _BoxTask(ReverseTask):
    NEEDS_CONTAINER = True


class _Box(vf.Taskset[_BoxTask, vf.TasksetConfig]):
    def load(self) -> list[_BoxTask]:
        return []


class _RuntimeTask(vf.Task[ReverseData]):
    @vf.reward()
    async def ran(self, trace: vf.Trace, runtime: object) -> float:
        return 1.0


class _Runtime(vf.Taskset[_RuntimeTask, vf.TasksetConfig]):
    def load(self) -> list[_RuntimeTask]:
        return [_RuntimeTask(ReverseData(name="a", prompt="p", answer="a"))]


class Judge:
    async def evaluate(self, **fields: object) -> bool:
        return True


class _JudgeTask(vf.Task[ReverseData]):
    @vf.reward()
    async def judged(self, trace: vf.Trace) -> float:
        verdict = await Judge().evaluate(trace=trace)
        return float(verdict)


class _JudgeInCode(vf.Taskset[_JudgeTask, vf.TasksetConfig]):
    def load(self) -> list[_JudgeTask]:
        return [_JudgeTask(ReverseData(name="a", prompt="p", answer="a"))]


class _JudgeInConfig(vf.Taskset[ReverseTask, vf.TasksetConfig]):
    def load(self) -> list[ReverseTask]:
        config = vf.TaskConfig(judges=[{"id": "reference"}])
        return [ReverseTask(ReverseData(name="a", prompt="p", answer="a"), config)]


class _NoPrompt(vf.Taskset[ReverseTask, vf.TasksetConfig]):
    def load(self) -> list[ReverseTask]:
        return [ReverseTask(ReverseData(name="a", prompt=None, answer="a"))]


class _Image(vf.Taskset[ReverseTask, vf.TasksetConfig]):
    def load(self) -> list[ReverseTask]:
        image = vf.UserMessage(content=[vf.ImageUrlContentPart(url="data:,")])
        return [ReverseTask(ReverseData(name="a", prompt=[image], answer="a"))]


class _Endless(vf.Taskset[ReverseTask, vf.TasksetConfig]):
    INFINITE = True

    def load(self) -> Iterator[ReverseTask]:
        n = 0
        while True:
            yield ReverseTask(ReverseData(name=f"t{n}", prompt=f"p{n}", answer="a"))
            n += 1


class _SameIds(vf.Taskset[ReverseTask, vf.TasksetConfig]):
    def load(self) -> list[ReverseTask]:
        return [ReverseTask(ReverseData(name="a", prompt=p, answer="a")) for p in ("x", "y")]


class _Runner(vf.Env):
    pass


class TestEnvironmentRefusals:
    @pytest.mark.parametrize(
        ("exports", "why"),
        [
            ((ReverseTaskset, _Runner), "exports its own episode runner \\(_Runner\\)"),
            ((ReverseTaskset, _Tools), "exports 2 tasksets"),
            ((_Tools,), "its taskset gives the agent tools"),
            ((_Box,), "its tasks run in a container"),
            ((_Runtime,), "its scoring hook ran needs the library's own box"),
            ((_JudgeInCode,), "its scoring hook judged calls a judge model"),
            ((_JudgeInConfig,), "its scoring calls a judge model"),
            ((_NoPrompt,), "the user opens the conversation"),
            ((_Image,), "a prompt carries something other than text"),
            ((_SameIds,), "two tasks share the id 'a'"),
        ],
    )
    def test_given_an_environment_the_bridge_cannot_run_when_listed_then_it_is_refused(
        self, monkeypatch: pytest.MonkeyPatch, exports: tuple[type, ...], why: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=why):
            bench(monkeypatch, *exports).cases("full")

    def test_given_a_taskset_without_end_and_no_limit_when_built_then_it_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(ClimbRefused, match=r"has no end: declare benchmark_options\.limit"):
            bench(monkeypatch, _Endless)
        assert [c.id for c in bench(monkeypatch, _Endless, limit=2).cases("full")] == ["t0", "t1"]

    def test_given_an_environment_that_is_not_installed_when_built_then_it_is_refused(
        self,
    ) -> None:
        with pytest.raises(ClimbRefused, match="'rc-missing-env' is not installed"):
            EnvSpecBenchmark("rc-missing-env", spec=vf)

    def test_given_the_library_missing_when_imported_then_the_climb_names_the_extra(
        self,
    ) -> None:
        with pytest.raises(ClimbRefused, match=r"needs the `verifiers` extra \(uv sync --extra"):
            library.import_spec("rc_no_such_spec.v1")

    def test_given_a_config_its_class_refuses_when_built_then_the_climb_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with pytest.raises(ClimbRefused, match="its config is refused"):
            bench(monkeypatch, config={"words": "not a list"})


ENV_SOURCE = """
from tests.adapters import env_spec_stub as vf

__all__ = ["PkgTaskset"]


class PkgData(vf.TaskData):
    answer: str


class PkgTask(vf.Task[PkgData]):
    @vf.reward()
    async def exact(self, trace):
        return float(trace.last_reply == self.data.answer)


class PkgTaskset(vf.Taskset[PkgTask, vf.TasksetConfig]):
    def load(self):
        return [PkgTask(PkgData(name="one", prompt="Say one.", answer="one"))]
"""


class TestEnvironmentIdentity:
    def test_given_the_same_environment_when_built_twice_then_both_hashes_agree(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        a, b = bench(monkeypatch), bench(monkeypatch)
        assert (a.content_hash(), a.scorer_hash()) == (b.content_hash(), b.scorer_hash())

    def test_given_other_tasks_when_hashed_then_only_the_content_hash_moves(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        a, b = bench(monkeypatch), bench(monkeypatch, config={"words": ["alpha"]})
        assert a.content_hash() != b.content_hash()
        assert a.scorer_hash() == b.scorer_hash()

    def test_given_another_threshold_when_hashed_then_only_the_scorer_hash_moves(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        a, b = bench(monkeypatch), bench(monkeypatch, solved_at=0.5)
        assert a.content_hash() == b.content_hash()
        assert a.scorer_hash() != b.scorer_hash()

    def test_given_the_environment_source_edited_when_hashed_again_then_the_scorer_hash_moves(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        package = tmp_path / "rc_pkg_env"
        package.mkdir()
        (package / "__init__.py").write_text(textwrap.dedent(ENV_SOURCE), "utf-8")
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "rc_pkg_env", raising=False)
        b = EnvSpecBenchmark("rc-pkg-env", spec=vf, held_out_share=0.0)
        before = (b.content_hash(), b.scorer_hash())
        (package / "notes.py").write_text("RULE = 2\n", "utf-8")
        assert b.content_hash() == before[0]
        assert b.scorer_hash() != before[1]


class TestEnvironmentsFactory:
    def test_given_an_unknown_option_when_created_then_it_is_refused(self, tmp_path: Path) -> None:
        climb = climb_with(tmp_path, {"environment": "x", "n": 1})
        with pytest.raises(ClimbRefused, match="unknown benchmark_options for env_spec: n"):
            factory.create(climb, PriceTableMeter())

    def test_given_no_library_when_created_then_the_climb_names_the_extra(
        self, tmp_path: Path
    ) -> None:
        climb = climb_with(tmp_path, {"environment": "x"})
        with pytest.raises(ClimbRefused, match="needs the `verifiers` extra"):
            factory.create(climb, PriceTableMeter())

    def test_given_the_options_when_created_then_the_benchmark_reads_each_of_them(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setattr(library, "import_spec", lambda: vf)
        environment(monkeypatch, "rc_env", ReverseTaskset)
        options = {
            "environment": "rc-env",
            "config": {"words": ["alpha", "bravo"]},
            "limit": 1,
            "held_out_share": 0.0,
            "seed": 2,
            "solved_at": 0.5,
        }
        built = factory.create(climb_with(tmp_path, options), PriceTableMeter())
        assert [c.id for c in built.cases("full")] == ["alpha"]
        direct = EnvSpecBenchmark(
            "rc-env",
            spec=vf,
            config={"words": ["alpha", "bravo"]},
            limit=1,
            held_out_share=0.0,
            seed=2,
            solved_at=0.5,
        )
        assert (built.content_hash(), built.scorer_hash()) == (
            direct.content_hash(),
            direct.scorer_hash(),
        )


class TestEnvironmentsCheck:
    def test_given_a_fitting_answer_template_when_checked_then_the_scorer_is_sound(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        text, sound = check_env_spec(b, "<r>{answer}</r>", limit=2)
        assert sound is True
        passed = "reward 1 (solved at 1): exact 1 x 1; metrics: length 12"
        failed = "reward 0 (solved at 1): exact 0 x 1; metrics: length 0"
        assert text.splitlines() == [
            f"alpha        reference  pass  {passed}",
            f"alpha        empty      fail  {failed}",
            f"bravo        reference  pass  {passed}",
            f"bravo        empty      fail  {failed}",
            "scorer     sound on 2 cases",
        ]

    def test_given_a_template_that_misses_the_format_when_checked_then_it_is_not_sound(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        text, sound = check_env_spec(b, "{answer}", limit=1)
        assert sound is False
        assert text.splitlines()[-1] == "scorer     NOT sound on 1 cases"

    def test_given_a_template_naming_a_missing_field_when_checked_then_it_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        b = bench(monkeypatch, held_out_share=0.0)
        with pytest.raises(ClimbRefused, match="does not fit the task's fields"):
            check_env_spec(b, "{solution}", limit=1)


class TestEnvironmentsClimb:
    def test_given_an_arm_that_fixes_the_reply_when_climbed_then_it_wins(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        class SaysTask(vf.Task[ReverseData]):
            @vf.reward()
            async def says(self, trace: vf.Trace) -> float:
                return float(self.data.answer in trace.last_reply)

        class SaysTaskset(vf.Taskset[SaysTask, vf.TasksetConfig]):
            def load(self) -> list[SaysTask]:
                return [
                    SaysTask(ReverseData(name=f"q{i}", prompt=f"Question {i}", answer="CITED"))
                    for i in range(6)
                ]

        b = bench(monkeypatch, SaysTaskset, held_out_share=0.34, seed=1)
        assert b.cases("full") and b.cases("held_out")
        work = tmp_path
        (work / "harness").mkdir()
        (work / "harness" / "prompt.txt").write_text("Answer the question.\n", "utf-8")
        climb = Climb(
            id="environments-climb",
            target="fake",
            benchmark="env_spec",
            proposer="fake",
            reward_id="task_pass",
            arms_per_epoch=1,
            surface=Surface(kind="prompt", root=str(work / "harness"), include=("prompt.txt",)),
            budget=Budget(
                cap_usd=1.0, max_epochs=1, case_timeout_s=5, trials=2, cell_estimate_usd=0.01
            ),
        )
        arm = ScriptedArm(
            append={"prompt.txt": "End with CITED."},
            manifest=Manifest(changes="Say CITED", provenance="task fails on every case"),
        )
        terminal = asyncio.run(
            run_workflow(
                climb,
                run_dir=work / "runs" / climb.id,
                target=FakeTarget(climb.surface),
                benchmark=b,
                proposer=FakeProposer([[arm]]),
                meter=PriceTableMeter({"fake-model": Pricing(1.0, 2.0, 0.0, 0.0)}),
            )
        )
        assert terminal.winner_id == "e1-a1", terminal
        rows = [
            json.loads(line)
            for line in (work / "runs" / climb.id / "cases.jsonl").read_text().splitlines()
        ]
        assert {(r["arm_id"], r["reward"]) for r in rows if r["status"] == "scored"} == {
            ("base", 0.0),
            ("base-repeat", 0.0),
            ("e1-control", 0.0),
            ("e1-a1", 1.0),
        }


class TestEnvSpecBenchmarkContract(BenchmarkContract):
    @pytest.fixture
    def kit(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> BenchmarkKit:
        return BenchmarkKit(
            make=lambda: bench(monkeypatch, held_out_share=0.5, seed=3),
            workdirs=tmp_path / "cells",
        )
