"""The provider key a target hands its agent, and what counts as a credential.

KEY_ENV            the environment variable a target reads its provider key from by default
SECRET_SUFFIXES    an environment variable named like this holds a credential
MIN_SECRET_CHARS   a value shorter than this is no key: not handed over, not scrubbed
require_key        the key, read where the target was told to read it, or a refusal that
                   costs nothing
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Final

from auto_hillclimb.core.errors import TargetError

__all__ = ["KEY_ENV", "MIN_SECRET_CHARS", "SECRET_SUFFIXES", "is_secret_name", "require_key"]

KEY_ENV: Final = "ANTHROPIC_API_KEY"
SECRET_SUFFIXES: Final = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
MIN_SECRET_CHARS: Final = 8


def is_secret_name(name: str) -> bool:
    return name.upper().endswith(SECRET_SUFFIXES)


def require_key(
    environ: Mapping[str, str] | None, key_env: str, who: str
) -> tuple[Mapping[str, str], str]:
    """The environment the key was read from (``environ``, or this process's when None) and
    the key. No key, or one too short to be one, is a `TargetError` with no usage: nothing
    started, nothing is charged."""
    source = os.environ if environ is None else environ
    key = source.get(key_env, "")
    if len(key) < MIN_SECRET_CHARS:
        raise TargetError(f"{key_env} is not set: the {who} agent has no provider key", usage=())
    return source, key
