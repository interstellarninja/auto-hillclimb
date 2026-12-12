"""The golden user: plays each case's scripted turns (`adapters.common.thread.UserScript`) in
an interactive climb. ``user: golden`` (the default), with no ``user_options``.

It opens with the script's opening, answers the agent's questions and approves or refuses
its actions in the script's order, and follows up after each turn until the script runs out.
It calls no model and costs nothing. A case with no script is refused at declare.
"""

from __future__ import annotations

from auto_hillclimb.adapters.common.options import refuse_unknown
from auto_hillclimb.adapters.common.thread import GoldenUser, read_thread
from auto_hillclimb.core.errors import TargetError
from auto_hillclimb.core.ports import Meter
from auto_hillclimb.core.task import Case
from auto_hillclimb.core.types import CaseInput, Climb

__all__ = ["GoldenUsers", "create"]


class GoldenUsers:
    """A `core.ports.UserSource`: one `GoldenUser` per cell, from the case's script."""

    def refusal(self, case: Case) -> str | None:
        thread = read_thread(case)
        if thread is None or thread.scripted_user is None:
            return "it declares no case user (a script of what the person says)"
        return None

    def simulator(self, case: CaseInput) -> GoldenUser:
        thread = read_thread(case)
        if thread is None or thread.scripted_user is None:
            raise TargetError(f"case {case.case_id} declares no case user", usage=())
        return GoldenUser(thread.scripted_user)


def create(climb: Climb, meter: Meter) -> GoldenUsers:
    """``user: golden``; it reads no ``user_options``."""
    refuse_unknown(climb.user_options, (), "user_options", "golden")
    return GoldenUsers()
