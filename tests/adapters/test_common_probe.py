from __future__ import annotations

from pathlib import Path

import pytest

from auto_hillclimb.adapters.common import probe
from auto_hillclimb.adapters.common.probe import FAKE_KEY, FAKE_KEYS, provider_home, run_probe
from auto_hillclimb.adapters.common.thread import GoldenUser, UserScript, thread_context
from auto_hillclimb.adapters.common.trace import trace_file
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import UserSimulator
from auto_hillclimb.core.types import Arm, CaseInput, Limits, RunOutcome, Surface, Variant
from auto_hillclimb.core.users import UserRequest


class Refused:
    """A target whose every run the provider refuses; ``leak`` writes the key to a file."""

    def __init__(self, leak: bool = False, key: str = FAKE_KEY) -> None:
        self.leak = leak
        self.key = key

    def surface(self) -> Surface:
        return Surface(kind="test", root=".", include=("a.md",))

    async def build(self, base: Path, arm: Arm, dest: Path) -> Variant:
        dest.mkdir(parents=True)
        return Variant(arm_id=arm.id, root=str(dest))

    async def run_case(self, variant: Variant, case: CaseInput, limits: Limits) -> RunOutcome:
        if self.leak:
            (Path(case.workdir) / "leak.txt").write_text(self.key, "utf-8")
        raise TargetError("401 invalid x-api-key")

    async def close(self, variant: Variant) -> None:
        return None


class TestRunProbe:
    @pytest.fixture(autouse=True)
    def quiet_machine(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(probe, "said", lambda *argv: "")

    async def test_given_every_run_refused_when_probed_then_it_is_clean(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        status = await run_probe(
            Refused(),
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=2,
            refused=lambda error: "401" in error,
        )
        assert status == 0
        out = capsys.readouterr().out
        assert "2 of 2 runs reached the provider and were refused" in out
        assert out.endswith("\nclean\n")

    async def test_given_a_run_that_writes_the_key_when_probed_then_it_is_not_clean(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        status = await run_probe(
            Refused(leak=True),
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=1,
            refused=lambda error: "401" in error,
        )
        assert status == 1
        out = capsys.readouterr().out
        assert "holding the fake key: ['work/t0/leak.txt']" in out
        assert out.endswith("\nNOT CLEAN\n")

    async def test_given_a_reading_that_loses_a_kept_entry_when_probed_then_it_is_not_clean(
        self, tmp_path: Path
    ) -> None:
        seen = [{"a", "b"}, {"a"}]
        status = await run_probe(
            Refused(),
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=1,
            refused=lambda error: "401" in error,
            extra={"profiles": lambda: seen.pop(0)},
            kept=("profiles",),
        )
        assert status == 1

    async def test_given_the_openai_fake_key_leaked_when_probed_then_it_is_not_clean(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        status = await run_probe(
            Refused(leak=True, key=FAKE_KEYS["openai"]),
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=1,
            refused=lambda error: "401" in error,
            fake_key=FAKE_KEYS["openai"],
        )
        assert status == 1
        assert "holding the fake key: ['work/t0/leak.txt']" in capsys.readouterr().out


class TestProviderHome:
    def test_given_a_home_when_copied_for_another_provider_then_only_the_copy_changes(
        self, tmp_path: Path
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        (home / "settings.json").write_text('{"defaultProvider": "anthropic"}', "utf-8")
        (home / "APPEND_SYSTEM.md").write_text("be careful\n", "utf-8")
        copy = provider_home(
            home, tmp_path / "copies", "settings.json", lambda t: t.replace("anthropic", "openai")
        )
        assert (copy / "settings.json").read_text("utf-8") == '{"defaultProvider": "openai"}'
        assert (copy / "APPEND_SYSTEM.md").read_text("utf-8") == "be careful\n"
        assert (home / "settings.json").read_text("utf-8") == '{"defaultProvider": "anthropic"}'
        assert FAKE_KEYS["anthropic"] == FAKE_KEY
        assert FAKE_KEYS["openai"].startswith("sk-proj-")


class Conversed(Refused):
    """A target that holds conversations: the user opens, then the provider refuses."""

    def __init__(self) -> None:
        super().__init__()
        self.openings: list[str] = []
        self.contexts: list[str | None] = []

    async def converse(
        self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
    ) -> RunOutcome:
        reply = await user.reply(UserRequest(kind="opening"))
        self.openings.append(reply.text or "")
        self.contexts.append(case.context)
        raise TargetError("401 invalid x-api-key")


class TestRunProbeInteractive:
    @pytest.fixture(autouse=True)
    def quiet_machine(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(probe, "said", lambda *argv: "")

    async def test_given_a_user_when_probed_then_each_run_is_a_conversation_with_a_fresh_one(
        self, tmp_path: Path
    ) -> None:
        script = UserScript(opening="Write the note.", follow_ups=("And one more line.",))
        target = Conversed()
        status = await run_probe(
            target,
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=2,
            refused=lambda error: "401" in error,
            user=lambda: GoldenUser(script),
            thread=thread_context(script),
        )
        assert status == 0
        assert target.openings == ["Write the note.", "Write the note."]
        assert target.contexts == [thread_context(script)] * 2

    async def test_given_a_conversation_traced_in_the_sandbox_when_probed_then_it_is_confined(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        script = UserScript(opening="Write the note.")

        class Traced(Conversed):
            async def converse(
                self, variant: Variant, case: CaseInput, limits: Limits, user: UserSimulator
            ) -> RunOutcome:
                # The user's opening comes before the run record in a conversation's trace.
                trace_file(Path(case.workdir)).write_text(
                    '{"seq": 1, "kind": "user", "text": "Write the note."}\n'
                    '{"seq": 2, "kind": "run", "sandbox": "seatbelt"}\n',
                    "utf-8",
                )
                return await super().converse(variant, case, limits, user)

        status = await run_probe(
            Traced(),
            tmp_path,
            who="test",
            processes="nothing",
            root_prefix="ahc-test-probe-",
            runs=1,
            refused=lambda error: "401" in error,
            sandboxed=True,
            user=lambda: GoldenUser(script),
            thread=thread_context(script),
        )
        assert status == 0
        assert "1 of 1 runs were in the macOS sandbox" in capsys.readouterr().out
