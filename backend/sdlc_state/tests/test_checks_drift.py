"""The config against what GitHub enforces (carried D-54; REQ-GOV-005, REQ-GOV-008; carried SH-10 §8): branch protection
and its required check on the integration branch and each branch of `git.protectedBranches` under `enforcement:
github`, required approvals in the regulated profile, and whether any check can report on the integration branch
against `github.checks`. Each mismatch comes with its fix; a read that fails is unknown, never a match.

Ported from sdlc-harness `21adf8c` `packages/cli/test/checks-drift.test.ts` (`githubDrift`) and
`checks-drift-cli.test.ts` (`verifyDrift`). Not carried: the auto-merge cases (`autoMergeProblem`, :166, :183, :398,
:409, and the auto-merge items of :218 and :269; no auto-merge, frozen REQ-GOV-005). Departure: the fixes name the
harness's harness-gates.yml template and the protection call itself, as `sdlc init` writes no workflows and no
branch protection file. Each case names its upstream test by line.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import git, onboarded, put, read
from sdlc_state.checks_drift import DriftItems, drift_items, verify_drift
from sdlc_state.github import BranchRules
from test_plan_claim import CATALOGUE

SLUG = "acme/shop"
UNPROTECTED = BranchRules(True, False, (), 0)
PROTECTED = BranchRules(True, True, ("harness gate verify",), 0)
GATES = ["harness-gates.yml"]
HOW = (
    "through a person's reviewed PR into develop, outside any change (sdlc init commits nothing, and no node of a "
    "change owns .harness/config.yaml)"
)


def protect(b: str) -> str:
    return (
        f"(acme/shop's Settings, Branches, or gh api -X PUT repos/acme/shop/branches/{b}/protection with its settings "
        "as the body)"
    )


def owners() -> FakeGitHub:
    """The owner's repository (upstream's OWNERS): no workflow, develop and main unprotected."""
    return FakeGitHub(rules_of={"develop": UNPROTECTED, "main": UNPROTECTED})


def matches() -> FakeGitHub:
    """Everything as the config says: protected with the required check, a workflow on develop."""
    return FakeGitHub(rules_of={"develop": PROTECTED, "main": PROTECTED}, workflows_of={"develop": GATES})


def config(profile: str = "lite", **github: Any) -> dict[str, Any]:
    return {
        "profile": profile,
        "git": {"integrationBranch": "develop", "protectedBranches": ["main", "develop", "release/*"]},
        "github": {
            "owner": "acme",
            "capabilities": {"branchProtection": True, "environmentReviewers": True},
            "enforcement": "github",
            **github,
        },
    }


def drift(gh: FakeGitHub, conf: dict[str, Any], tmp_path: Path) -> DriftItems:
    return drift_items(tmp_path, gh, SLUG, conf, regulated=CATALOGUE.is_regulated(conf["profile"]))


# checks-drift.test.ts:218: enforcement github with no protection and no checks, each with its fix
def test_the_owners_repository_names_each_mismatch_with_its_fix(tmp_path: Path) -> None:
    d = drift(owners(), config(), tmp_path)
    assert d.problems == [
        "github.enforcement: github and capabilities.branchProtection: true, but main has no branch protection on "
        "GitHub: protect main on GitHub, requiring the status check harness gate verify "
        f"{protect('main')}; harness gate verify runs "
        "from .github/workflows/harness-gates.yml (the harness's harness-gates.yml template); or set "
        "github.enforcement: harness-fallback in .harness/config.yaml through a person's reviewed PR into the "
        "integration branch, outside any change (sdlc init commits nothing, and no node of a change owns "
        ".harness/config.yaml)",
        "github.enforcement: github and capabilities.branchProtection: true, but develop has no branch protection on "
        "GitHub: protect develop on GitHub, requiring the status check harness gate verify "
        f"{protect('develop')}; harness gate verify "
        "runs from .github/workflows/harness-gates.yml (the harness's harness-gates.yml template); or set "
        "github.enforcement: harness-fallback in .harness/config.yaml through a person's reviewed PR into the "
        "integration branch, outside any change (sdlc init commits nothing, and no node of a change owns "
        ".harness/config.yaml)",
        "acme/shop has no CI checks (no workflow on develop, no required status check on develop): merge_request "
        "cannot tell a green PR: add a workflow that runs on pull_request (as the harness's harness-gates.yml "
        f"template does), or declare github.checks: none in .harness/config.yaml on develop (lite only) {HOW}",
    ]
    assert d.unknown == []
    # a pattern is not a branch: counted, never read
    assert d.notes == ["release/* is a pattern: not checked (its branches are not read)"]


# checks-drift.test.ts:235
def test_a_protected_base_with_its_required_check_and_a_workflow_has_nothing_to_report(tmp_path: Path) -> None:
    assert drift(matches(), config(), tmp_path) == DriftItems(
        [], [], ["release/* is a pattern: not checked (its branches are not read)"]
    )


# checks-drift.test.ts:250: protection that requires no status check; a branch not on GitHub is a note
def test_protection_without_a_required_check_and_a_branch_not_on_github(tmp_path: Path) -> None:
    gh = FakeGitHub(
        rules_of={"develop": BranchRules(True, True, (), 0), "main": BranchRules(False, False, (), 0)},
        workflows_of={"develop": GATES},
    )
    d = drift(gh, config(), tmp_path)
    assert d.problems == [
        "develop's protection requires no status check: require the status check harness gate verify on develop "
        f"{protect('develop')}: GitHub would merge a PR whose checks failed"
    ]
    assert "main is not on GitHub: not checked" in d.notes


# checks-drift.test.ts:269: github.checks: none against a workflow GitHub has; declared and true is no item
def test_github_checks_none_against_a_workflow_on_the_integration_branch(tmp_path: Path) -> None:
    gh = owners()
    gh.workflows_of["develop"] = GATES
    d = drift(gh, config(checks="none"), tmp_path)
    assert (
        f"github.checks: none, but 1 workflow on develop: remove github.checks from .harness/config.yaml on develop "
        f"{HOW}" in d.problems
    )
    ok = drift(owners(), config(checks="none"), tmp_path)
    assert not any("no CI checks" in p or "github.checks" in p for p in ok.problems)


# checks-drift.test.ts:285: the fallback claims no protection, so only the checks are compared
def test_the_fallback_compares_only_the_checks(tmp_path: Path) -> None:
    conf = config(enforcement="harness-fallback", capabilities={"branchProtection": False})
    d = drift(owners(), conf, tmp_path)
    assert [p.split(" (", 1)[0] for p in d.problems] == ["acme/shop has no CI checks"]


# checks-drift.test.ts:294: a read that fails is unknown, never a match
def test_a_read_that_fails_is_unknown_never_a_match(tmp_path: Path) -> None:
    gh = owners()
    gh.unreadable_rules_of["develop"] = "HTTP 403: Resource not accessible by integration"
    gh.unreadable_workflows = "HTTP 403: Resource not accessible by integration"
    d = drift(gh, config(), tmp_path)
    assert d.unknown == [
        "cannot read develop's protection on GitHub (HTTP 403: Resource not accessible by integration): unknown, "
        "never a match",
        "cannot read the workflows on develop (HTTP 403: Resource not accessible by integration): unknown, never a "
        "match",
    ]
    assert not any("develop" in p for p in d.problems)


# checks-drift.test.ts:315: regulated: required approvals where readable (a ruleset, or classic protection with admin
# access), else a note; lite never reads them
def test_regulated_reads_required_approvals_and_an_unreadable_count_is_a_note(tmp_path: Path) -> None:
    gh = matches()
    gh.approvals_of["develop"] = 0
    d = drift(gh, config("regulated"), tmp_path)
    assert d.problems == [
        "develop's protection requires no approving review: the regulated profile needs one: require an approving "
        f"review on develop {protect('develop')}"
    ]
    assert (
        "main's required approvals: unknown (cannot read main's protection settings: HTTP 403: Resource not "
        "accessible by integration; they need admin access)" in d.notes
    )
    assert d.unknown == []
    ruleset = matches()
    ruleset.rules_of["develop"] = BranchRules(True, True, ("harness gate verify",), 1)
    ruleset.approvals_of["main"] = 2
    assert drift(ruleset, config("regulated"), tmp_path).problems == []
    assert "approvals develop" not in ruleset.drift_reads
    lite = matches()
    drift(lite, config(), tmp_path)
    assert not any(r.startswith("approvals") for r in lite.drift_reads)


# checks-drift.test.ts:378 (review round 1): a base GitHub says is not there is unknown, never none
def test_an_integration_branch_not_on_github_is_unknown_once(tmp_path: Path) -> None:
    gh = owners()
    gh.rules_of["develop"] = BranchRules(False, False, (), 0)
    d = drift(gh, config(), tmp_path)
    assert d.unknown == ["develop is not on GitHub (the integration branch): unknown, never a match"]


# checks-drift.test.ts:389 (review round 1): the integration branch is compared whatever git.protectedBranches says
def test_the_integration_branch_is_compared_even_when_protected_branches_leaves_it_out(tmp_path: Path) -> None:
    conf = config()
    conf["git"]["protectedBranches"] = ["main"]
    d = drift(owners(), conf, tmp_path)
    assert any(
        p.startswith("github.enforcement: github and capabilities.branchProtection: true, but develop has no")
        for p in d.problems
    )
    assert d.notes == []


# checks-drift.test.ts:437 (DEV-292): each config fix names the integration branch and says how the change reaches it
def test_each_config_fix_names_the_integration_branch(tmp_path: Path) -> None:
    gh = FakeGitHub(rules_of={"trunk": UNPROTECTED, "main": UNPROTECTED})
    conf = config()
    conf["git"] = {"integrationBranch": "trunk", "protectedBranches": ["main", "trunk"]}
    none = "\n".join(drift(gh, conf, tmp_path).problems)
    assert (
        "declare github.checks: none in .harness/config.yaml on trunk (lite only) through a person's reviewed PR "
        "into trunk, outside any change" in none
    )
    assert "develop" not in none
    gh.workflows_of["trunk"] = GATES
    conf["github"] = {**conf["github"], "checks": "none", "enforcement": "harness-fallback"}
    declared = "\n".join(drift(gh, conf, tmp_path).problems)
    assert (
        "github.checks: none, but 1 workflow on trunk: remove github.checks from .harness/config.yaml on trunk "
        "through a person's reviewed PR into trunk, outside any change" in declared
    )
    assert "develop" not in declared and "the integration branch" not in declared


# without git.protectedBranches, upstream's default list: main, the integration branch and the release prefix's pattern
def test_without_protected_branches_the_default_list_is_compared(tmp_path: Path) -> None:
    conf = config()
    conf["git"] = {"integrationBranch": "develop", "releaseBranchPrefix": "rel/"}
    gh = matches()
    d = drift(gh, conf, tmp_path)
    assert d.notes == ["rel/* is a pattern: not checked (its branches are not read)"]
    assert {"rules main", "rules develop"} <= set(gh.drift_reads)


# --- verify_drift: what gate verify and merge_request report --------------------------------------------------------


def onboarded_with(tmp_path: Path, profile: str = "lite", **github: Any) -> Path:
    """An onboarded repository whose .harness/config.yaml has a `github` block (unless none is given)."""
    repo, _ = onboarded(tmp_path, remote=False, profile=profile)
    if github:
        block = "".join(f"  {k}: {v}\n" for k, v in github.items())
        put(repo, ".harness/config.yaml", f"{read(repo, '.harness/config.yaml')}github:\n{block}")
    return repo


def on_github(repo: Path) -> None:
    git(repo, "remote", "add", "origin", f"git@github.com:{SLUG}.git")


# checks-drift-cli.test.ts:168: nothing to compare without a github block or a GitHub origin, and no reads
def test_nothing_to_compare_without_a_github_block_or_a_github_origin(tmp_path: Path) -> None:
    gh = owners()
    bare = onboarded_with(tmp_path / "a")
    on_github(bare)
    assert verify_drift(bare, gh, catalogue=CATALOGUE) == ([], [], [])
    block = onboarded_with(tmp_path / "b", owner="acme", enforcement="github")
    assert verify_drift(block, gh, catalogue=CATALOGUE) == ([], [], [])
    assert gh.drift_reads == []
    # an origin that is not a github.com URL is said so, never compared (upstream's round 2)
    git(block, "remote", "add", "origin", "https://gitlab.example.com/acme/shop.git")
    assert verify_drift(block, gh, catalogue=CATALOGUE) == (
        [],
        ["github: origin is not a github.com repository: the config is not compared with GitHub"],
        [],
    )
    assert gh.drift_reads == []


# checks-drift-cli.test.ts:104, :131: lite reports each item as a warning, regulated as a failure; notes apart
@pytest.mark.parametrize("profile", ["lite", "regulated"])
def test_lite_warns_and_regulated_fails_with_notes_apart(tmp_path: Path, profile: str) -> None:
    repo = onboarded_with(tmp_path, profile, owner="acme", enforcement="github")
    on_github(repo)
    d = verify_drift(repo, owners(), catalogue=CATALOGUE)
    items = d.failures if profile == "regulated" else d.warnings
    assert (d.warnings if profile == "regulated" else d.failures) == []
    assert any(x.startswith("github: github.enforcement: github, but develop has no branch protection") for x in items)
    assert any(x.startswith("github: acme/shop has no CI checks") for x in items)
    assert d.notes == ["github: release/* is a pattern: not checked (its branches are not read)"]
    unknown = owners()
    unknown.unreadable_rules_of["develop"] = "HTTP 403: Forbidden"
    failed = verify_drift(repo, unknown, catalogue=CATALOGUE)
    assert any(
        x.startswith("github: cannot read develop's protection on GitHub")
        for x in (failed.failures if profile == "regulated" else failed.warnings)
    )
    matched = matches()
    matched.approvals_of.update(develop=1, main=1)
    assert verify_drift(repo, matched, catalogue=CATALOGUE) == (
        [],
        [],
        ["github: release/* is a pattern: not checked (its branches are not read)"],
    )


def test_a_regulated_change_whose_approvals_cannot_be_read_still_passes(tmp_path: Path) -> None:
    repo = onboarded_with(tmp_path, "regulated", owner="acme", enforcement="github")
    on_github(repo)
    gh = matches()
    gh.approvals_of["develop"] = 1
    d = verify_drift(repo, gh, catalogue=CATALOGUE)
    assert d.failures == []
    assert any(n.startswith("github: main's required approvals: unknown") for n in d.notes)


# gh's own message where the client kept it (GhError's stderr), never the command line it ran
def test_an_unreadable_read_names_ghs_message(tmp_path: Path) -> None:
    class GhFailedError(RuntimeError):
        stderr = "gh: Resource not accessible by integration (HTTP 403)\n"

    class Refusing(FakeGitHub):
        def workflows(self, root: Path, ref: str) -> list[str]:
            raise GhFailedError(f"gh api repos/acme/shop/contents/.github/workflows?ref={ref}: HTTP 403")

    d = drift(Refusing(rules_of={"develop": UNPROTECTED, "main": UNPROTECTED}), config(), tmp_path)
    assert d.unknown == [
        "cannot read the workflows on develop (Resource not accessible by integration (HTTP 403)): unknown, never a "
        "match"
    ]
