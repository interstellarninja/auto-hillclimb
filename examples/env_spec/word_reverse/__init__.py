"""word_reverse: an environment written to the environment spec, for the `env_spec`
benchmark's example. Its tasks are generated here (no dataset), and its reward is code: the
reply must hold the word reversed inside <reversed> tags."""

from __future__ import annotations

import re

import verifiers.v1 as vf
from pydantic import Field

__all__ = ["WordReverseTaskset"]

WORDS = ("harness", "ledger", "proposer", "variant", "verdict", "surface", "cell", "climb")
SYSTEM = "Reverse the word letter by letter. Put only the answer inside <reversed> tags."
_TAG = re.compile(r"<reversed>(.*?)</reversed>", re.DOTALL)


class WordReverseData(vf.TaskData):
    answer: str


class WordReverseTask(vf.Task[WordReverseData]):
    @vf.reward()
    async def exact(self, trace: vf.Trace) -> float:
        match = _TAG.search(trace.last_reply)
        return float(match is not None and match.group(1).strip() == self.data.answer)


class WordReverseConfig(vf.TasksetConfig):
    words: list[str] = Field(default_factory=lambda: list(WORDS))


class WordReverseTaskset(vf.Taskset[WordReverseTask, WordReverseConfig]):
    def load(self) -> list[WordReverseTask]:
        return [
            WordReverseTask(
                WordReverseData(
                    name=word, prompt=f"Reverse: {word}", system_prompt=SYSTEM, answer=word[::-1]
                ),
                self.config.task,
            )
            for word in self.config.words
        ]
