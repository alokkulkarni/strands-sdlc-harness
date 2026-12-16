"""What a state operation needs from `definitions/`: each agent's gates, the regulated profiles, the templates.

sdlc-harness `21adf8c` bundles these as its generated `CATALOGUE`; here the caller loads them from the definitions
directory once and passes them in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from sdlc_core.definitions import commits_itself, load_agents, load_profiles
from sdlc_core.plan import AgentGates


@dataclass(frozen=True)
class Catalogue:
    agents: Mapping[str, AgentGates]
    # profiles whose approver may be the requester (`approverMustDifferFromRequester: false`)
    unregulated: frozenset[str]
    # `definitions/templates/*.md` by file name (`plan.md`, `plan-node.md`): upstream's generated TEMPLATES
    templates: Mapping[str, str] = field(default_factory=dict)
    # agents whose command list grants `git commit` (carried DEV-170, `commits_itself`): they commit their own files
    committers: frozenset[str] = frozenset()

    def is_regulated(self, profile: str | None) -> bool:
        """Regulated unless the profile says otherwise: an unknown profile is regulated (fails closed)."""
        return profile not in self.unregulated


def load_catalogue(definitions: Path) -> Catalogue:
    agents = {}
    committers = set()
    for a in load_agents(definitions / "agents"):
        gates = a.definition.get("gates") or {}
        agents[a.id] = AgentGates(tuple(gates.get("mustPass") or ()), tuple(gates.get("produces") or ()))
        if commits_itself(a.definition.get("bashAllow")):
            committers.add(a.id)
    profiles = load_profiles(definitions / "profiles")
    unregulated = frozenset(n for n, p in profiles.items() if p.get("approverMustDifferFromRequester") is False)
    templates = {
        p.name: p.read_text(encoding="utf-8") for p in sorted((definitions / "templates").glob("*.md")) if p.is_file()
    }
    return Catalogue(agents, unregulated, templates, committers=frozenset(committers))
