"""The gate catalogue (SDD §5; owner decision M03: IDs and a profile lookup, no metadata).

The gate IDs are the schemas' one list (`GateId`); `gate verify` also takes its own checks, as sdlc-harness
`verifyGateNames` (packages/cli/src/gates.ts, 21adf8c) does. Which gates a run needs comes from its profile.
"""

from pathlib import Path
from typing import get_args

from sdlc_core.definitions import load_profiles
from sdlc_core.schemas._base import GateId

GATE_IDS: tuple[str, ...] = get_args(GateId)

# Any other name would select nothing and print ok, so `gate verify --gate` refuses it.
VERIFY_NAMES: tuple[str, ...] = (*GATE_IDS, "chain", "recipe", "branching")


def required_gates(profile: str, directory: Path) -> tuple[str, ...]:
    """The gates `profile` requires, in the profile's order, read from `directory` (definitions/profiles)."""
    profiles = load_profiles(directory)
    if profile not in profiles:
        raise KeyError(f"no profile {profile} in {directory}")
    return tuple(profiles[profile]["requiredGates"])
