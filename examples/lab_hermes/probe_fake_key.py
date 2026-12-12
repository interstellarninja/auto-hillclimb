"""The machine-cleanliness probe for the hermes target. Run it before any real call.

    uv run python examples/lab_hermes/probe_fake_key.py [runs] [anthropic|openai]

It runs the real hermes driver through the real adapter with a key that cannot work, so every
run reaches the provider and is refused. Before and after, it reads what is registered with
launchd, the login agents folder, the crontab, the processes, the temp folder and the
person's ``~/.hermes``, and prints what changed. It spends nothing. Exit status 0 means every
run was refused by the provider, nothing was registered and nothing is left; the fake key is
the only credential involved (`adapters/common/probe.py`). With ``openai`` the home is copied
and pinned to a GPT model, and the agent is given a fake ``OPENAI_API_KEY`` alone.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path
from typing import cast

from auto_hillclimb.adapters.common.probe import FAKE_KEYS, provider_home, run_probe
from auto_hillclimb.adapters.common.providers import KEY_ENVS, PROVIDERS, Provider
from auto_hillclimb.adapters.targets.hermes import ROOT_PREFIX, HermesTarget, hermes_paths
from auto_hillclimb.core.types import Surface
from auto_hillclimb.services.metering import PriceTableMeter

HOME = Path(__file__).parent / "home"
MODELS: dict[Provider, str] = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-6.1-terra"}


async def main(runs: int, provider: Provider) -> int:
    python, export = hermes_paths()
    model = MODELS[provider]
    with tempfile.TemporaryDirectory(prefix="ahc-probe-home-") as folder:
        home = provider_home(
            HOME,
            Path(folder),
            "config.yaml",
            lambda text: text.replace(
                f"default: {MODELS['anthropic']}\n  provider: anthropic",
                f"default: {model}\n  provider: {provider}",
            ),
        )
        target = HermesTarget(
            Surface(kind="hermes_home", root=str(home), include=("SOUL.md", "config.yaml")),
            PriceTableMeter(),
            model=model,
            provider=provider,
            python=python,
            source=export,
            environ={KEY_ENVS[provider]: FAKE_KEYS[provider]},
        )
        hermes_home = Path.home() / ".hermes"
        return await run_probe(
            target,
            home,
            who="hermes",
            processes="hermes|driver.py",
            root_prefix=ROOT_PREFIX,
            runs=runs,
            refused=lambda error: "401" in error,
            extra={
                "a hermes home in the person's home": lambda: (
                    {str(hermes_home)} if hermes_home.exists() else set()
                )
            },
            fake_key=FAKE_KEYS[provider],
        )


if __name__ == "__main__":
    chosen = sys.argv[2] if len(sys.argv) > 2 else "anthropic"
    if chosen not in PROVIDERS:
        sys.exit(f"the provider is one of {', '.join(PROVIDERS)}")
    sys.exit(
        asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 10, cast(Provider, chosen)))
    )
