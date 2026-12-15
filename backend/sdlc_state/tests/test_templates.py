"""Plan templates (REQ-ORC-003, REQ-ORC-007; carried SDD 02 §1, §3, §8, §13), ported from sdlc-harness `21adf8c`
`packages/cli/src/templates.ts` with its cases from `packages/cli/test/review.test.ts`, `edges.test.ts`,
`solution-arch.test.ts`, `init-plugins.test.ts` and `re-drifts.test.ts`
(`plan/port-ledger-m04.md`)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import UsageError
from sdlc_state.plan_create import slug
from sdlc_state.templates import (
    LATER_PHASES,
    MIGRATION_PLAN,
    TARGET_SPEC_INPUTS,
    GateOwners,
    SolutionArchDecision,
    front_nodes,
    init_fix,
    init_flags,
    plan_mode,
    solution_arch_decision,
)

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


# --- solution-arch.test.ts, "the solution-arch node: when plan create adds it" ----------------------------------------


def test_decides_from_the_four_facts() -> None:
    # upstream's last assertion names a platform squad file's roster line: platform mode is M13's
    facts: dict[str, Any] = {
        "base": "develop",
        "release_prefix": "release/",
        "mode": "brownfield",
        "template": "migration",
        "squad": "accounts",
    }
    both: dict[str, Any] = {"plugins": ["sdlc-core", "sdlc-design"], "agents": ["drawio-architect"]}
    assert solution_arch_decision(**facts, **both) == SolutionArchDecision(True)
    assert solution_arch_decision(**{**facts, "template": "docs-only"}, **both) == SolutionArchDecision(False)
    assert solution_arch_decision(**{**facts, "base": "release/2.1"}, **both) == SolutionArchDecision(False)
    notice = solution_arch_decision(**facts, plugins=[], agents=[]).notice
    assert notice is not None
    assert re.search(
        r"plugin sdlc-design is not enabled on develop: run sdlc init --mode brownfield --template migration "
        r"\(it enables",
        notice,
    )


def test_the_node_reads_the_requirements_and_in_brownfield_the_as_is_bundle() -> None:
    # upstream's intent input comes with intents (M13)
    green = front_nodes("CHG-0009", "greenfield", None, OWNERS, CATALOGUE, solution_arch=True)
    arch = green[-1]
    assert (arch["id"], arch["agent"], arch["phase"]) == ("N05-solution-arch", "drawio-architect", "2")
    assert arch["inputs"] == ["docs/specs/CHG-0009/requirements.md"]
    assert len(front_nodes("CHG-0009", "greenfield", "smoke", OWNERS, CATALOGUE, solution_arch=True)) == 4
    brown = front_nodes("CHG-0009", "brownfield", "upgrade", OWNERS, CATALOGUE, solution_arch=True)
    assert "docs/knowledge/as-is/" in brown[-1]["inputs"]


# --- init-plugins.test.ts ---------------------------------------------------------------------------------------------


def test_sdlc_init_with_the_plans_mode_and_template_merged_through_a_reviewed_pr() -> None:
    # upstream's roster-line fix for a platform squad file (`roleOf`, `rosterLineFix`) is M13's
    assert init_flags("greenfield", None) == ""
    assert init_flags("brownfield", "smoke") == " --mode brownfield"
    assert init_flags("as-is", "docs-only") == " --mode brownfield --template docs-only"
    assert init_flags("migration", "migration") == " --mode brownfield --template migration"
    assert init_flags("upgrade", None) == " --mode brownfield --template upgrade"
    assert init_fix("upgrade", "upgrade") == (
        "run sdlc init --mode brownfield --template upgrade (it enables the plugins and squad roles this work needs) "
        "and merge what it writes through a reviewed PR"
    )


# --- re-drifts.test.ts, "RE-1: one path for the migration plan" -------------------------------------------------------


def test_b6_writes_migration_planners_declared_outputs_and_the_brownfield_spec_node_reads_them() -> None:
    nodes = front_nodes("CHG-0001", "brownfield", None, OWNERS, CATALOGUE)
    b6 = next(n for n in nodes if n.get("agent") == "migration-planner")
    assert b6["outputs"] == [MIGRATION_PLAN, TARGET_SPEC_INPUTS]
    planner = (REPO / "definitions/agents/sdlc-modernise/migration-planner.md").read_text()
    declared = re.search(r"^outputs: (.*)$", planner, re.MULTILINE)
    assert declared is not None and json.loads(declared.group(1)) == b6["outputs"]
    # the SMEs' gate passes the plan on, as the parallel-run approval does: B7 reads the plan it approved
    gate = next(n for n in nodes if "sme-plan-approval" in n["gates"])
    assert gate["outputs"] == b6["outputs"]
    b7 = next(n for n in nodes if n.get("agent") == "characterisation-tester")
    assert {MIGRATION_PLAN, TARGET_SPEC_INPUTS} <= set(b7["inputs"])
    spec = next(n for n in nodes if n.get("agent") == "spec-author")
    assert b6["id"] in spec["dependsOn"]
    assert {MIGRATION_PLAN, TARGET_SPEC_INPUTS} <= set(spec["inputs"])
    # a greenfield spec node is unchanged
    green = front_nodes("CHG-0001", "greenfield", None, OWNERS, CATALOGUE)
    green_spec = next(n for n in green if n.get("agent") == "spec-author")
    assert green_spec["inputs"] == ["docs/specs/CHG-0001/requirements.md"]
