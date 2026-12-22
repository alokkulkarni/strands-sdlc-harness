"""merge_request at each level of a three-level change and the level verifies (M04 PR 8b; carried D-48, SH-ADR-0018,
SH-02 §6 "Merging at each level"; REQ-ORC-014, REQ-GOV-005, REQ-GOV-006, REQ-APR-005).

Ported from sdlc-harness `21adf8c` `packages/cli/test/pr-levels.test.ts`, `pr-levels-edges.test.ts` and
`three-level-flows.test.ts`. Upstream opened each level's PR with `harness pr open` (here M06's `pr_open`): the tests
record the PR as it records it, a node's `pr.number` and a phase cut's `pr.number` and `pr.head`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from gate_hooks import AUTHOR, record, review
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.governance import Governance, governance
from sdlc_state.plan_md import build_node_problems
from sdlc_state.pr_levels import level_approvers
from sdlc_state.templates import GateOwners
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    CHG,
    SPEC,
    clone_of,
    commit,
    extended,
    head,
    plan,
    requirements_claimed,
    save,
    three,
)
from test_gate_levels import (
    TAGGED,
    node_merged,
    on_github,
    requirements_reviewable,
)

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

ARCH = "docs/architecture/solution.md"


def verify(repo: Path, gh: FakeGitHub | None = None, *, node: str | None = None, phase: str | None = None) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=gh or FakeGitHub(), node=node, phase=phase)


def reviewed(three: Callable[..., Path], where: Path) -> tuple[Path, str]:  # noqa: F811
    """N02's run pushed its output on its node branch and its critic passed it at that head, the change on GitHub."""
    repo, node_head = requirements_reviewable(three, where)
    on_github(repo)
    record(repo, "N02-requirements", "critic-verdict", review())
    return repo, node_head


def verdict(node: str, gate: str, commit: str) -> str:
    """A critic's passing review of `commit`, as gate record writes it (schema-valid, or read_verdict ignores it)."""
    v = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": node,
        "gate": gate,
        "verdict": "pass",
        "reviewer": {
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": "c-2"},
        },
        "authors": [AUTHOR],
        "createdAt": "2026-12-18T10:00:00.000Z",
        "reviewedCommit": commit,
        "findings": [],
    }
    assert validate_schema("gate-verdict", v).ok
    return json.dumps(v)


def phase1_open(repo: Path, gh: FakeGitHub, run: Path, node_head: str) -> str:
    """N02's PR merged into p1-requirements by hand as merge_request merges it, and the phase's PR opened at that head
    (pr open --phase records its number and head). Returns the phase branch's head."""
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    p = plan(repo)
    cut = next(c for c in p["phases"] if c["phase"] == "1")
    phase_head = git(run, "rev-parse", "HEAD")
    cut.update(status="pr-open", pr={"number": 2, "head": phase_head})
    save(repo, p, "chore(harness): phase 1's PR opened (fixture)")
    return phase_head


# --- gate verify --node and --phase (SDD 02 §6 "Merging at each level") ---------------------------------------------


# New (the positive control of pr-levels.test.ts:418): a node whose own commits and passing review cover its head
def test_verify_node_passes_on_a_reviewed_node_branch(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = reviewed(three, tmp_path / "run")
    assert verify(repo, node="N02-requirements") == []


# New: a node with no verdict for its gate fails, naming who records it
def test_verify_node_fails_without_the_nodes_verdict(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_reviewable(three, tmp_path / "run")
    on_github(repo)
    assert verify(repo, node="N02-requirements") == [
        "N02-requirements has no critic-verdict verdict: its reviewer records it (gate record)"
    ]


# New (security review of 8b; upstream's coveredAt passes a verdict that names no commit): a writer node's review that
# names no reviewed commit covers no head, so it fails closed (gate record always names one)
def test_verify_node_fails_on_a_review_that_names_no_reviewed_commit(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, node_head = requirements_reviewable(three, tmp_path / "run")
    on_github(repo)
    v = json.loads(verdict("N02-requirements", "critic-verdict", node_head))
    del v["reviewedCommit"]
    put(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json", json.dumps(v))
    commit(repo, "chore(harness): a review naming no commit (fixture)")
    assert verify(repo, node="N02-requirements") == [
        "N02-requirements.critic-verdict names no reviewed commit: record the review again of the node branch's head"
    ]


# pr-levels.test.ts:418
def test_a_node_commit_without_its_trailer_or_touching_the_changes_state_fails_verify_node(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, run = requirements_claimed(three, tmp_path / "run")
    on_github(repo)
    put(run, f"{CHG}/evidence/forged.json", "{}\n")
    put(run, "README.md", "not the node's output\n")
    git(run, "add", "-A")
    git(run, *IDENTITY, "commit", "-q", "-m", "docs: requirements (no trailer)")
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    found = "\n".join(verify(repo, node="N02-requirements"))
    assert "carry no Harness-Node: N02-requirements trailer" in found
    assert ".harness/changes/CHG-0001" in found
    assert "change paths outside its outputs and plan file" in found


# New (upstream's coveredAt): a review whose node's outputs changed after it is stale
def test_verify_node_fails_on_a_review_the_nodes_later_outputs_outdate(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    repo, _ = reviewed(three, run)
    put(run, f"{SPEC}/requirements.md", "# Requirements, changed after the review\n")
    git(run, "add", "-A")
    git(run, *IDENTITY, "commit", "-q", "-m", TAGGED)
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    assert verify(repo, node="N02-requirements") == [
        "N02-requirements.critic-verdict is stale: the node's outputs changed after the review "
        f"({SPEC}/requirements.md): record the review again"
    ]


# pr-levels-edges.test.ts:470, its verify half (its merge refusal: PR 8c, with the exit fixture's re-freeze): a draft
# run amending the architecture needs the architecture's critic to review the draft run's head
def test_verify_node_of_a_refreeze_amending_the_architecture_needs_its_critics_review_of_the_draft_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    on_github(repo)
    s1 = f"{BRANCH}--N03-spec-s1"
    put(repo, ARCH, "# Accounts\n\nThe system, amended.\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "docs: the draft's architecture\n\nHarness-Node: N03-spec")
    git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{s1}")
    draft_head = head(repo)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    p = plan(repo)
    claim = {"runId": "sa-2", "executor": "claude-code", "leaseUntil": "2099-01-01T00:00:00.000Z"}
    for n in p["nodes"]:
        n["status"] = "complete"
        if n["id"] == "N03-spec":
            n.update(branch=s1, claim=claim)
    save(repo, p, "chore(harness): the re-freeze's draft run (fixture)")
    put(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json", verdict("N03-spec", "critic-verdict", draft_head))
    commit(repo, "chore(harness): record N03-spec.critic-verdict (fixture)")
    want = (
        f"the re-freeze amends {ARCH}: N05-solution-arch's critic-verdict must review the re-freeze's head "
        "(its critic records it again before the spec node's PR merges)"
    )
    assert want in verify(repo, node="N03-spec")
    arch = f"{CHG}/verdicts/N05-solution-arch.critic-verdict.json"
    put(repo, arch, verdict("N05-solution-arch", "critic-verdict", draft_head))
    commit(repo, "chore(harness): record N05-solution-arch.critic-verdict (fixture)")
    assert want not in verify(repo, node="N03-spec")


# pr-levels-edges.test.ts:208, its verify half on a node merge made by hand as merge_request makes it (merge_request's
# own merge: below)
def test_verify_phase_passes_on_an_approved_node_merge_and_fails_on_a_commit_pushed_onto_the_phase_branch(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    run = tmp_path / "run"
    repo, node_head = reviewed(three, run)
    gh = FakeGitHub()
    phase1_open(repo, gh, run, node_head)
    assert verify(repo, gh, phase="1") == []
    assert verify(repo, gh, node="N02-requirements") == []  # a merged node PR is read through the branching check
    side = clone_of(repo, tmp_path / "side")
    git(side, "switch", "-q", f"{BRANCH}--p1-requirements")
    put(side, "README.md", "changed\n")
    git(side, "add", "-A")
    git(side, *IDENTITY, "commit", "-q", "-m", "docs: straight onto the phase branch")
    git(side, "push", "-q", "origin", f"{BRANCH}--p1-requirements")
    found = verify(repo, gh, phase="1")
    assert any(re.search(r"moved since its PR's head was recorded", f) for f in found), found
    p = plan(repo)
    next(c for c in p["phases"] if c["phase"] == "1")["pr"]["head"] = head(side)
    save(repo, p, "chore(harness): phase 1's PR at its new head (fixture)")
    assert any("is no merge of a node PR" in f for f in verify(repo, gh, phase="1"))


# New (upstream's phaseVerifyProblems): a phase cut whose node has not merged its PR does not verify
def test_verify_phase_fails_while_a_writer_node_of_the_cut_has_not_merged(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = reviewed(three, tmp_path / "run")
    p = plan(repo)
    cut = next(c for c in p["phases"] if c["phase"] == "1")
    cut.update(status="pr-open", pr={"number": 2, "head": git(repo, "rev-parse", f"origin/{cut['branch']}")})
    save(repo, p, "chore(harness): phase 1's PR opened (fixture)")
    found = verify(repo, phase="1")
    assert any(f.startswith("N02-requirements is running: every writer node of") for f in found), found


# pr-levels-edges.test.ts:208's usage half, pr-levels.test.ts:543's verify half: one level, of a three-level change
def test_a_level_verify_names_one_level_of_a_three_level_change(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    extended: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    with pytest.raises(UsageError, match="a node or a phase, not both"):
        verify(repo, node="N02-requirements", phase="1")
    with pytest.raises(RefusedError, match="N02-requirements has no node branch: only a claimed writer node"):
        verify(repo, node="N02-requirements")
    with pytest.raises(RefusedError, match="phase 9 has no phase branch in CHG-0001"):
        verify(repo, phase="9")
    earlier = extended(earlier=True)
    with pytest.raises(RefusedError, match="gate verify --node is for a three-level change"):
        verify(earlier, node="N02-requirements")


# New (upstream reads an open cut gone from origin at an empty head): there is no head to verify, so it refuses
def test_verify_phase_of_an_open_cut_gone_from_origin_is_refused(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_reviewable(three, tmp_path / "run")
    on_github(repo)
    git(repo, "push", "-q", "origin", "--delete", f"{BRANCH}--p1-requirements")
    with pytest.raises(RefusedError, match=rf"{BRANCH}--p1-requirements has no head to verify: it is not on origin"):
        verify(repo, phase="1")


# pr-levels-edges.test.ts:536's verify --node half: a build node's plan file and window read at the node branch's head,
# whatever is checked out (node checkouts are the worker's, M07)
def test_a_build_nodes_plan_file_and_window_are_read_at_the_head_given_not_the_checkout(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three(remote=False)
    file = f"{SPEC}/plan/N09-build.md"
    filled = (
        "# N09-build\n\n## Files\n- `src/a.ts`\n\n## Order\nx\n\n## Risks\nx\n\n## Proof\nx\n\n## Departures\nnone\n"
    )
    git(repo, "switch", "-q", "-c", "phase")
    fork = head(repo)
    tips = {}
    for name, first, second in (
        ("a", ("src/a.ts", "export {};\n", "feat: code first"), (file, filled, "docs: the plan")),
        ("b", (file, filled, "docs: the plan"), ("src/a.ts", "export {};\n", "feat: code first")),
    ):
        git(repo, "switch", "-q", "-c", name, fork)
        for path, text, subject in (first, second):
            put(repo, path, text)
            git(repo, "add", "-A")
            git(repo, *IDENTITY, "commit", "-q", "-m", f"{subject}\n\nHarness-Node: N09-build")
        tips[name] = head(repo)
    git(repo, "switch", "-q", "phase")  # neither node branch checked out: no plan file on disk

    def problems(name: str) -> list[str]:
        return build_node_problems(
            repo, "CHG-0001", "N09-build", "develop", ["N09-build"], not_=[fork], head=tips[name]
        )

    assert re.search(
        r"first code commit [0-9a-f]{7} precedes the commit that filled its plan file", "; ".join(problems("a"))
    )
    assert problems("b") == []


# --- who approves a level's PR (ADR-0004, carried REQ-GOV-008, SDD §10) ---------------------------------------------


# A departure from upstream's levelApprovers (only regulated excluded the requester): in harness-fallback mode the
# approvals come from listed approvers, never the change's requester (ADR-0004); anything but GitHub's own enforcement
# of a lite or smart change counts as the fallback (fails closed)
@pytest.mark.parametrize(
    ("profile", "enforcement", "excluded"),
    [
        ("lite", "harness-fallback", True),
        ("lite", "github", False),
        ("regulated", "github", True),
        ("lite", "Github", True),
    ],
)
def test_the_requester_approves_a_level_pr_only_where_github_enforces_a_lite_or_smart_change(
    profile: str, enforcement: str, excluded: bool
) -> None:
    gov = Governance(
        squad="default",
        owners=GateOwners(("@po",), ("@tl",)),
        base="develop",
        integration="develop",
        requester="@tl",
        profile=profile,
        roster={},
        shared_agents=(),
        enforcement=enforcement,
    )
    who = level_approvers(gov, CATALOGUE, "@tl")
    assert who.approvers == ("@tl", "@po")
    assert ("@tl" in who.not_by) is excluded


# Owner decision 2026-12-21 (critic of 8b): in harness-fallback mode a requester that is no GitHub login (a git email,
# "unknown", none) cannot be compared with the reviews' logins, so the approval fails closed, and the record on the
# state branch must name one itself; where GitHub enforces the reviews of a lite change nothing is compared
@pytest.mark.parametrize(
    ("enforcement", "recorded", "named", "gap"),
    [
        ("harness-fallback", "tl@corp.com", "tl@corp.com", "tl@corp.com is not a GitHub login"),
        ("harness-fallback", "@tl", "unknown", "unknown is not a GitHub login"),
        ("harness-fallback", "", None, "the change's record on the state branch names no requester"),
        # feature.json is the change branch's word: it adds to the exclusion, never stands in for the record
        ("harness-fallback", "", "@tl", "the change's record on the state branch names no requester"),
        ("harness-fallback", "@tl", "@tl", ""),
        ("github", "tl@corp.com", "tl@corp.com", ""),
    ],
)
def test_a_fallback_requester_that_is_no_github_login_fails_closed(
    enforcement: str, recorded: str, named: str | None, gap: str
) -> None:
    gov = Governance(
        squad="default",
        owners=GateOwners(("@po",), ("@tl",)),
        base="develop",
        integration="develop",
        requester=recorded,
        profile="lite",
        roster={},
        shared_agents=(),
        enforcement=enforcement,
    )
    assert level_approvers(gov, CATALOGUE, named).gap == gap


# pr-levels.ts `levelApprovers`: the regulated change PR takes pr-approval's approvers (tech leads); every other level,
# and the lite change PR, the squad's tech leads and product owners
@pytest.mark.parametrize(
    ("profile", "level", "approvers"),
    [
        ("regulated", "change", ("@tl",)),
        ("regulated", "phase", ("@tl", "@po")),
        ("regulated", "node", ("@tl", "@po")),
        ("lite", "change", ("@tl", "@po")),
    ],
)
def test_the_regulated_change_pr_is_approved_by_pr_approvals_approvers(
    profile: str, level: str, approvers: tuple[str, ...]
) -> None:
    gov = Governance(
        squad="default",
        owners=GateOwners(("@po",), ("@tl",)),
        base="develop",
        integration="develop",
        requester="@dev",
        profile=profile,
        roster={},
        shared_agents=(),
    )
    assert level_approvers(gov, CATALOGUE, None, level=level).approvers == approvers


def test_governance_reads_the_enforcement_mode_from_the_base_branch(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    assert governance(repo, "CHG-0001", plan(repo), catalogue=CATALOGUE).enforcement == "harness-fallback"
