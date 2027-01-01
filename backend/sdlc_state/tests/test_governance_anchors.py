"""Who may approve a change, read from outside it (REQ-GOV-006, REQ-SQD-005; carried D-35, SDD 10 §5, decision 15).

Ported from sdlc-harness `21adf8c` `packages/cli/test/governance.test.ts`. Upstream reaches most anchors through
`harness gate record`, `gate verify` (PR 5a) or `harness merge` (PR 8); here each case calls `governance()` itself, the
function those commands share, and then records the approval as upstream does (`gate record`, PR 4 of M04); the
`gate verify` and `merge` halves move with those commands (`plan/port-ledger-m04.md`). `governance-units.test.ts` 9 and
23 (`requesterGap`, spike b2) and `feature-jira.test.ts` 799 (plan validate's half; the requester is edited on the
state branch, since `feature start` is M13's) are here too.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from init_files import FULL, PLATFORM, SQUAD, owners_yaml
from scratch import IDENTITY, STATE, git, onboarded, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.gate_record import Recorded, RecordOptions, gate_record
from sdlc_state.gate_verify import gate_verify
from sdlc_state.governance import Governance, base_ref, gate_approvers, governance, requester_gap, squad_at
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import plan_validate
from sdlc_state.templates import GateOwners

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
CHG = ".harness/changes/CHG-0001"
OWNERS = GateOwners(("@po",), ("@tl",), ("@sme",))
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    yield


@pytest.fixture
def planned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """An onboarded repository with a bare origin and CHG-0001 planned by `requester` (upstream's `planned`)."""
    count = 0

    def make(
        *,
        profile: str = "lite",
        requester: str = "@dev",
        remote: bool = True,
        owners: dict[str, list[str]] | None = None,
    ) -> Path:
        nonlocal count
        count += 1
        repo, _ = onboarded(tmp_path / f"scratch-{count}", remote=remote, profile=profile, owners=owners)
        if profile == "regulated":
            monkeypatch.setenv("GITHUB_ACTOR", requester)
            plan_create(repo, PlanCreateOptions(title="X"), catalogue=CATALOGUE)
            monkeypatch.delenv("GITHUB_ACTOR")
        else:
            plan_create(repo, PlanCreateOptions(title="X", requested_by=requester), catalogue=CATALOGUE)
        return repo

    return make


def gov(repo: Path, base: str = "develop", profile: str | None = "lite", change: str = "CHG-0001") -> Governance:
    return governance(repo, change, {"baseBranch": base, "profile": profile}, catalogue=CATALOGUE)


def approve(repo: Path, who: str) -> Recorded:
    """`who`'s approval of HEAD, recorded with gate record --human --ref (upstream's `approve`)."""
    given = {
        "verdict": "pass",
        "reviewer": {"id": who},
        "reviewedCommit": git(repo, "rev-parse", "HEAD"),
        "findings": [],
    }
    o = RecordOptions("N04-spec-freeze", "spec-freeze-approval", json.dumps(given), human=True, ref=REF)
    return gate_record(repo, None, o, catalogue=CATALOGUE, github=FakeGitHub())


def edit_plan(repo: Path, edit: Callable[[Any], None], message: str) -> None:
    p = plan_json(repo)
    edit(p)
    put(repo, f"{CHG}/plan.json", json.dumps(p, indent=2))
    commit_all(repo, message)


def eve_approves(p: Any) -> None:
    for n in p["nodes"]:
        if n["id"] == "N04-spec-freeze":
            n["approvers"] = [*n["approvers"], "@eve"]


def plan_json(repo: Path) -> Any:
    return json.loads(read(repo, f"{CHG}/plan.json"))


def commit_all(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def squad_with(owners: dict[str, list[str]]) -> str:
    return SQUAD.format(owners=owners_yaml(owners))


def replace(repo: Path, file: str, old: str, new: str) -> None:
    text = read(repo, file)
    assert old in text
    put(repo, file, text.replace(old, new))


# --- governance (D-35) ------------------------------------------------------------------------------------------------


def test_reads_the_squads_owners_from_the_base_branch_and_the_requester_from_the_state_branch(
    planned: Callable[..., Path],
) -> None:
    repo = planned(remote=False)
    g = gov(repo)
    assert (g.squad, g.base, g.requester) == ("default", "develop", "@dev")
    assert g.platform == "origin"  # the squad file's platform: with the squad, its gateway team (ADR-0015)
    assert "@tl" in g.owners.tech_leads
    with pytest.raises(RefusedError, match=r"cannot read CHG-0099's record on harness-state"):
        gov(repo, change="CHG-0099")


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("no-platform", r"\.harness/platform\.yaml is not on no-platform: approvers are read from there"),
        ("bad-yaml", r"platform\.yaml on bad-yaml is not valid YAML"),
        ("bad-platform", r"platform\.yaml on bad-platform is invalid"),
        ("climbs-out", r"squad path \.\./x\.yaml leaves \.harness/"),
        ("bad-squad", r"\.harness/squads/default\.yaml on bad-squad is invalid"),
    ],
)
def test_refuses_a_base_branch_without_approvers_with_an_invalid_platform_or_squad_file_or_a_squad_path_out_of_harness(
    tmp_path: Path, name: str, why: str
) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    git(repo, "switch", "-q", "-c", name, "develop")
    if name == "no-platform":
        git(repo, "rm", "-q", ".harness/platform.yaml")
    elif name == "bad-yaml":
        put(repo, ".harness/platform.yaml", "id: [unclosed\n")
    elif name == "bad-platform":
        put(repo, ".harness/platform.yaml", "id: 7\n")
    elif name == "climbs-out":
        put(repo, ".harness/platform.yaml", PLATFORM.format(profile="lite").replace("squads/default.yaml", "../x.yaml"))
    else:
        put(repo, ".harness/squads/default.yaml", "id: default\n")
    commit_all(repo, f"test: {name}")
    with pytest.raises(RefusedError, match=why):
        squad_at(repo, f"refs/heads/{name}", name, catalogue=CATALOGUE)


def test_maps_each_human_gate_to_its_owners_and_fails_closed_on_any_other_gate() -> None:
    assert gate_approvers("spec-freeze-approval", OWNERS) == ["@po", "@tl"]
    assert gate_approvers("pr-approval", OWNERS) == ["@tl"]
    assert gate_approvers("sme-rule-confirmation", OWNERS) == ["@sme"]
    assert gate_approvers("sme-plan-approval", GateOwners((), ())) == []
    assert gate_approvers("prod-release-approval", OWNERS) == []


# --- governance anchors the change cannot move (critic review of D-35) ------------------------------------------------


def test_refuses_a_plan_that_moves_its_base_to_a_branch_listing_the_changes_own_approver(
    planned: Callable[..., Path],
) -> None:
    repo = planned()
    change = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "-c", "evil", "develop")
    put(repo, ".harness/squads/default.yaml", squad_with({**FULL, "productOwners": ["@po", "@eve"]}))
    commit_all(repo, "chore: eve owns the product here")
    git(repo, "push", "-q", "origin", "evil")
    git(repo, "switch", "-q", change)
    with pytest.raises(RefusedError, match=r"CHG-0001 was planned on develop \(harness-state\), not evil"):
        gov(repo, base="evil")

    def evil(p: Any) -> None:
        p["baseBranch"] = "evil"
        eve_approves(p)

    edit_plan(repo, evil, "chore: based on evil now")
    with pytest.raises(RefusedError, match=r"CHG-0001 was planned on develop \(harness-state\), not evil"):
        approve(repo, "@eve")


def test_refuses_a_change_that_edits_the_git_block_of_its_own_config(planned: Callable[..., Path]) -> None:
    repo = planned()
    replace(repo, ".harness/config.yaml", "  integrationBranch: develop\n", "  integrationBranch: evil\n")
    commit_all(repo, "chore: integrate somewhere else")
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml on this branch changes git\.integrationBranch"):
        gov(repo)
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml on this branch changes git\.integrationBranch"):
        approve(repo, "@po")


def test_refuses_when_the_plans_base_is_not_the_prs_base_github_base_ref(
    planned: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = planned()
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    with pytest.raises(RefusedError, match=r"the PR targets main, but CHG-0001's base is develop"):
        gov(repo)
    with pytest.raises(RefusedError, match=r"the PR targets main, but CHG-0001's base is develop"):
        approve(repo, "@po")


def test_regulated_reads_the_requester_from_origins_state_branch_even_when_this_checkout_lacks_it(
    planned: Callable[..., Path],
) -> None:
    repo = planned(profile="regulated", requester="@tl")
    feature = json.loads(read(repo, f"{CHG}/feature.json"))
    put(repo, f"{CHG}/feature.json", json.dumps({**feature, "requestedBy": "@someone"}))
    commit_all(repo, "chore: someone else asked for it")
    git(repo, "update-ref", "-d", f"refs/remotes/origin/{STATE}")
    if git(repo, "branch", "--list", STATE):
        git(repo, "branch", "-q", "-D", STATE)
    assert gov(repo, profile="regulated").requester == "@tl"
    with pytest.raises(RefusedError, match=r"the requester @tl cannot approve in the regulated profile"):
        approve(repo, "@tl")


# governance.test.ts:217
def test_regulated_a_login_without_at_is_the_same_person_as_with_it(planned: Callable[..., Path]) -> None:
    # The squad lists people without @, which the schema allows.
    repo = planned(profile="regulated", requester="@tl", owners={"productOwners": ["po"], "techLeads": ["po", "tl"]})
    with pytest.raises(RefusedError, match=r"requester .*tl cannot approve in the regulated profile"):
        approve(repo, "tl")


def test_a_change_based_on_a_release_branch_takes_its_owners_from_the_integration_branch(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path)
    git(repo, "switch", "-q", "-c", "release/1.0", "develop")
    put(repo, ".harness/squads/default.yaml", squad_with({**FULL, "productOwners": ["@po", "@eve"]}))
    commit_all(repo, "chore: eve owns the product on the release branch")
    git(repo, "push", "-q", "origin", "release/1.0")
    git(repo, "switch", "-q", "develop")
    plan_create(repo, PlanCreateOptions(title="Fix", base="release/1.0", requested_by="@dev"), catalogue=CATALOGUE)
    g = gov(repo, base="release/1.0")
    assert (g.base, g.integration) == ("release/1.0", "develop")
    assert g.owners.product_owners == ("@po",)

    def eve_and_phases_done(p: Any) -> None:
        eve_approves(p)
        for n in p["nodes"][:3]:  # phases 0 to 2 done: the freeze gate waits at the reviewed commit (DEV-099)
            n["status"] = "complete"

    edit_plan(repo, eve_and_phases_done, "chore: eve approves")
    with pytest.raises(RefusedError, match=r"@eve is not an approver of N04-spec-freeze on develop"):
        approve(repo, "@eve")
    approve(repo, "@po")


def test_refuses_when_origin_no_longer_has_the_base_branch(planned: Callable[..., Path]) -> None:
    repo = planned()
    git(repo, "push", "-q", "origin", "--delete", "develop")
    with pytest.raises(RefusedError, match=r"develop is not on origin: approvers are read from there"):
        gov(repo)
    with pytest.raises(RefusedError, match=r"develop is not on origin: approvers are read from there"):
        approve(repo, "@po")


def test_the_prs_base_is_the_anchor_a_change_that_also_forges_its_state_branch_is_refused_once_the_base_is_known(
    planned: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The change renames its state and integration branches and pushes both, so every local anchor agrees with it;
    # the PR's base (CI's GITHUB_BASE_REF) is what it cannot choose.
    repo = planned()
    change = git(repo, "branch", "--show-current")
    pivot = (
        read(repo, ".harness/config.yaml")
        .replace("  integrationBranch: develop\n", "  integrationBranch: evil\n")
        .replace("  stateBranch: harness-state\n", "  stateBranch: evil-state\n")
    )
    git(repo, "switch", "-q", "-c", "evil", "develop")
    put(repo, ".harness/config.yaml", pivot)
    put(repo, ".harness/squads/default.yaml", squad_with({**FULL, "productOwners": ["@po", "@eve"]}))
    commit_all(repo, "chore: eve's base")
    git(repo, "push", "-q", "origin", "evil")
    git(repo, "switch", "-q", "--orphan", "evil-state")
    put(repo, "features/CHG-0001.json", json.dumps({"baseBranch": "evil", "requestedBy": "@nobody"}))
    git(repo, "add", "features")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: a forged record")
    git(repo, "push", "-q", "origin", "evil-state")
    git(repo, "clean", "-qfdx")
    git(repo, "switch", "-q", "-f", change)
    put(repo, ".harness/config.yaml", pivot)
    p = plan_json(repo)
    p["baseBranch"] = "evil"
    eve_approves(p)
    put(repo, f"{CHG}/plan.json", json.dumps(p, indent=2))
    commit_all(repo, "chore: pivot")
    monkeypatch.setenv("GITHUB_BASE_REF", "develop")
    with pytest.raises(RefusedError, match=r"the PR targets develop, but CHG-0001's base is evil"):
        gov(repo, base="evil")
    with pytest.raises(RefusedError, match=r"the PR targets develop, but CHG-0001's base is evil"):
        approve(repo, "@eve")


def test_regulated_a_state_record_without_a_requester_refuses_rather_than_trust_the_changes_feature_json(
    planned: Callable[..., Path],
) -> None:
    repo = planned(profile="regulated", requester="@tl")
    change = git(repo, "branch", "--show-current")
    git(repo, "fetch", "-q", "origin", STATE)
    git(repo, "switch", "-q", "-c", "state-edit", "FETCH_HEAD")
    record = json.loads(read(repo, "features/CHG-0001.json"))
    del record["requestedBy"]
    put(repo, "features/CHG-0001.json", json.dumps(record))
    commit_all(repo, "chore: no requester")
    git(repo, "push", "-q", "origin", f"HEAD:{STATE}")
    git(repo, "switch", "-q", change)
    with pytest.raises(RefusedError, match=r"CHG-0001's record on harness-state names no requester"):
        gov(repo, profile="regulated")
    with pytest.raises(RefusedError, match=r"CHG-0001's record on harness-state names no requester"):
        approve(repo, "@po")


# --- owner decision 15: the profile and enforcement come from the base branch too -------------------------------------


def test_refuses_a_change_that_switches_its_own_profile_from_regulated_to_lite(planned: Callable[..., Path]) -> None:
    repo = planned(profile="regulated", requester="@tl")
    replace(repo, ".harness/config.yaml", "profile: regulated\n", "profile: lite\n")
    commit_all(repo, "chore: lite now")
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml on this branch changes profile from develop"):
        gov(repo, profile="lite")
    # the gate verify half (governance.test.ts 362): it fails, naming the switch
    found = gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub())
    assert any(
        f.startswith("governance: .harness/config.yaml on this branch changes profile from develop") for f in found
    ), found


def test_refuses_a_change_whose_plan_alone_claims_another_profile(planned: Callable[..., Path]) -> None:
    repo = planned(profile="regulated", requester="@tl")
    with pytest.raises(RefusedError, match=r"plan\.json says profile lite, but develop's config says regulated"):
        gov(repo, profile="lite")
    edit_plan(repo, lambda p: p.update(profile="lite"), "chore: the plan says lite")
    with pytest.raises(RefusedError, match=r"plan\.json says profile lite, but develop's config says regulated"):
        approve(repo, "@tl")


def test_refuses_a_change_that_switches_its_own_github_enforcement(planned: Callable[..., Path]) -> None:
    repo = planned()
    config = read(repo, ".harness/config.yaml")
    put(
        repo,
        ".harness/config.yaml",
        config
        + "github:\n  owner: acme\n  ownerType: organization\n"
        + "  capabilities:\n    branchProtection: true\n    environmentReviewers: true\n    teams: true\n"
        + "  enforcement: github\n",
    )
    commit_all(repo, "chore: claims github enforcement")
    with pytest.raises(RefusedError, match=r"changes github\.enforcement from develop"):
        gov(repo)
    with pytest.raises(RefusedError, match=r"changes github\.enforcement from develop"):
        approve(repo, "@po")


def test_a_plan_without_a_profile_is_not_lite_under_a_regulated_base(planned: Callable[..., Path]) -> None:
    repo = planned(profile="regulated", requester="@tl")
    with pytest.raises(RefusedError, match=r"plan\.json says profile none, but develop's config says regulated"):
        gov(repo, profile=None)
    edit_plan(repo, lambda p: p.pop("profile", None), "chore: no profile in the plan")
    with pytest.raises(RefusedError, match=r"plan\.json says profile none, but develop's config says regulated"):
        approve(repo, "@tl")


# --- beyond upstream's cases: what governance cannot read refuses (fails closed) --------------------------------------


def test_refuses_a_base_without_a_readable_config_and_a_record_that_is_not_json(
    planned: Callable[..., Path], tmp_path: Path
) -> None:
    repo = planned()
    change = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    put(repo, ".harness/config.yaml", "profile: [unclosed\n")
    commit_all(repo, "chore: a broken config (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", change)
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml on develop is not valid YAML"):
        gov(repo)
    git(repo, "switch", "-q", "develop")
    git(repo, "rm", "-q", ".harness/config.yaml")
    commit_all(repo, "chore: no config (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", change)
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml is not on develop: approvers are read from there"):
        gov(repo)
    wt = tmp_path / "state-wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt), f"refs/remotes/origin/{STATE}")
    put(wt, "features/CHG-0001.json", "not json")
    git(wt, *IDENTITY, "commit", "-q", "-am", "test: an unreadable record")
    git(wt, "push", "-q", "origin", f"HEAD:{STATE}")
    with pytest.raises(RefusedError, match=r"cannot read CHG-0001's record on harness-state"):
        gov(repo)


def test_refuses_a_change_that_switches_its_own_github_checks(planned: Callable[..., Path]) -> None:
    repo = planned()
    # the enforcement stays the base's (harness-fallback, the default): only checks changes
    put(
        repo,
        ".harness/config.yaml",
        read(repo, ".harness/config.yaml")
        + "github:\n  owner: acme\n  ownerType: organization\n"
        + "  capabilities:\n    branchProtection: true\n    environmentReviewers: true\n    teams: true\n"
        + "  enforcement: harness-fallback\n  checks: none\n",
    )
    commit_all(repo, "chore: no checks (fixture)")
    with pytest.raises(RefusedError, match=r"changes github\.checks from develop"):
        gov(repo)


def test_refuses_a_state_record_or_a_base_config_that_is_not_utf8(planned: Callable[..., Path], tmp_path: Path) -> None:
    repo = planned()
    change = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    (repo / ".harness/config.yaml").write_bytes(read(repo, ".harness/config.yaml").encode() + b"# \xff\n")
    commit_all(repo, "chore: a config that is not UTF-8 (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", change)
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml on develop is not UTF-8 text"):
        gov(repo)
    wt = tmp_path / "state-wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt), f"refs/remotes/origin/{STATE}")
    (wt / "features/CHG-0001.json").write_bytes(b'{"baseBranch": "develop", "requestedBy": "\xff"}')
    git(wt, *IDENTITY, "commit", "-q", "-am", "test: a record that is not UTF-8")
    git(wt, "push", "-q", "origin", f"HEAD:{STATE}")
    with pytest.raises(RefusedError, match=r"cannot read CHG-0001's record on harness-state"):
        gov(repo)


def test_a_key_the_base_sets_to_null_and_the_change_leaves_out_is_a_change(planned: Callable[..., Path]) -> None:
    # upstream compares JSON.stringify(own) with JSON.stringify(base): an absent key is not a null one
    repo = planned()
    change = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    replace(repo, ".harness/config.yaml", "  releaseBranchPrefix: release/\n", "  releaseBranchPrefix: null\n")
    commit_all(repo, "chore: a null prefix (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", change)
    replace(repo, ".harness/config.yaml", "  releaseBranchPrefix: release/\n", "")
    commit_all(repo, "chore: no prefix")
    with pytest.raises(RefusedError, match=r"changes git\.releaseBranchPrefix from develop"):
        gov(repo)


# --- base-safe.test.ts: the base is read without the repository's hooks (on base_ref, governance's reader) ----------


def test_the_bases_fetch_runs_none_of_the_repositorys_hooks(tmp_path: Path) -> None:
    repo, origin = onboarded(tmp_path)
    assert origin is not None
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    marker = tmp_path / "hook-ran"
    (hooks / "reference-transaction").write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    (hooks / "reference-transaction").chmod(0o755)
    git(repo, "config", "core.hooksPath", str(hooks))
    ref = base_ref(repo, "develop")
    assert git(repo, "rev-parse", ref) == git(origin, "rev-parse", "develop")
    assert not marker.exists()
    with pytest.raises(RefusedError, match=r"nowhere is not on origin"):
        base_ref(repo, "nowhere")


def test_without_a_remote_the_local_branch_is_read_a_missing_one_refuses(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    assert base_ref(repo, "main") == "refs/heads/main"
    with pytest.raises(RefusedError, match=r"release/9 does not exist"):
        base_ref(repo, "release/9")


# --- spike b2: approver ≠ requester only between like and like (governance-units.test.ts) ----------------------------


# governance-units.test.ts 9
def test_requester_gap_names_what_cannot_be_compared_and_nothing_when_it_can() -> None:
    assert requester_gap("@dev", ["@po", "@tl"]) is None
    assert requester_gap("jira:abc", ["jira:po"]) is None
    assert requester_gap("", ["@po"]) == "(none) is neither a GitHub login nor a jira: account"
    assert requester_gap("dev@example.com", ["@po"]) == "dev@example.com is neither a GitHub login nor a jira: account"
    assert requester_gap("@dev", ["jira:po"]) == "jira:po is a Jira account"
    assert requester_gap("jira:abc", ["@po"]) == "@po is a GitHub login"
    # regulated: a team among the owners could be the requester
    assert (requester_gap("@dev", ["@org/team"], strict=True) or "").startswith("@org/team is a team or an email")
    assert requester_gap("@dev", ["@org/team"]) is None


# governance-units.test.ts 23 (carried owner decision 59)
def test_regulated_jira_owners_are_contacts_and_a_jira_requester_is_never_comparable() -> None:
    assert requester_gap("@dev", ["@po", "jira:po"], strict=True) is None
    assert requester_gap("@dev", ["jira:po"], strict=True) is None
    assert (requester_gap("jira:abc", ["jira:po"], strict=True) or "").startswith(
        "jira:abc is a Jira account: the regulated profile compares GitHub logins only"
    )
    assert requester_gap("jira:abc", ["@po", "jira:po"], strict=True) == "@po is a GitHub login"
    # lite is unchanged
    assert requester_gap("@dev", ["@po", "jira:po"]) == "jira:po is a Jira account"
    assert requester_gap("jira:abc", ["jira:po"]) is None


# feature-jira.test.ts 799, at the library level: the requester is edited on the state branch, as upstream's fixture
def test_plan_validate_fails_a_regulated_plan_whose_requester_is_a_jira_account(planned: Callable[..., Path]) -> None:
    repo = planned(profile="regulated", requester="@tl")
    assert plan_validate(repo, catalogue=CATALOGUE).ok
    change = git(repo, "branch", "--show-current")
    git(repo, "fetch", "-q", "origin", STATE)
    git(repo, "switch", "-q", "-c", "state-edit", "FETCH_HEAD")
    record = json.loads(read(repo, "features/CHG-0001.json"))
    put(repo, "features/CHG-0001.json", json.dumps({**record, "requestedBy": "jira:acc-tl"}))
    commit_all(repo, "chore: requester (fixture)")
    git(repo, "push", "-q", "origin", f"HEAD:{STATE}")
    git(repo, "switch", "-q", change)
    messages = [i.message for i in plan_validate(repo, catalogue=CATALOGUE).issues]
    assert any("requester jira:acc-tl cannot be compared with approver @po" in m for m in messages), messages
