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
    # each agent's plugin and the carried isolation of its nodes, for the nodes plan extend adds: agent schema version 2
    # has no `isolation` (ADR-0013, D-62), so a coder's or tester's node is `worktree`, as every one of them was
    plugins: Mapping[str, str] = field(default_factory=dict)
    isolation: Mapping[str, str] = field(default_factory=dict)
    # agents whose command list grants `git commit` (carried DEV-170, `commits_itself`): they commit their own files
    committers: frozenset[str] = frozenset()
    # each agent's model alias (its definition's `model`), which a review records when the verdict names none
    models: Mapping[str, str] = field(default_factory=dict)
    # agents whose role is `orchestrator`: it commits the others' files and merges their branches, never an author
    orchestrators: frozenset[str] = frozenset()
    # each profile's `requiredGates` and `allowedEnforcement` (gate verify, carried REQ-GOV-003, REQ-GOV-008)
    required_gates: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    allowed_enforcement: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # each profile's `securityBlockOn`: the severities its passing security verdict may not leave in the attached scans
    security_block_on: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def is_regulated(self, profile: str | None) -> bool:
        """Regulated unless the profile says otherwise: an unknown profile is regulated (fails closed)."""
        return profile not in self.unregulated

    def needs_gate(self, profile: str | None, gate: str) -> bool:
        """A gate the profile requires; a profile this harness does not know requires every gate (fails closed)."""
        return gate in self.required_gates.get(profile or "", (gate,))


# The roles whose agents had `isolation: worktree` before agent schema version 2: all of them, and no other (D-62).
WORKTREE_ROLES = frozenset({"coder", "tester"})


def load_catalogue(definitions: Path) -> Catalogue:
    agents = {}
    plugins = {}
    isolation = {}
    committers = set()
    models = {}
    orchestrators = set()
    for a in load_agents(definitions / "agents"):
        gates = a.definition.get("gates") or {}
        agents[a.id] = AgentGates(tuple(gates.get("mustPass") or ()), tuple(gates.get("produces") or ()))
        plugins[a.id] = str(a.definition.get("plugin", ""))
        isolation[a.id] = "worktree" if a.definition.get("role") in WORKTREE_ROLES else "none"
        if commits_itself(a.definition.get("bashAllow")):
            committers.add(a.id)
        if isinstance(a.definition.get("model"), str):
            models[a.id] = a.definition["model"]
        if a.definition.get("role") == "orchestrator":
            orchestrators.add(a.id)
    profiles = load_profiles(definitions / "profiles")
    unregulated = frozenset(n for n, p in profiles.items() if p.get("approverMustDifferFromRequester") is False)
    templates = {
        p.name: p.read_text(encoding="utf-8") for p in sorted((definitions / "templates").glob("*.md")) if p.is_file()
    }
    return Catalogue(
        agents,
        unregulated,
        templates,
        plugins,
        isolation,
        committers=frozenset(committers),
        models=models,
        orchestrators=frozenset(orchestrators),
        required_gates={n: tuple(p.get("requiredGates") or ()) for n, p in profiles.items()},
        allowed_enforcement={n: tuple(p.get("allowedEnforcement") or ()) for n, p in profiles.items()},
        security_block_on={n: tuple(p["securityBlockOn"]) for n, p in profiles.items() if "securityBlockOn" in p},
    )
