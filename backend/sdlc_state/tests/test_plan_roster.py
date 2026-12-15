"""plan validate: roster and approvers (REQ-SQD-005, REQ-ORC-003, REQ-GOV-006; carried SDD 02 §3, §12, SDD 10 §5, D-35).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-roster.test.ts`: plan validate rejects agents outside the
squad's roster and the platform's shared teams, and human-gate approvers who are not that gate's owners on the base
branch — in the regulated profile, the requester. Its plan create cases were ported with plan create (PR 2b).
Upstream's `--approvers` become the squad's gate owners as its `harness init` wrote them: product owners from
specFreeze, tech leads from specFreeze and prApproval.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from init_files import PLATFORM
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import plan_validate

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
PLAN = ".harness/changes/CHG-0001/plan.json"
SQUAD_FILE = ".harness/squads/default.yaml"


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    yield


def owners(spec_freeze: list[str], pr_approval: list[str]) -> dict[str, list[str]]:
    return {"productOwners": spec_freeze, "techLeads": list(dict.fromkeys([*spec_freeze, *pr_approval]))}


@pytest.fixture
def change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """A single team, one change by @dev (upstream's `change`)."""

    def make(
        *, profile: str = "lite", spec_freeze: list[str] | None = None, pr_approval: list[str] | None = None
    ) -> Path:
        repo, _ = onboarded(
            tmp_path / "scratch",
            profile=profile,
            owners=owners(spec_freeze or ["@po", "@lead"], pr_approval or ["@tl"]),
        )
        if profile == "regulated":
            monkeypatch.setenv("GITHUB_ACTOR", "@dev")
            plan_create(repo, PlanCreateOptions(title="Roster"), catalogue=CATALOGUE)
            monkeypatch.delenv("GITHUB_ACTOR")
        else:
            plan_create(repo, PlanCreateOptions(title="Roster", requested_by="@dev"), catalogue=CATALOGUE)
        return repo

    return make


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def edit(repo: Path, change: Callable[[Any], object]) -> None:
    p = plan(repo)
    change(p)
    put(repo, PLAN, f"{json.dumps(p, indent=2)}\n")
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: edit the plan (fixture)")


def agent_node(node_id: str, agent: str, after: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": "agent",
        "agent": agent,
        "phase": "2",
        "description": "fixture",
        "inputs": [],
        "outputs": [],
        "dependsOn": [after],
        "gates": [],
        "status": "pending",
    }


def freeze_gate(p: Any) -> Any:
    return next(n for n in p["nodes"] if "spec-freeze-approval" in n["gates"])


def messages(repo: Path, rule: str | None = None) -> list[str]:
    return [i.message for i in plan_validate(repo, catalogue=CATALOGUE).issues if rule is None or i.rule == rule]


def test_a_created_plan_passes(change: Callable[..., Path]) -> None:
    assert plan_validate(change(), catalogue=CATALOGUE).ok


def test_rejects_an_agent_outside_the_squads_roster_the_platforms_shared_release_team_is_allowed(
    change: Callable[..., Path],
) -> None:
    repo = change()
    edit(
        repo,
        lambda p: p["nodes"].extend(
            [
                agent_node("N90-java", "java-engineer", "N01-clarify"),
                agent_node("N91-release", "release-manager", "N01-clarify"),
            ]
        ),
    )
    # (the fixture node also lacks java-engineer's gates: that is plan validate's older rule)
    roster = messages(repo, "roster")
    assert len(roster) == 1
    assert roster[0].startswith("N90-java: java-engineer is not in squad default's roster or the platform's shared")
    assert roster[0].endswith(
        "shared teams (develop): run sdlc init (it enables the plugins and squad roles this work needs) and merge what "
        "it writes through a reviewed PR"
    )


def test_reads_the_roster_from_the_base_branch_never_the_change_branch(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"].append(agent_node("N90-java", "java-engineer", "N01-clarify")))
    # the change adds the agent to its own copy of the squad: still rejected
    text = read(repo, SQUAD_FILE)
    assert "  reviewer:\n" in text
    put(
        repo,
        SQUAD_FILE,
        text.replace("  reviewer:\n", "  developer:\n    agents: [java-engineer]\n    instances: 1\n  reviewer:\n"),
    )
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: widen the roster on the change branch")
    assert any("java-engineer is not in squad default's roster" in m for m in messages(repo, "roster"))


def test_rejects_a_spec_freeze_approver_who_is_not_a_product_owner_or_tech_lead_of_the_squad(
    change: Callable[..., Path],
) -> None:
    repo = change()
    edit(repo, lambda p: freeze_gate(p)["approvers"].append("@stranger"))
    assert messages(repo) == [
        "N04-spec-freeze: approver @stranger may not give spec-freeze-approval (squad default on develop)"
    ]


def test_regulated_validate_rejects_the_requester_added_to_the_spec_freeze(change: Callable[..., Path]) -> None:
    repo = change(profile="regulated", spec_freeze=["@po", "@dev"])
    assert "@dev" not in freeze_gate(plan(repo))["approvers"]
    assert plan_validate(repo, catalogue=CATALOGUE).ok
    edit(repo, lambda p: freeze_gate(p)["approvers"].append("@dev"))
    assert messages(repo) == [
        "N04-spec-freeze: approver @dev is the requester: the regulated profile needs another person "
        "(carried SDD 10 §5)"
    ]


def test_regulated_a_gate_whose_only_approvers_besides_the_requester_are_jira_accounts_is_rejected(
    change: Callable[..., Path],
) -> None:
    # the squad is valid (each role lists @dev), but the requester leaves only a Jira contact for the spec freeze
    repo = change(profile="regulated", spec_freeze=["@dev", "jira:acc-po"], pr_approval=["@dev"])
    assert freeze_gate(plan(repo))["approvers"] == ["jira:acc-po"]
    issues = plan_validate(repo, catalogue=CATALOGUE).issues
    assert [i.rule for i in issues] == ["approver"]
    assert issues[0].message.startswith(
        "N04-spec-freeze: no approver of spec-freeze-approval is a GitHub login other than the requester: the "
        "regulated profile takes it only as a GitHub review by a listed login (carried owner decision 59); add a "
        "GitHub login"
    )


def test_regulated_jira_owners_beside_github_logins_are_contacts_the_plan_passes(change: Callable[..., Path]) -> None:
    repo = change(profile="regulated", spec_freeze=["@po", "jira:acc-po"])
    assert plan_validate(repo, catalogue=CATALOGUE).ok


def test_regulated_validate_refuses_once_the_bases_squad_lists_jira_only_product_owners(
    change: Callable[..., Path],
) -> None:
    repo = change(profile="regulated")
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    text = read(repo, SQUAD_FILE)
    assert '  productOwners: ["@po", "@lead"]\n' in text
    put(repo, SQUAD_FILE, text.replace('  productOwners: ["@po", "@lead"]\n', '  productOwners: ["jira:acc-po"]\n'))
    # regulated by the base's config alone: the platform file names no profile
    platform = PLATFORM.format(profile="regulated")
    assert read(repo, ".harness/platform.yaml") == platform
    put(repo, ".harness/platform.yaml", platform.replace("profile: regulated\n", ""))
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: jira-only product owners (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", branch)
    r = plan_validate(repo, catalogue=CATALOGUE)
    assert not r.ok
    assert [i.rule for i in r.issues] == ["governance"]
    assert "gateOwners.productOwners: the regulated profile needs at least one GitHub login" in r.issues[0].message


def test_lite_a_jira_only_approver_list_is_not_judged(change: Callable[..., Path]) -> None:
    repo = change(spec_freeze=["@dev", "jira:acc-po"], pr_approval=["@dev"])
    edit(repo, lambda p: freeze_gate(p).update(approvers=["jira:acc-po"]))
    assert plan_validate(repo, catalogue=CATALOGUE).ok


def test_a_change_whose_plan_names_another_squad_than_its_record_is_rejected(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p.update(squad="cards"))
    assert messages(repo) == ["plan.json names squad cards, but CHG-0001's record on harness-state names default"]


def test_a_human_gate_with_no_modelled_owners_is_left_to_its_verdict(change: Callable[..., Path]) -> None:
    # upstream's squadPlanIssues skips a gate whose owners are not modelled yet (prod-release-approval here): it is
    # checked when its verdict is recorded
    repo = change(profile="regulated")
    gate = {
        "id": "N90-release-approval",
        "kind": "human-gate",
        "phase": "2",
        "description": "fixture",
        "inputs": [],
        "outputs": [],
        "dependsOn": ["N04-spec-freeze"],
        "gates": ["prod-release-approval"],
        "approvers": ["@anyone"],
        "status": "pending",
    }
    edit(repo, lambda p: p["nodes"].append(gate))
    assert plan_validate(repo, catalogue=CATALOGUE).issues == []
