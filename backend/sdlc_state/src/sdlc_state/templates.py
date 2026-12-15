"""Plan templates: the phase 0-2 nodes plan create writes (REQ-ORC-003, REQ-ORC-007; carried SDD 02 §1, §3, §8, §13).

Ported from sdlc-harness `21adf8c` `packages/cli/src/templates.ts`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sdlc_core.plan import node_required_gates

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import UsageError


@dataclass(frozen=True)
class GateOwners:
    """The gate owners of the change's squad, from its squad file (SDD 02 §3)."""

    product_owners: tuple[str, ...]
    tech_leads: tuple[str, ...]
    smes: tuple[str, ...] | None = None

    @staticmethod
    def of(gate_owners: Mapping[str, Any]) -> GateOwners:
        smes = gate_owners.get("smes")
        return GateOwners(
            tuple(gate_owners.get("productOwners") or ()),
            tuple(gate_owners.get("techLeads") or ()),
            tuple(smes) if smes is not None else None,
        )


@dataclass(frozen=True)
class _Step:
    key: str
    phase: str
    description: str
    outputs: Sequence[str]
    after: Sequence[str] | None = None
    # an agent step
    agent: str | None = None
    extra_gates: Sequence[str] = ()
    extra_inputs: Sequence[str] = ()  # inputs beyond the parents' outputs
    # a human-gate step
    gate: str | None = None
    approvers: Callable[[GateOwners], list[str]] = field(default=lambda _: [])


def _spec(change_id: str) -> str:
    return f"docs/specs/{change_id}"


# B6's outputs: migration-planner's declared paths (SDD 06 §2), what the SMEs' sme-plan-approval binds and what
# spec-author reads in a brownfield plan.
MIGRATION_PLAN = "docs/migration/migration-plan.md"
TARGET_SPEC_INPUTS = "docs/migration/target-spec-inputs.md"
MIGRATION_PLAN_FILES = (MIGRATION_PLAN, TARGET_SPEC_INPUTS)


def _front(change_id: str) -> list[_Step]:
    """Phase 0-2 steps written by plan create; the freeze is a human-gate node (SDD 02 §1, §3)."""
    spec = _spec(change_id)
    return [
        _Step(
            key="clarify",
            phase="0",
            agent="orchestrator",
            description="Analyse the request and the code for ambiguity; ask targeted questions and record answers or "
            "waivers.",
            outputs=[f".harness/changes/{change_id}/clarifications.md"],
        ),
        _Step(
            key="requirements",
            phase="1",
            agent="requirements-analyst",
            description="Write the change's requirements with Given/When/Then acceptance criteria.",
            outputs=[f"{spec}/requirements.md"],
        ),
        _Step(
            key="spec",
            phase="2",
            agent="spec-author",
            description="Write the SDD, contracts and ADRs for the change.",
            outputs=[f"{spec}/sdd.md", f"{spec}/contracts/", f"{spec}/adr/"],
        ),
        _Step(
            key="spec-freeze",
            phase="2",
            gate="spec-freeze-approval",
            approvers=lambda o: list(dict.fromkeys([*o.product_owners, *o.tech_leads])),
            description="A product owner or tech lead approves the spec; the freeze records the hashes.",
            outputs=[f".harness/changes/{change_id}/spec-freeze.json"],
        ),
    ]


def _brownfield(through: str) -> list[_Step]:
    """Brownfield B1-B7 (SDD 02 §8); B1-B5 alone is the docs-only (as-is) template."""
    re = ".harness/re"
    as_is = "docs/knowledge/as-is"
    steps = [
        _Step(
            key="discover",
            phase="B1",
            agent="repo-cartographer",
            extra_gates=["citations"],
            description="Inventory the legacy code base with citations.",
            outputs=[f"{re}/inventory.json", f"{re}/history.json"],
        ),
        _Step(
            key="map",
            phase="B2",
            agent="repo-cartographer",
            extra_gates=["citations"],
            description="Map modules and the code graph (fan-out per module).",
            outputs=[f"{re}/graph.jsonl", f"{re}/modules/", f"{re}/system.json"],
        ),
        _Step(
            key="dependencies",
            phase="B2",
            agent="dependency-analyst",
            extra_gates=["citations"],
            after=["discover"],
            description="Dependency graphs and coupling metrics.",
            outputs=[f"{re}/deps/"],
        ),
        _Step(
            key="rules",
            phase="B3",
            agent="rules-extractor",
            extra_gates=["citations"],
            after=["map", "dependencies"],
            description="Extract business rules into the rule register with citations.",
            outputs=[f"{re}/rules/"],
        ),
        _Step(
            key="sme-rules",
            phase="B4",
            gate="sme-rule-confirmation",
            approvers=lambda o: list(o.smes or ()),
            description="SMEs confirm the extracted rules.",
            outputs=[],
        ),
        # SDD 05: E8 (diagrams, the UI catalogue) before E9 (the OKF bundle), so the bundle links the screens and
        # coverage.json counts the captured ones; each node's outputs are its own folders (none inside another's).
        _Step(
            key="as-is-diagrams",
            phase="B5",
            agent="drawio-architect",
            extra_gates=["citations"],
            after=["sme-rules"],
            description="As-is architecture diagrams.",
            outputs=[f"{as_is}/diagrams/"],
        ),
        _Step(
            key="ui-inventory",
            phase="B5",
            agent="ui-reverse-engineer",
            extra_gates=["citations"],
            after=["sme-rules"],
            description="Screen catalogue and flows of the legacy UI.",
            outputs=[f"{re}/ui/", f"{as_is}/screens/"],
        ),
        _Step(
            key="as-is-docs",
            phase="B5",
            agent="okf-documenter",
            extra_gates=["citations"],
            after=["as-is-diagrams", "ui-inventory"],
            description="As-is documentation (OKF) with citations.",
            outputs=[
                *(f"{as_is}/{f}/" for f in ("system", "components", "apis", "data", "decisions", "rules", "_meta")),
                f"{re}/coverage.json",
            ],
        ),
    ]
    if through == "B7":
        steps += [
            _Step(
                key="migration-plan",
                phase="B6",
                agent="migration-planner",
                after=["sme-rules", "as-is-docs", "as-is-diagrams", "ui-inventory"],
                description="Migration plan and target spec input from confirmed rules and contracts.",
                outputs=list(MIGRATION_PLAN_FILES),
            ),
            _Step(
                key="sme-plan",
                phase="B6",
                gate="sme-plan-approval",
                approvers=lambda o: list(o.smes or ()),
                description="SMEs approve the migration plan.",
                # what the SMEs approved goes on to B7, as the parallel-run approval's plan goes to the cutover
                outputs=list(MIGRATION_PLAN_FILES),
            ),
            _Step(
                key="characterise",
                phase="B7",
                agent="characterisation-tester",
                description="Characterisation suite green on the legacy system.",
                outputs=["tests/characterisation/"],
            ),
        ]
    return steps


# Phases each template has, so plan extend knows what comes after the freeze (SDD 02 §1).
LATER_PHASES: Mapping[str, list[str]] = {
    "greenfield": ["3", "4", "5", "6", "7", "8"],
    "brownfield": ["3", "4", "5", "6", "7", "8"],
    "smoke": ["6", "7"],
    "docs-only": [],
    "migration": ["3", "4", "5", "6", "7", "8"],
    "upgrade": ["3", "4", "5", "6", "7", "8"],
}
_TEMPLATES = ("smoke", "docs-only", "migration", "upgrade")
_BROWNFIELD_ONLY = {"docs-only": "as-is", "migration": "migration", "upgrade": "upgrade"}


def plan_mode(mode: str, template: str | None) -> str:
    """The plan's recorded mode for --mode / --template (harness-plan schema, SDD 02 §3)."""
    if template is not None and template not in _TEMPLATES:
        raise UsageError(f"unknown template: {template}")
    if template in _BROWNFIELD_ONLY:
        if mode != "brownfield":
            raise UsageError(f"--template {template} needs --mode brownfield")
        return _BROWNFIELD_ONLY[template]
    return mode


# The repository's solution architecture: the document and its views (SDD 02 §13, SDD 07 §2).
ARCHITECTURE_DIR = "docs/architecture"
SOLUTION_ARCH = "solution-arch"


def _solution_arch(change_id: str, brownfield_plan: bool) -> _Step:
    """The phase 2 solution-arch step: its parents are the spec node's others (requirements, and in brownfield B6's
    migration plan); in brownfield it reads the as-is bundle and carries the citations gate as a node gate. Appended
    after the freeze, so the front nodes keep their IDs. (Upstream's intent input waits for intents, M13.)"""
    return _Step(
        key=SOLUTION_ARCH,
        phase="2",
        agent="drawio-architect",
        extra_gates=["citations"] if brownfield_plan else [],
        after=["requirements", "migration-plan"] if brownfield_plan else ["requirements"],
        extra_inputs=["docs/knowledge/as-is/"] if brownfield_plan else [],
        description="Write or amend the solution architecture (docs/architecture/solution.md and its views) that the "
        "spec follows.",
        outputs=[f"{ARCHITECTURE_DIR}/", f"docs/knowledge/diagrams/{change_id}/"],
    )


def front_nodes(
    change_id: str,
    mode: str,
    template: str | None,
    owners: GateOwners,
    catalogue: Catalogue,
    *,
    solution_arch: bool = False,
) -> list[dict[str, Any]]:
    """The nodes plan create writes for a mode and template (before the freeze)."""
    arch = solution_arch and template not in ("docs-only", "smoke")

    def spec_after(parents: list[str]) -> list[str]:
        return [*parents, SOLUTION_ARCH] if arch else parents

    if template == "docs-only":
        steps = _brownfield("B5")
    elif mode == "brownfield":
        clarify, *rest = _front(change_id)
        # spec-author specs the target from B6's target-spec inputs (SDD 06 §1 step 3, REQ-MIG-003): a direct parent
        target = [
            _with_after(s, spec_after(["requirements", "migration-plan"])) if s.key == "spec" else s for s in rest
        ]
        steps = [clarify, *_brownfield("B7"), *target]
    else:
        front = _front(change_id)
        steps = [_with_after(s, spec_after(["requirements"])) if s.key == "spec" and arch else s for s in front]
    if arch:
        steps.append(_solution_arch(change_id, mode == "brownfield"))

    ids = {s.key: f"N{i + 1:02d}-{s.key}" for i, s in enumerate(steps)}
    outputs = {s.key: s.outputs for s in steps}
    nodes: list[dict[str, Any]] = []
    for i, s in enumerate(steps):
        parents = list(s.after) if s.after is not None else ([steps[i - 1].key] if i > 0 else [])
        # a node reads what its parents write, so inputs never name a file from an unrelated node
        inputs = list(dict.fromkeys([*(o for k in parents for o in outputs[k]), *s.extra_inputs]))
        if s.gate is not None:
            approvers = s.approvers(owners)
            if not approvers:
                raise UsageError(f"no approvers for {s.gate}: add them to the squad's gateOwners")
            nodes.append(
                {
                    "id": ids[s.key],
                    "kind": "human-gate",
                    "phase": s.phase,
                    "description": s.description,
                    "approvers": approvers,
                    "inputs": inputs,
                    "outputs": list(s.outputs),
                    "dependsOn": [ids[k] for k in parents],
                    "gates": [s.gate],
                    "status": "pending",
                }
            )
            continue
        gates = catalogue.agents.get(s.agent or "")
        if s.agent is None or gates is None:
            raise ValueError(f"unknown agent {s.agent} in a plan template")
        nodes.append(
            {
                "id": ids[s.key],
                "kind": "agent",
                "agent": s.agent,
                "phase": s.phase,
                "description": s.description,
                "inputs": inputs,
                "outputs": list(s.outputs),
                "dependsOn": [ids[k] for k in parents],
                # the agent's gates filtered by phase (SDD 02 §3), plus the step's node gates
                "gates": list(dict.fromkeys([*node_required_gates(gates, s.phase), *s.extra_gates])),
                "executor": "any",
                "isolation": "none",
                "status": "pending",
                "attempts": 0,
                "maxAttempts": 3,
            }
        )
    return nodes


def _with_after(step: _Step, after: list[str]) -> _Step:
    return replace(step, after=after)


def init_flags(mode: str | None, template: str | None) -> str:
    """`sdlc init`'s work-mode flags for a plan's recorded mode and template (sdlc-harness SDD 09 §4)."""
    if mode == "as-is" or template == "docs-only":
        return " --mode brownfield --template docs-only"
    if mode in ("migration", "upgrade"):
        return f" --mode brownfield --template {mode}"
    return " --mode brownfield" if mode == "brownfield" else ""


def init_fix(mode: str | None, template: str | None) -> str:
    """The fix a single-team repository runs for a missing plugin or roster entry (sdlc-harness SDD 09 §4)."""
    return (
        f"run sdlc init{init_flags(mode, template)} (it enables the plugins and squad roles this work needs) and merge "
        "what it writes through a reviewed PR"
    )


@dataclass(frozen=True)
class SolutionArchDecision:
    add: bool
    notice: str | None = None


def solution_arch_decision(
    *,
    base: str,
    release_prefix: str,
    mode: str,
    template: str | None,
    plugins: Sequence[str],
    agents: Sequence[str],
    squad: str,
) -> SolutionArchDecision:
    """Whether plan create adds the solution-arch node: the base is not a release branch, the template has a phase 3,
    sdlc-design is enabled and drawio-architect is in the squad's roster or the platform's shared teams. When only the
    plugin or the roster entry is missing, a one-line notice names the fix."""
    if base.startswith(release_prefix):
        return SolutionArchDecision(False)
    if "3" not in LATER_PHASES.get(template or mode, []):
        return SolutionArchDecision(False)
    plugin = "sdlc-design" in plugins
    roster = "drawio-architect" in agents
    if plugin and roster:
        return SolutionArchDecision(True)
    fix = init_fix(plan_mode(mode, template), template)
    why = (
        f"plugin sdlc-design is not enabled on {base}: {fix}"
        if not plugin
        else f"drawio-architect is not in squad {squad}'s roster on {base}: {fix}"
    )
    return SolutionArchDecision(
        False,
        "this change has no solution architecture step (drawio-architect writes docs/architecture/solution.md before "
        f"the spec): {why}",
    )
