"""The plan DAG checks (REQ-ORC-003, carried SDD 02 §3), ported from sdlc-harness `21adf8c` `packages/core/src/plan.ts`.

`validate_plan` checks a plan document: its schema, unique node IDs, dependencies that exist, no cycles; with
`agents`, agent nodes name known agents; with `agent_gates`, every agent node carries its agent's required gates;
human-gate nodes have approvers; in a three-level plan every writer node has isolation `worktree`; a migration's
cutover carries `equivalence` behind the SMEs' parallel-run approval; when the plan has a freeze node, every phase
3-8 node depends on it, directly or transitively.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from sdlc_core.issues import Issue, Result
from sdlc_core.schemas import validate_schema


@dataclass(frozen=True)
class AgentGates:
    """An agent's gates (agent definition `gates`), for the gate-semantics rule."""

    must_pass: tuple[str, ...] = ()
    produces: tuple[str, ...] = ()


def node_required_gates(gates: AgentGates, phase: str) -> list[str]:
    """Gates a node must carry for its agent: mustPass and produces, filtered by phase. characterisation-green only on
    B7, citations only on brownfield (B) nodes, delivery-valid only on phase-5 nodes. equivalence belongs to the
    cutover node alone, which nothing in a plan identifies, so it is never required here. Extra gates are allowed."""
    return [
        g
        for g in dict.fromkeys([*gates.must_pass, *gates.produces])
        if g != "equivalence"
        and (g != "characterisation-green" or phase == "B7")
        and (g != "delivery-valid" or phase == "5")
        and (g != "citations" or phase.startswith("B"))
    ]


def _in_state(output: str, state: str) -> bool:
    """`output` lies in the change's state `state`. Departure: a `.` or `..` segment or a backslash puts it outside,
    so a path that climbs out is a writer's (fails closed, rule 21); upstream tests the prefix alone."""
    return output.startswith(state) and "\\" not in output and not {".", ".."} & set(output[len(state) :].split("/"))


def is_writer_node(plan: Mapping[str, Any], node: Mapping[str, Any]) -> bool:
    """A writer node (carried D-48, SH-ADR-0018, SDD 02 §6): an agent node with an output outside the change's state,
    `.harness/changes/<change-id>/`, and the register's rendering `docs/specs/<change-id>/conformance.md`."""
    state = f".harness/changes/{plan['changeId']}/"
    register = f"docs/specs/{plan['changeId']}/conformance.md"
    return node["kind"] != "human-gate" and any(not _in_state(o, state) and o != register for o in node["outputs"])


def _find_cycle(nodes: Sequence[Mapping[str, Any]]) -> list[str] | None:
    """Upstream's depth-first search, with an explicit stack so a deep plan cannot exhaust Python's."""
    deps = {n["id"]: n.get("dependsOn", []) for n in nodes}
    state: dict[str, str] = {}
    for n in nodes:
        if state.get(n["id"]) == "done":
            continue
        state[n["id"]] = "visiting"
        stack: list[str] = [n["id"]]
        pending = [iter(deps[n["id"]])]
        while pending:
            dep = next(pending[-1], None)
            if dep is None:
                state[stack.pop()] = "done"
                pending.pop()
            elif state.get(dep) == "visiting":
                return [*stack[stack.index(dep) :], dep]
            elif dep in deps and state.get(dep) != "done":
                state[dep] = "visiting"
                stack.append(dep)
                pending.append(iter(deps[dep]))
    return None


def _reaches(deps: Mapping[str, Sequence[str]], start: str, hit: Callable[[str], bool]) -> bool:
    """True when a node `start` depends on, directly or transitively, satisfies `hit` (the plan has no cycle)."""
    seen: set[str] = set()
    todo = list(deps.get(start, []))
    while todo:
        d = todo.pop()
        if hit(d):
            return True
        if d not in seen:
            seen.add(d)
            todo.extend(deps.get(d, []))
    return False


def validate_plan(
    data: object,
    *,
    agents: Sequence[str] | None = None,
    agent_gates: Mapping[str, AgentGates] | None = None,
) -> Result:
    """The plan DAG checks; the schema first, and nothing else when it fails."""
    schema = validate_schema("harness-plan", data)
    if not schema.ok:
        return schema
    plan = cast(Mapping[str, Any], data)  # the schema checked it is an object
    nodes: list[Mapping[str, Any]] = plan["nodes"]
    issues: list[Issue] = []
    ids: set[str] = set()

    for i, node in enumerate(nodes):
        if node["id"] in ids:
            issues.append(Issue("duplicate-node", f"/nodes/{i}/id", f"node {node['id']} appears twice"))
        ids.add(node["id"])
    for i, node in enumerate(nodes):
        for dep in node.get("dependsOn", []):
            if dep not in ids:
                message = f"{node['id']} depends on missing node {dep}"
                issues.append(Issue("missing-dependency", f"/nodes/{i}/dependsOn", message))
        agent = node.get("agent")
        if agents is not None and node["kind"] != "human-gate" and agent and agent not in agents:
            issues.append(Issue("unknown-agent", f"/nodes/{i}/agent", f"{node['id']} names unknown agent {agent}"))

    # carried D-48 (SH-ADR-0018, SDD 02 §6): in a three-level plan every writer node works in its node branch's worktree
    if plan.get("branching") == "three-level":
        state = f".harness/changes/{plan['changeId']}/"
        for i, node in enumerate(nodes):
            if is_writer_node(plan, node) and node.get("isolation") != "worktree":
                outside = next(o for o in node["outputs"] if not _in_state(o, state))
                message = (
                    f"{node['id']} writes {outside}, outside the change's state: "
                    "a writer node of a three-level plan has isolation worktree"
                )
                issues.append(Issue("writer-isolation", f"/nodes/{i}/isolation", message))

    cycle = _find_cycle(nodes)
    if cycle:
        issues.append(Issue("cycle", "/nodes", f"dependency cycle: {' → '.join(cycle)}"))

    for i, node in enumerate(nodes):
        if node["kind"] == "human-gate" and not node.get("approvers"):
            issues.append(Issue("no-approvers", f"/nodes/{i}/approvers", f"human-gate {node['id']} has no approvers"))
        agent = node.get("agent")
        gates = agent_gates.get(agent) if agent_gates and agent and node["kind"] != "human-gate" else None
        if gates:
            missing = [g for g in node_required_gates(gates, node["phase"]) if g not in node["gates"]]
            if missing:
                message = f"{node['id']} misses {agent}'s gate(s): {', '.join(missing)}"
                issues.append(Issue("missing-gate", f"/nodes/{i}/gates", message))

    deps = {n["id"]: n.get("dependsOn", []) for n in nodes}
    by_id = {n["id"]: n for n in nodes}

    # carried M12b (REQ-MIG-006, SDD 06 §8): in a migration plan the cutover, a phase 7 characterisation-tester node,
    # carries equivalence and depends, directly or transitively, on the SMEs' parallel-run-approval human gate.
    if plan.get("mode") == "migration" and not cycle:

        def approval(d: str) -> bool:
            dep = by_id.get(d)
            return dep is not None and dep["kind"] == "human-gate" and "parallel-run-approval" in dep["gates"]

        for i, node in enumerate(nodes):
            if node["kind"] == "human-gate" or node.get("agent") != "characterisation-tester" or node["phase"] != "7":
                continue
            if "equivalence" not in node["gates"]:
                message = f"{node['id']} is the migration's cutover: it needs the equivalence gate (SDD 06 §8)"
                issues.append(Issue("cutover-equivalence", f"/nodes/{i}/gates", message))
            if not _reaches(deps, node["id"], approval):
                message = (
                    f"{node['id']} is the migration's cutover: "
                    "it must depend on the SMEs' parallel-run-approval node (SDD 06 §8)"
                )
                issues.append(Issue("cutover-approval", f"/nodes/{i}/dependsOn", message))

    freeze = next((n for n in nodes if "spec-freeze-approval" in n["gates"]), None)
    if freeze and not cycle:
        for i, node in enumerate(nodes):
            if re.fullmatch(r"[3-8]", node["phase"]) and not _reaches(deps, node["id"], lambda d: d == freeze["id"]):
                message = f"{node['id']} (phase {node['phase']}) does not depend on the freeze node {freeze['id']}"
                issues.append(Issue("freeze-dependency", f"/nodes/{i}/dependsOn", message))
    return Result(issues)
