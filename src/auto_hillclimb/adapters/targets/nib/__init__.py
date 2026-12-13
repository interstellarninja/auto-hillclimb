"""The nib target: mudler/nib in headless JSON mode, one case per child process."""

from auto_hillclimb.adapters.targets.nib.adapter import ROOT_PREFIX, NibTarget
from auto_hillclimb.adapters.targets.nib.factory import create
from auto_hillclimb.adapters.targets.nib.surface import (
    CONFIG_FILE,
    INSTRUCTIONS_FILE,
    OWNED_KEYS,
    SURFACE_FILES,
    NibHome,
    load_home,
)

__all__ = [
    "CONFIG_FILE",
    "INSTRUCTIONS_FILE",
    "OWNED_KEYS",
    "ROOT_PREFIX",
    "SURFACE_FILES",
    "NibHome",
    "NibTarget",
    "create",
    "load_home",
]
