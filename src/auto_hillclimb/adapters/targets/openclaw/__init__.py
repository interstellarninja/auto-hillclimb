"""The openclaw target: the openclaw agent, one ``agent exec`` turn per case in a throwaway
root."""

from auto_hillclimb.adapters.targets.openclaw.adapter import (
    KEY_ENV,
    ROOT_PREFIX,
    OpenclawTarget,
    carried,
    sweep_roots,
    sweep_stale_roots,
)
from auto_hillclimb.adapters.targets.openclaw.factory import (
    OPENCLAW_ENTRY_ENV,
    OPENCLAW_NODE_ENV,
    create,
    openclaw_paths,
)
from auto_hillclimb.adapters.targets.openclaw.surface import (
    AGENTS_FILE,
    CONFIG_FILE,
    SOUL_FILE,
    SURFACE_FILES,
    TOOLS_FILE,
    OpenclawHome,
    load_home,
    pinned_config,
)

__all__ = [
    "AGENTS_FILE",
    "CONFIG_FILE",
    "KEY_ENV",
    "OPENCLAW_ENTRY_ENV",
    "OPENCLAW_NODE_ENV",
    "ROOT_PREFIX",
    "SOUL_FILE",
    "SURFACE_FILES",
    "TOOLS_FILE",
    "OpenclawHome",
    "OpenclawTarget",
    "carried",
    "create",
    "load_home",
    "openclaw_paths",
    "pinned_config",
    "sweep_roots",
    "sweep_stale_roots",
]
