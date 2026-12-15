"""The plan DAG checks (REQ-ORC-003, REQ-ORC-014, REQ-MIG-006), ported with their cases from sdlc-harness `21adf8c`
`packages/core/test/plan.test.ts`."""

from __future__ import annotations

import copy
import json
from typing import Any

from core_oracle import DATA, REPO
from sdlc_core.definitions import load_agents
from sdlc_core.issues import Issue
from sdlc_core.load import read_data
from sdlc_core.plan import AgentGates, is_writer_node, validate_plan

PLAN: dict[str, Any] = read_data(DATA / "examples" / "plan.json")
LOADED = load_agents(REPO / "definitions" / "agents")
AGENTS = [a.id for a in LOADED]
AGENT_GATES = {
    a.id: AgentGates(
        must_pass=tuple((a.definition.get("gates") or {}).get("mustPass") or ()),
        produces=tuple((a.definition.get("gates") or {}).get("produces") or ()),
    )
    for a in LOADED
}


def clone() -> dict[str, Any]:
    return copy.deepcopy(PLAN)


def node(p: dict[str, Any], node_id: str) -> dict[str, Any]:
    return next(n for n in p["nodes"] if n["id"] == node_id)


def rules(p: object) -> list[str]:
    return [i.rule for i in validate_plan(p, agents=AGENTS).issues]


def full(p: object) -> list[Issue]:
    return validate_plan(p, agents=AGENTS, agent_gates=AGENT_GATES).issues


# --- plan DAG (REQ-ORC-003) ------------------------------------------------------------------------------------------


def test_the_example_plan_validates() -> None:
    assert validate_plan(PLAN, agents=AGENTS).issues == []


def test_detects_a_cycle() -> None:
    p = clone()
    first, last = p["nodes"][0], p["nodes"][-1]
    first["dependsOn"] = [*first.get("dependsOn", []), last["id"]]
    assert "cycle" in rules(p)


def test_rejects_an_unknown_agent() -> None:
    p = clone()
    next(n for n in p["nodes"] if n["kind"] != "human-gate")["agent"] = "no-such-agent"
    assert "unknown-agent" in rules(p)


def test_rejects_a_dependency_on_a_missing_node() -> None:
    p = clone()
    p["nodes"][1]["dependsOn"] = ["N99-missing"]
    assert "missing-dependency" in rules(p)


def test_rejects_duplicate_node_ids() -> None:
    p = clone()
    p["nodes"][1]["id"] = p["nodes"][0]["id"]
    assert "duplicate-node" in rules(p)


def test_skips_the_agent_check_when_no_agent_list_is_given() -> None:
    p = clone()
    next(n for n in p["nodes"] if n["kind"] != "human-gate")["agent"] = "no-such-agent"
    assert "unknown-agent" not in [i.rule for i in validate_plan(p).issues]


# --- plan rules (SDD 02 §3) ------------------------------------------------------------------------------------------


def test_the_example_plan_passes_the_full_rules() -> None:
    assert full(PLAN) == []


def test_rejects_an_agent_node_that_misses_one_of_its_agents_gates() -> None:
    p = clone()
    next(n for n in p["nodes"] if n.get("agent") == "backend-qa")["gates"] = ["critic-verdict"]
    issues = full(p)
    assert [i.rule for i in issues] == ["missing-gate"]
    assert "tests-red-first" in issues[0].message


def test_filters_gates_by_phase() -> None:
    # validator produces citations, but N12 is a greenfield node: not required there.
    p = clone()
    assert node(p, "N12-validate")["gates"] == ["validator"]
    assert full(p) == []
    b = clone()
    b["nodes"].append(
        {
            "id": "N20-characterise",
            "kind": "agent",
            "agent": "characterisation-tester",
            "phase": "B7",
            "inputs": [],
            "outputs": [],
            "dependsOn": [],
            "gates": ["critic-verdict"],
            "status": "pending",
        }
    )
    assert "characterisation-green" in ",".join(i.message for i in full(b))


def test_allows_extra_node_gates() -> None:
    p = clone()
    node(p, "N13-docs")["gates"].append("citations")
    assert full(p) == []


def test_rejects_a_human_gate_node_without_approvers() -> None:
    p = clone()
    next(n for n in p["nodes"] if n["kind"] == "human-gate")["approvers"] = []
    assert "no-approvers" in [i.rule for i in full(p)]


def test_rejects_a_phase_3_node_that_does_not_depend_on_the_freeze_node_and_what_depends_only_on_it() -> None:
    p = clone()
    node(p, "N06-design-ux")["dependsOn"] = ["N03-spec"]
    assert [(i.rule, i.message.split(" ")[0]) for i in full(p)] == [
        ("freeze-dependency", "N06-design-ux"),
        ("freeze-dependency", "N08-tests-web"),
    ]


def test_a_plan_without_a_freeze_node_has_no_freeze_rule_even_with_phase_3_nodes() -> None:
    p = clone()
    p["nodes"] = [n for n in p["nodes"] if n["id"] != "N04-spec-freeze"]
    for n in p["nodes"]:
        n["dependsOn"] = [d for d in n.get("dependsOn", []) if d != "N04-spec-freeze"]
    assert "freeze-dependency" not in [i.rule for i in full(p)]


def test_never_requires_equivalence() -> None:
    p = clone()
    p["nodes"].append(
        {
            "id": "N20-characterise",
            "kind": "agent",
            "agent": "characterisation-tester",
            "phase": "B7",
            "inputs": [],
            "outputs": [],
            "dependsOn": [],
            "gates": ["characterisation-green", "critic-verdict"],
            "status": "pending",
        }
    )
    p["nodes"].append(
        {
            "id": "N21-cutover",
            "kind": "agent",
            "agent": "characterisation-tester",
            "phase": "6",
            "inputs": [],
            "outputs": [],
            "dependsOn": ["N04-spec-freeze"],
            "gates": ["critic-verdict"],
            "status": "pending",
        }
    )
    assert full(p) == []


# --- migration cutover (REQ-MIG-006) ---------------------------------------------------------------------------------


def migration(*, gates: list[str] | None = None, approval: bool = True) -> dict[str, Any]:
    p = clone()
    p["mode"] = "migration"
    p["template"] = "migration"

    def tester(node_id: str, phase: str, node_gates: list[str], depends_on: list[str]) -> dict[str, Any]:
        n = copy.deepcopy(node(p, "N12-validate"))
        n.update(
            id=node_id,
            agent="characterisation-tester",
            phase=phase,
            gates=node_gates,
            dependsOn=depends_on,
            description=node_id,
        )
        return n

    p["nodes"].append(tester("N90-parallel-run-plan", "6", ["critic-verdict"], ["N11-security", "N12-validate"]))
    approval_node = copy.deepcopy(node(p, "N04-spec-freeze"))
    approval_node.update(
        id="N91-parallel-run-approval",
        phase="6",
        gates=["parallel-run-approval"],
        approvers=["@sme"],
        dependsOn=["N90-parallel-run-plan"],
    )
    p["nodes"].append(approval_node)
    behind = "N91-parallel-run-approval" if approval else "N90-parallel-run-plan"
    cutover_gates = gates if gates is not None else ["critic-verdict", "equivalence"]
    p["nodes"].append(tester("N92-cutover", "7", cutover_gates, [behind]))
    return p


def migration_rules(p: object) -> list[str]:
    return [i.rule for i in full(p) if i.rule.startswith("cutover")]


def test_accepts_a_cutover_with_equivalence_behind_the_parallel_run_approval() -> None:
    assert full(migration()) == []


def test_rejects_a_cutover_without_equivalence_or_not_behind_the_parallel_run_approval() -> None:
    assert migration_rules(migration(gates=["critic-verdict"])) == ["cutover-equivalence"]
    assert migration_rules(migration(approval=False)) == ["cutover-approval"]


def test_asks_nothing_of_a_plan_that_is_not_a_migration() -> None:
    p = migration(gates=["critic-verdict"], approval=False)
    p["mode"] = "greenfield"
    del p["template"]
    assert migration_rules(p) == []


# --- three-level plans (REQ-ORC-014) ---------------------------------------------------------------------------------


def three_level() -> dict[str, Any]:
    p = clone()
    p["branching"] = "three-level"
    for n in p["nodes"]:
        if is_writer_node(p, n):
            n["isolation"] = "worktree"
    return p


def test_tells_writer_nodes_from_state_only_nodes_and_human_gates() -> None:
    p = clone()
    state = f".harness/changes/{p['changeId']}/"
    agent = next(n for n in p["nodes"] if n["kind"] != "human-gate")
    assert not is_writer_node(p, {**agent, "outputs": [f"{state}clarifications.md"]})
    assert is_writer_node(p, {**agent, "outputs": [f"{state}x", "docs/x.md"]})
    assert not is_writer_node(p, {**agent, "outputs": []})
    # another change's state is outside this change's
    assert is_writer_node(p, {**agent, "outputs": [".harness/changes/CHG-9999/x"]})
    assert not is_writer_node(p, {**agent, "kind": "human-gate", "outputs": ["docs/x.md"]})


def test_a_three_level_plan_validates_with_isolation_worktree_on_its_writer_nodes_and_not_without() -> None:
    p = three_level()
    assert validate_plan(p, agents=AGENTS).issues == []
    writer = next(n for n in p["nodes"] if n.get("isolation") == "worktree")
    del writer["isolation"]
    assert rules(p) == ["writer-isolation"]
    del p["branching"]
    assert rules(p) == []


def test_the_schema_takes_phases_the_change_pr_node_branch_and_pr_and_awaiting_merge() -> None:
    p = three_level()
    p["phases"] = [
        {
            "phase": "1",
            "branch": "feature/CHG-0001-x--p1-requirements",
            "status": "merged",
            "pr": {"number": 3, "head": "a" * 40, "review": "https://github.com/o/r/pull/3#pullrequestreview-1"},
        },
        {"phase": "1", "branch": "feature/CHG-0001-x--p1-requirements-r2", "status": "pr-open", "pr": {"number": 9}},
        {"phase": "2", "branch": "feature/CHG-0001-x--p2-spec-s1", "status": "open"},
    ]
    p["pr"] = {"number": 2}
    writer = next(n for n in p["nodes"] if n.get("isolation") == "worktree")
    writer["branch"] = "feature/CHG-0001-x--N02-requirements"
    writer["pr"] = {"number": 3, "head": "b" * 40, "review": "https://github.com/o/r/pull/3#pullrequestreview-1"}
    writer["status"] = "awaiting-merge"
    # a node reopened after its PR merged keeps each earlier branch and merged PR (never deleted)
    writer["history"] = [
        {
            "branch": "feature/CHG-0001-x--N02-requirements-r0",
            "pr": {"number": 2, "head": "c" * 40, "review": "https://github.com/o/r/pull/2#pullrequestreview-1"},
        }
    ]
    assert validate_plan(p, agents=AGENTS).issues == []
    writer["history"] = [{"branch": "x"}]
    assert not validate_plan(p, agents=AGENTS).ok
    writer["history"] = []
    for bad in [
        {"phase": "1", "branch": "x", "status": "closed"},
        {"phase": "9", "branch": "x", "status": "open"},
        {"phase": "1", "status": "open"},
        {"phase": "1", "branch": "x", "status": "open", "pr": {"head": "c"}},
    ]:
        p["phases"] = [bad]
        assert not validate_plan(p, agents=AGENTS).ok, json.dumps(bad)
    p["phases"] = []
    p["branching"] = "two-level"
    assert not validate_plan(p, agents=AGENTS).ok


# --- departures from upstream (plan/port-ledger-m04.md) ---------------------------------------------------------------


def test_an_output_that_climbs_out_of_the_changes_state_is_a_writers() -> None:
    # fails closed (rule 21): a `..` segment, an absolute path or a backslash is not inside the change's state
    p = clone()
    state = f".harness/changes/{p['changeId']}/"
    agent = next(n for n in p["nodes"] if n["kind"] != "human-gate")
    for outside in [f"{state}../../src/x.py", f"{state}a/../../b", f"/{state}x", f"{state}..\\x", f"{state}./x/.."]:
        assert is_writer_node(p, {**agent, "outputs": [outside]}), outside
    assert not is_writer_node(p, {**agent, "outputs": [f"{state}a/b.md"]})


def test_a_deep_dependency_chain_is_checked_without_running_out_of_stack() -> None:
    p = clone()
    template = node(p, "N12-validate")
    chain = [{**copy.deepcopy(template), "id": f"N{i:04d}-chain", "phase": "1", "dependsOn": []} for i in range(2000)]
    for i in range(1, 2000):
        chain[i]["dependsOn"] = [f"N{i - 1:04d}-chain"]
    p["nodes"] = [*reversed(chain)]
    assert validate_plan(p).issues == []
    chain[0]["dependsOn"] = ["N1999-chain"]
    assert [i.rule for i in validate_plan(p).issues] == ["cycle"]
