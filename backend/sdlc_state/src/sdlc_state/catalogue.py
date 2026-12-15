"""What a state operation needs from `definitions/`: each agent's gates and which profiles are regulated.

sdlc-harness `21adf8c` bundles these as its generated `CATALOGUE`; here the caller loads them from the definitions
directory once and passes them in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from sdlc_core.definitions import load_agents, load_profiles
from sdlc_core.plan import AgentGates


@dataclass(frozen=True)
class Catalogue:
    agents: Mapping[str, AgentGates]
    # profiles whose approver may be the requester (`approverMustDifferFromRequester: false`)
    unregulated: frozenset[str]

    def is_regulated(self, profile: str | None) -> bool:
        """Regulated unless the profile says otherwise: an unknown profile is regulated (fails closed)."""
        return profile not in self.unregulated


def load_catalogue(definitions: Path) -> Catalogue:
    agents = {}
    for a in load_agents(definitions / "agents"):
        gates = a.definition.get("gates") or {}
        agents[a.id] = AgentGates(tuple(gates.get("mustPass") or ()), tuple(gates.get("produces") or ()))
    profiles = load_profiles(definitions / "profiles")
    unregulated = frozenset(n for n, p in profiles.items() if p.get("approverMustDifferFromRequester") is False)
    return Catalogue(agents, unregulated)
