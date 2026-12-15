"""Plan templates (REQ-ORC-003, REQ-ORC-007; carried SDD 02 §1, §3, §8, §13), ported from sdlc-harness `21adf8c`
`packages/cli/src/templates.ts` with its cases from `packages/cli/test/review.test.ts` and `edges.test.ts`
(`plan/port-ledger-m04.md`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import UsageError
from sdlc_state.plan_create import slug
from sdlc_state.templates import LATER_PHASES, GateOwners, front_nodes, plan_mode, solution_arch_decision

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
OWNERS = GateOwners(product_owners=("@po",), tech_leads=("@tl",), smes=("@sme",))


# --- review.test.ts, "brownfield DAG (M3)" ---------------------------------------------------------------------------

NODES = front_nodes("CHG-0001", "brownfield", None, OWNERS, CATALOGUE)
BY_ID = {n["id"]: n for n in NODES}


def test_every_input_is_an_output_of_a_node_it_depends_on() -> None:
    for n in NODES:
        from_deps = {o for d in n["dependsOn"] for o in BY_ID[d]["outputs"]}
        for i in n["inputs"]:
            assert i in from_deps, f"{n['id']} reads {i}"


def test_b6_depends_on_every_b5_node() -> None:
    b6 = next(n for n in NODES if n.get("agent") == "migration-planner")
    b5 = [n["id"] for n in NODES if n["phase"] == "B5"]
    assert set(b5) <= set(b6["dependsOn"])


# --- edges.test.ts, "plan create edges" ------------------------------------------------------------------------------


def test_slugs_titles_to_at_most_40_characters_and_never_empty() -> None:
    assert slug("  Ünïcode & symbols!! ") == "n-code-symbols"
    assert slug("!!!") == "change"
    assert len(slug("a" * 30 + " " + "b" * 30)) == 40


# --- templates.ts behaviour the plan create cases rely on ------------------------------------------------------------


def test_plan_mode_records_the_brownfield_templates_and_refuses_the_rest() -> None:
    assert plan_mode("greenfield", None) == "greenfield"
    assert plan_mode("greenfield", "smoke") == "greenfield"
    assert plan_mode("brownfield", "docs-only") == "as-is"
    assert plan_mode("brownfield", "migration") == "migration"
    assert plan_mode("brownfield", "upgrade") == "upgrade"
    with pytest.raises(UsageError, match="unknown template: constructor"):
        plan_mode("greenfield", "constructor")
    with pytest.raises(UsageError, match="--template docs-only needs --mode brownfield"):
        plan_mode("greenfield", "docs-only")
    assert LATER_PHASES["smoke"] == ["6", "7"]


def test_a_gate_step_without_approvers_is_refused() -> None:
    no_smes = GateOwners(product_owners=("@po",), tech_leads=("@tl",))
    with pytest.raises(UsageError, match="no approvers for sme-rule-confirmation"):
        front_nodes("CHG-0001", "brownfield", None, no_smes, CATALOGUE)


def test_the_solution_arch_node_needs_sdlc_design_and_drawio_architect_and_names_the_fix() -> None:
    facts: dict[str, Any] = {
        "base": "develop",
        "release_prefix": "release/",
        "mode": "greenfield",
        "template": None,
        "squad": "default",
    }
    assert solution_arch_decision(**facts, plugins=["sdlc-design"], agents=["drawio-architect"]).add
    assert not solution_arch_decision(**{**facts, "base": "release/1"}, plugins=["sdlc-design"], agents=[]).add
    no_freeze = solution_arch_decision(**{**facts, "template": "smoke"}, plugins=[], agents=[])
    assert (no_freeze.add, no_freeze.notice) == (False, None)
    plugin = solution_arch_decision(**facts, plugins=[], agents=["drawio-architect"])
    assert not plugin.add
    assert plugin.notice is not None and "plugin sdlc-design is not enabled on develop: run sdlc init" in plugin.notice
    roster = solution_arch_decision(**facts, plugins=["sdlc-design"], agents=[])
    assert roster.notice is not None and "drawio-architect is not in squad default's roster on develop" in roster.notice
