"""The ``rlm`` target, offline: a scripted model in the root's and the sub-model's seats, the
real REPL child, and the engine's real `CellCalls` metering every call. No key that works, no
network, no spend."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import ClassVar

import pytest

from auto_hillclimb.adapters.common.probe import FAKE_KEY
from auto_hillclimb.adapters.common.process import alive, seatbelt_available
from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.adapters.targets.rlm import RlmTarget, code_blocks, create, final_answer
from auto_hillclimb.adapters.targets.rlm.client import AnthropicModel
from auto_hillclimb.adapters.targets.rlm.repl import (
    REPL_ROOT_PREFIX,
    Repl,
    confined_argv,
    repl_profile,
)
from auto_hillclimb.core.errors import ClimbRefused, TargetError
from auto_hillclimb.core.loop import NestedReply
from auto_hillclimb.core.types import (
    Arm,
    Budget,
    CaseInput,
    Climb,
    FileChange,
    Limits,
    Surface,
    UsageRow,
)
from auto_hillclimb.engine.runner import CellCalls
from auto_hillclimb.services.ledger import FileLedger
from auto_hillclimb.services.metering import PriceTableMeter

EXAMPLE = Path(__file__).parents[2] / "examples" / "rlm" / "harness"
ROOT = "claude-sonnet-5-5"
SUB = "claude-haiku-5-5"
KEY = ("base", "c1", 0)
CONTEXT = "\n".join(f"line {i}: {'needle 7319' if i == 4321 else 'hay'}" for i in range(6000))
SANDBOXES = ["none", *(["seatbelt"] if seatbelt_available() else [])]


class Scripted:
    """The root's replies in order, and one reply for every sub-call; each call reports 1,000
    input and 100 output tokens."""

    def __init__(self, root: Sequence[str], sub: str = "sub says 7319") -> None:
        self._root = list(root)
        self._sub = sub
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self,
        *,
        model: str,
        system: str,
        messages: Sequence[Mapping[str, str]],
        max_tokens: int,
    ) -> NestedReply:
        self.calls.append((model, messages[-1]["content"]))
        text = self._root.pop(0) if model == ROOT else self._sub
        usage = UsageRow(model=model, input_tokens=1_000, output_tokens=100)
        return NestedReply(text=text, usage=(usage,))


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.home = tmp / "home"
        shutil.copytree(EXAMPLE, self.home)
        self.run = tmp / "run"
        self.workdir = tmp / "work"
        self.workdir.mkdir()
        self.temp = tmp / "temp"
        self.temp.mkdir()
        self.outside = tmp / "secret.txt"
        self.outside.write_text("not for the REPL", "utf-8")

    def surface(self) -> Surface:
        return Surface(
            kind="rlm_harness", root=str(self.home), include=("instruction.md", "config.yaml")
        )

    def target(self, client: object, sandbox: str = "none") -> RlmTarget:
        return RlmTarget(
            self.surface(),
            PriceTableMeter(),
            model=ROOT,
            sub_model=SUB,
            sandbox=sandbox,  # type: ignore[arg-type]
            temp_parent=self.temp,
            client=client,  # type: ignore[arg-type]
        )

    def calls(self, ceiling: float = 1.0, **caps: int) -> CellCalls:
        return CellCalls(
            KEY,
            ceiling=ceiling,
            limits=Limits(timeout_s=60.0, **caps),
            meter=PriceTableMeter(),
            ledger=FileLedger(self.run),
        )

    async def loop(
        self, client: object, sandbox: str = "none", calls: CellCalls | None = None
    ) -> tuple[str, dict[str, object]]:
        target = self.target(client, sandbox)
        variant = await target.build(
            self.home, Arm(id="base", kind="base", fingerprint="f"), self.tmp / "variant"
        )
        case = CaseInput(
            case_id="c1",
            prompt="Which number is next to the needle?",
            context=CONTEXT,
            workdir=str(self.workdir),
        )
        outcome = await target.run_loop(
            variant, case, Limits(timeout_s=60.0), calls or self.calls()
        )
        return outcome.output, dict(outcome.facts)

    def nested(self) -> list[tuple[str, str | None, int, str]]:
        return [
            (r.call_id, r.parent_id, r.depth, r.status) for r in FileLedger(self.run).nested(KEY)
        ]

    def left(self) -> list[str]:
        return sorted(p.name for p in self.temp.iterdir() if p.name.startswith(REPL_ROOT_PREFIX))


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


SEARCH = [
    "Look first.\n```repl\nprint(len(context)); print(context[:20])\n```",
    "```repl\nhit = [l for l in context.splitlines() if 'needle' in l][0]\n"
    "ans = llm_query('What number is in: ' + hit)\nprint(ans)\n```",
    "Done.\nFINAL_VAR(ans)",
]


class TestTheConvention:
    def test_given_a_reply_when_read_then_code_and_the_final_answer_are_found(self) -> None:
        reply = "x\n```repl\na = 1\n```\n```repl\nprint(a)\n```\nFINAL(it is (7))\n"
        assert code_blocks(reply) == ["a = 1", "print(a)"]
        assert final_answer(reply) == ("text", "it is (7)")
        assert final_answer("FINAL_VAR(ans)") == ("var", "ans")
        assert final_answer("```repl\nFINAL(x)\n```") is None
        assert final_answer("we will call FINAL(x) later") is None


class TestTheLoop:
    @pytest.mark.parametrize("sandbox", SANDBOXES)
    async def test_given_a_search_when_run_then_every_call_is_metered_with_its_depth(
        self, world: World, sandbox: str
    ) -> None:
        model = Scripted(SEARCH)
        output, facts = await world.loop(model, sandbox)
        assert output == "sub says 7319"
        assert world.nested() == [
            ("1", None, 1, "settled"),
            ("2", None, 1, "settled"),
            ("2.1", "2", 2, "settled"),
            ("3", None, 1, "settled"),
        ]
        assert model.calls[2] == (SUB, "What number is in: line 4321: needle 7319")
        # The root sees the context's length, never the context.
        assert all(CONTEXT not in said for _, said in model.calls)
        assert model.calls[1][1].startswith("88897\nline 0: hay")
        assert {k: facts[k] for k in ("iterations", "final_given", "steps", "tool_errors")} == {
            "iterations": 3,
            "final_given": True,
            "steps": 2,
            "tool_errors": 0,
        }
        assert world.left() == []

    async def test_given_a_final_line_when_given_then_it_is_the_answer(self, world: World) -> None:
        output, facts = await world.loop(Scripted(["FINAL(7319)"]))
        assert (output, facts["iterations"], facts["final_given"]) == ("7319", 1, True)

    async def test_given_a_fan_out_cap_when_code_asks_twice_then_the_loop_stops(
        self, world: World
    ) -> None:
        asks = "```repl\na = llm_query('one')\nb = llm_query('two')\n```"
        model = Scripted([asks, "FINAL(never)"])
        output, facts = await world.loop(model, calls=world.calls(max_fan_out=1))
        assert output == ""
        assert facts["final_given"] is False
        assert world.nested() == [
            ("1", None, 1, "settled"),
            ("1.1", "1", 2, "settled"),
            ("1.2", "1", 2, "refused"),
        ]
        assert world.left() == []

    async def test_given_code_that_never_ends_when_run_then_the_repl_is_replaced(
        self, world: World
    ) -> None:
        (world.home / "config.yaml").write_text(
            "max_iterations: 3\noutput_chars: 4000\nmax_output_tokens: 2000\nexec_timeout_s: 1\n"
        )
        spin = "```repl\nwhile True:\n    pass\n```"
        model = Scripted([spin, "```repl\nprint(len(context))\n```", "FINAL(ok)"])
        output, facts = await world.loop(model)
        assert output == "ok"
        assert "the code ran past 1s and the REPL was ended" in model.calls[1][1]
        assert model.calls[2][1] == "88897"
        assert (facts["tool_errors"], facts["recovered_from_tool_error"]) == (1, True)


class TestTheCaseFolder:
    @pytest.mark.parametrize("sandbox", SANDBOXES)
    async def test_given_a_run_when_the_repl_lists_its_folder_then_it_holds_no_loop_file(
        self, world: World, sandbox: str
    ) -> None:
        # The trace is written before the REPL starts, beside the case folder, not in it.
        listing = "```repl\nimport os\nprint(sorted(os.listdir('.')))\n```"
        model = Scripted([listing, "FINAL(ok)"])
        output, _ = await world.loop(model, sandbox)
        assert output == "ok"
        assert model.calls[1][1] == "[]"
        assert trace_file(world.workdir).is_file()
        assert not (world.workdir / "trace.jsonl").exists()


class TestTheReplIsConfined:
    ATTEMPTS: ClassVar[dict[str, str]] = {
        "socket": "import socket\nsocket.create_connection(('127.0.0.1', 9), 1)",
        "raw_socket": "__import__('_socket').socket()",
        "read_outside": "open({outside!r}).read()",
        "write_outside": "open({write!r}, 'w').write('x')",
        "list_outside": "import os\nos.listdir({folder!r})",
        "process": "import os\nos.system('true')",
        "spawn": "import subprocess\nsubprocess.run(['true'])",
        "ctypes": "import ctypes",
        "read_inside": "open('mine.txt', 'w').write('x')\nprint(open('mine.txt').read())",
        "environment": "import os\nprint(sorted(n for n in os.environ if 'KEY' in n))",
    }

    @pytest.mark.parametrize("sandbox", SANDBOXES)
    async def test_given_code_that_reaches_out_when_run_then_only_the_case_folder_is_reached(
        self, world: World, sandbox: str
    ) -> None:
        repl = await Repl.start(
            world.workdir, "ctx", confined=sandbox == "seatbelt", temp_parent=world.temp
        )

        async def never(prompt: str) -> str:
            raise AssertionError("no model call here")

        said: dict[str, str] = {}
        try:
            for name, code in self.ATTEMPTS.items():
                result = await repl.run(
                    code.format(
                        outside=str(world.outside),
                        write=str(world.tmp / "written.txt"),
                        folder=str(world.tmp),
                    ),
                    never,
                    timeout_s=10.0,
                )
                said[name] = result.stdout.strip() if result.error is None else "refused"
        finally:
            await repl.close()
        reached = {"read_inside": "x", "environment": "[]"}
        assert said == {name: "refused" for name in self.ATTEMPTS if name not in reached} | reached
        assert not (world.tmp / "written.txt").exists()
        assert alive(repl.pid) is False
        assert world.left() == []

    @pytest.mark.skipif(not seatbelt_available(), reason="the macOS sandbox is not here")
    def test_given_the_outer_wall_alone_when_code_reaches_out_then_the_kernel_refuses(
        self, world: World
    ) -> None:
        probe = (
            "import socket, sys\n"
            "said = []\n"
            "try:\n    socket.create_connection(('1.1.1.1', 443), 2); said.append('net')\n"
            "except OSError: said.append('no net')\n"
            f"try:\n    open({str(world.outside)!r}).read(); said.append('read')\n"
            "except OSError: said.append('no read')\n"
            f"try:\n    open({str(world.tmp / 'x.txt')!r}, 'w'); said.append('write')\n"
            "except OSError: said.append('no write')\n"
            "import subprocess\n"
            "try:\n    subprocess.run(['/bin/echo']); said.append('exec')\n"
            "except OSError: said.append('no exec')\n"
            "print(' '.join(said))\n"
        )
        root = world.temp / "outer"
        root.mkdir()
        program = Path(os.path.realpath(sys.executable))
        argv = confined_argv(
            [str(program), "-I", "-S", "-c", probe], world.workdir.resolve(), root, program
        )
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30, env={})
        assert done.stdout.strip() == "no net no read no write no exec"


class _Refusing:
    """An SDK client whose every call is refused as a provider refuses an unknown key."""

    class _Refused(Exception):
        status_code = 401

    class _Messages:
        async def create(self, **kwargs: object) -> object:
            raise _Refusing._Refused("Error code: 401 - invalid x-api-key")

    messages = _Messages()


class TestFakeKeyProbe:
    async def test_given_a_key_the_provider_refuses_when_run_then_nothing_is_spent_or_left(
        self, world: World
    ) -> None:
        with pytest.raises(TargetError, match="401 - invalid x-api-key"):
            await world.loop(AnthropicModel(FAKE_KEY, client=_Refusing()))
        assert [(r.status, r.cost_usd) for r in FileLedger(world.run).nested(KEY)] == [
            ("failed", 0.0)
        ]
        assert world.left() == []
        for path in (world.run, world.workdir):
            for file in path.rglob("*"):
                if file.is_file():
                    assert FAKE_KEY not in file.read_text("utf-8", "replace")
        trace = trace_file(world.workdir).read_text("utf-8")
        pid = int(trace.split('"pid": ')[1].split(",")[0])
        assert alive(pid) is False

    async def test_given_no_key_when_run_then_it_is_refused_before_any_call(
        self, world: World
    ) -> None:
        target = RlmTarget(world.surface(), PriceTableMeter(), model=ROOT, environ={})
        variant = await target.build(
            world.home, Arm(id="base", kind="base", fingerprint="f"), world.tmp / "v"
        )
        case = CaseInput(case_id="c1", prompt="q", context="c", workdir=str(world.workdir))
        with pytest.raises(TargetError, match="ANTHROPIC_API_KEY is not set") as refused:
            await target.run_loop(variant, case, Limits(timeout_s=5.0), world.calls())
        assert refused.value.usage == ()
        assert FileLedger(world.run).nested(KEY) == []


class TestDeclared:
    def _climb(self, world: World, **options: object) -> Climb:
        return Climb(
            id="rlm",
            target="rlm",
            mode="auto",
            surface=world.surface(),
            benchmark="episodes",
            proposer="fake",
            reward_id="task_pass",
            budget=Budget(cap_usd=1.0, max_epochs=1, case_timeout_s=60, cell_estimate_usd=0.1),
            target_options={"model": ROOT, **options},
        )

    def test_given_the_target_when_asked_then_it_runs_auto_only_with_two_components(
        self, world: World
    ) -> None:
        target = create(self._climb(world, sub_model=SUB), PriceTableMeter())
        assert target.modes() == frozenset({"auto"})
        assert [(c.name, c.axis) for c in target.components()] == [
            ("instruction", "instruction"),
            ("loop", "config"),
        ]
        assert target.models == (ROOT, SUB)

    @pytest.mark.parametrize(
        ("options", "refusal"),
        [
            ({"temperature": 1}, "unknown target_options for rlm: temperature"),
            ({"sub_model": "gpt-6-luna"}, "is not a model of anthropic"),
            ({"sandbox": "docker"}, "target_options.sandbox is auto, seatbelt or none"),
        ],
    )
    def test_given_an_option_it_cannot_take_when_created_then_it_is_refused(
        self, world: World, options: dict[str, object], refusal: str
    ) -> None:
        with pytest.raises(ClimbRefused, match=refusal):
            create(self._climb(world, **options), PriceTableMeter())

    async def test_given_workflow_when_a_case_is_run_then_it_is_refused_at_no_cost(
        self, world: World
    ) -> None:
        target = world.target(Scripted([]))
        variant = await target.build(
            world.home, Arm(id="base", kind="base", fingerprint="f"), world.tmp / "v"
        )
        case = CaseInput(case_id="c1", prompt="q", workdir=str(world.workdir))
        with pytest.raises(TargetError, match="runs in mode auto only") as refused:
            await target.run_case(variant, case, Limits(timeout_s=5.0))
        assert refused.value.usage == ()

    async def test_given_an_arm_with_a_key_it_may_not_set_when_built_then_it_is_refused(
        self, world: World
    ) -> None:
        arm = Arm(
            id="e1-a1",
            parent_id="base",
            kind="candidate",
            files=(FileChange(path="config.yaml", content="max_iterations: 3\nmodel: x\n"),),
            fingerprint="f",
        )
        with pytest.raises(TargetError, match=r"config\.yaml"):
            await world.target(Scripted([])).build(world.home, arm, world.tmp / "v")


class TestTheReplProfileOnAFrameworkPython:
    def test_given_a_framework_install_when_profiled_then_its_app_may_run_too(
        self, tmp_path: Path
    ) -> None:
        install = tmp_path / "Python.framework" / "Versions" / "3.12"
        program = install / "bin" / "python3.12"
        app = install / "Resources" / "Python.app" / "Contents" / "MacOS" / "Python"
        for path in (program, app):
            path.parent.mkdir(parents=True)
            path.write_text("")
        profile = repl_profile(tmp_path / "case", program)
        assert f'(allow process-exec (literal "{program}") (literal "{app}"))' in profile

    def test_given_a_plain_install_when_profiled_then_only_the_interpreter_may_run(
        self, tmp_path: Path
    ) -> None:
        program = tmp_path / "py" / "bin" / "python3.12"
        program.parent.mkdir(parents=True)
        program.write_text("")
        profile = repl_profile(tmp_path / "case", program)
        assert f'(allow process-exec (literal "{program}"))' in profile
