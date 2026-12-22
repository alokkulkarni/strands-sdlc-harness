"""evidence build: the change's evidence pack from its records (carried SDD 02 §6, §13; REQ-GOV-003, REQ-GOV-009,
REQ-MDL-003; carried DEV-195, DEV-219, DEV-268, DEV-291).

Ported from sdlc-harness `21adf8c` `packages/cli/test/evidence.test.ts` 96, 108, 118, 175, 184, 194, 286 (its build
half) and 355; `evidence-version.test.ts` 95; `evidence-review.test.ts` 233, 242, 250 (its build half) and 269;
`evidence-replaces.test.ts` 279; `evidence-review.test.ts` 170 and 331 (SARIF counting); `conformance.test.ts` 809, 843,
869, 888, 901, 918 and 949; `post-merge.test.ts` 437 (its evidence build refusal); `trace-rereview.test.ts` 263 (its
evidence half), at the library level (`evidence_build`, the agents' typed tool in M06, D-51). The change PR is read from
`FakeGitHub` (D-50).

Departures, each listed in the port ledger:
- the regulated pack ships the audit log first and references its records (auditRefs): the audit store comes in M13,
  so a regulated build refuses naming it (D-52) where upstream names the store's variables (evidence-review 242);
- the MCP list is read from the audit log's tool-call records, which the policy plugin writes from M06: until then it
  is left out with a warning (evidence.test.ts 153 waits for M06);
- `versions.harness` is the installed sdlc-state's version (upstream's `cliVersion()`, a build stamp of the CLI);
- an acceptance's `ref` is `PR #<n>`, upstream's own when the PR has no URL: `PullRequest` carries none (D-50);
- `pr` is a whole number from 1 to 2^53 - 1, given as an int (upstream's `--pr` parsing is the command's).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import git, put, read
from sdlc_core.schemas import validate_schema
from sdlc_state.conformance import conformance_acceptance, register_hash
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence import evidence_attach
from sdlc_state.evidence_pack import evidence_build
from sdlc_state.governance import governance
from sdlc_state.plan_complete import complete
from sdlc_state.plan_dag import active_plan
from test_conformance import ALL_MET, PARTIAL_ROWS, build, readied
from test_conformance_accepted import github
from test_freeze import CHG, SPEC, commit
from test_gate_verify import drafted, frozen
from test_plan_claim import CATALOGUE, edit

EVIDENCE = f"{CHG}/evidence/evidence.json"
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
ASKED = FakeGitHub(unreadable=True)  # any call to it fails: a build that asks GitHub reports it

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")

# the plugins this repository's onboarded fixture enables, each on its channel (upstream's enables sdlc-core only)
PLUGIN_VERSIONS = {
    p: "channel:stable"
    for p in ("sdlc-core", "sdlc-design", "sdlc-docs", "sdlc-modernise", "sdlc-quality", "sdlc-release", "sdlc-reverse")
}


def built(repo: Path, gh: FakeGitHub = ASKED, **options: Any) -> dict[str, Any]:
    return evidence_build(repo, None, catalogue=CATALOGUE, github=gh, **options)


def pack(repo: Path) -> Any:
    e = json.loads(read(repo, EVIDENCE))
    assert validate_schema("evidence-pack", e).issues == []
    return e


def config(repo: Path, text: str) -> None:
    path = repo / ".harness/config.yaml"
    path.write_text(f"{path.read_text()}{text}")


# evidence.test.ts:96 and 108 (carried REQ-MDL-003, D-29, D-42: a bypass run's evidence records modelAccess)
@pytest.mark.parametrize("access", ["claude-subscription", "bedrock"])
def test_records_a_lite_bypass_mode_as_model_access_and_the_default_none(
    change: Callable[..., Path], access: str
) -> None:
    repo = frozen(change)
    built(repo)
    assert "modelAccess" not in pack(repo)
    config(repo, f"models:\n  access: {access}\n")
    built(repo)
    assert pack(repo)["modelAccess"] == access


# checks-drift-cli.test.ts:360 (DEV-264, carried D-54): a config that declares github.checks: none records
# none-configured, and one that does not records no checks
def test_records_checks_none_configured_only_where_the_config_declares_it(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    built(repo)
    assert "checks" not in pack(repo)
    config(repo, "github:\n  owner: o\n  enforcement: github\n  checks: none\n")
    built(repo)
    assert pack(repo)["checks"] == "none-configured"


# evidence.test.ts:118
def test_before_the_pr_schema_valid_with_the_freeze_plan_verdicts_approvals_and_versions(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    r = built(repo)
    assert r["path"] == EVIDENCE
    e = pack(repo)
    assert r["evidence"] == e
    assert {k: e[k] for k in ("changeId", "profile", "requestedBy", "feature")} == {
        "changeId": "CHG-0001",
        "profile": "lite",
        "requestedBy": "@dev",
        "feature": {"squad": "default", "platform": "origin"},  # this fixture's change names its platform
    }
    assert e["pr"] == {"repo": "repo", "branch": git(repo, "branch", "--show-current"), "baseBranch": "develop"}
    assert e["specFreeze"]["approvedBy"] == "@po"
    assert list(e["specFreeze"]["files"]) == [
        f"{SPEC}/contracts/api.yaml",
        f"{SPEC}/requirements.md",
        f"{SPEC}/sdd.md",
    ]
    assert e["plan"]["nodes"] == []  # no node ran yet: executors are unknown (no made-up values)
    # every verdict file the change holds (this fixture marks N01/N02 complete by edit and reviews N05)
    assert e["verdicts"] == [
        f"{CHG}/verdicts/N03-spec.critic-verdict.json",
        f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json",
        f"{CHG}/verdicts/N05-solution-arch.critic-verdict.json",
    ]
    assert [{k: a[k] for k in ("gate", "by", "reference")} for a in e["approvals"]] == [
        {"gate": "spec-freeze-approval", "by": "@po", "reference": REF}
    ]
    # every enabled plugin, on the channel named explicitly (this fixture enables more than upstream's sdlc-core)
    assert e["versions"]["plugins"] == PLUGIN_VERSIONS
    assert "number" not in e["pr"]
    # New: the MCP list is read from the audit log's tool-call records, which the policy plugin writes from M06
    assert "mcp" not in e
    assert (
        "mcp: the MCP servers a change used are read from its audit log's tool calls, which the policy plugin records "
        "from M06 (D-52)" in r["warnings"]
    )


# evidence-version.test.ts:95 (versions.harness is the installed harness's version)
def test_versions_harness_is_the_installed_version(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    built(repo)
    assert pack(repo)["versions"]["harness"] == version("sdlc-state")


# evidence.test.ts:175 and evidence-review.test.ts:269
def test_after_the_pr_the_number_a_positive_whole_number(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    built(repo)
    built(repo, pr=42)
    assert pack(repo)["pr"]["number"] == 42
    for bad in (0, -1, 2**53, True):
        with pytest.raises(UsageError, match="a pull request number is a whole number from 1"):
            built(repo, pr=bad)


# evidence.test.ts:184
def test_refuses_a_plan_with_a_freeze_node_whose_spec_is_not_frozen_yet(change: Callable[..., Path]) -> None:
    repo = change()
    with pytest.raises(RefusedError, match=r"evidence needs the spec freeze \(CHG-0001 is not frozen yet\)"):
        built(repo)
    assert not (repo / EVIDENCE).exists()


def traceability(repo: Path, head: str, criteria: list[dict[str, Any]] | None = None) -> None:
    criterion = {"id": "AC-1", "tests": ["t::a", "t::b"], "code": [], "results": {"t::a": "pass", "t::b": "fail"}}
    put(
        repo,
        f"{CHG}/traceability.json",
        json.dumps(
            {
                "schemaVersion": 1,
                "changeId": "CHG-0001",
                "base": "a",
                "head": head,
                "requirements": [{"id": "REQ-STM-001", "inScope": True, "acceptanceCriteria": criteria or [criterion]}],
                "unmappedHunks": [],
            }
        ),
    )


# evidence.test.ts:194
def test_summarises_test_results_from_traceability_and_scans_from_attached_sarif(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    traceability(repo, git(repo, "rev-parse", "HEAD"))
    run = {
        "tool": {"driver": {"name": "semgrep"}},
        "results": [{"level": "error"}, {"level": "warning"}, {"level": "note"}],
    }
    put(repo, "semgrep.sarif", json.dumps({"version": "2.1.0", "runs": [run]}))
    evidence_attach(repo, None, kind="scan-report", path="semgrep.sarif")
    built(repo)
    e = pack(repo)
    assert e["tests"]["suites"] == [
        {
            "name": "traceability",
            "kind": "unit",
            "passed": 1,
            "failed": 1,
            "skipped": 0,
            "report": f"{CHG}/traceability.json",
        }
    ]
    assert e["security"] == {
        "scans": [
            {
                "tool": "semgrep",
                "kind": "sast",
                "blocking": 1,
                "critical": 0,
                "high": 1,
                "medium": 1,
                "low": 1,
                "report": f"{CHG}/evidence/scan-report/semgrep.sarif",
            }
        ],
        "sbom": "",
    }


# Beyond the cases (critic F-1): a test named under several criteria is one test of the suite, as upstream's results Map
# keyed by test name (evidence.ts:831) counts it
def test_a_test_under_several_criteria_counts_once_in_the_suite(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    shared = {"t::a": "pass", "t::b": "fail"}
    traceability(
        repo,
        git(repo, "rev-parse", "HEAD"),
        [
            {"id": "AC-1", "tests": ["t::a", "t::b"], "code": [], "results": shared},
            {"id": "AC-2", "tests": ["t::a"], "code": [], "results": {"t::a": "pass"}},
        ],
    )
    built(repo)
    suite = pack(repo)["tests"]["suites"][0]
    assert (suite["passed"], suite["failed"]) == (1, 1)


# evidence-review.test.ts:250, its build half (the read half is test_evidence.py's)
def test_refuses_evidence_built_on_a_traceability_that_is_not_for_this_branch(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    traceability(repo, "0" * 40)
    with pytest.raises(RefusedError, match=r"traceability.json is not for this branch"):
        built(repo)


# evidence.test.ts:286, its build half (the attach half is test_evidence_attach.py's)
def test_lists_the_attachments_and_the_sbom(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    put(repo, "sbom.json", "{}\n")
    evidence_attach(repo, None, kind="sbom", path="sbom.json", description="the SBOM")
    built(repo)
    e = pack(repo)
    assert e["attachments"] == [{"kind": "sbom", "path": f"{CHG}/evidence/sbom/sbom.json", "description": "the SBOM"}]
    assert e["security"]["sbom"] == f"{CHG}/evidence/sbom/sbom.json"


# evidence-replaces.test.ts:279
def test_lists_the_newest_report_and_notes_the_replaced_one(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    node = "N02-requirements"
    put(repo, "report.xml", '<testsuite failures="1"/>\n')
    evidence_attach(repo, None, kind="test-report", path="report.xml", node=node)
    put(repo, "r2.xml", '<testsuite failures="0"/>\n')
    evidence_attach(repo, None, kind="test-report", path="r2.xml", node=node, replaces=f"{node}.report.xml")
    r = built(repo)
    assert pack(repo)["attachments"] == [{"kind": "test-report", "path": f"{CHG}/evidence/test-report/{node}.r2.xml"}]
    assert (
        f"{CHG}/evidence/history/test-report/{node}.report.replaced-1.xml was replaced by "
        f"{CHG}/evidence/test-report/{node}.r2.xml; the evidence lists the newer"
    ) in r["notes"]


# evidence-review.test.ts:233
def test_lists_only_nodes_whose_executor_is_known_and_versions_name_the_channel(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)
    built(repo)
    e = pack(repo)
    assert e["plan"]["nodes"] == []
    assert e["versions"]["plugins"] == PLUGIN_VERSIONS
    # beyond upstream: a node that holds a claim lists the executor it runs on, with its attempts
    claim = {"runId": "r1", "executor": "claude-code", "leaseUntil": "2026-12-01T00:00:00Z"}
    edit(repo, lambda p: p["nodes"][1].update(status="running", claim=claim))
    built(repo)
    assert pack(repo)["plan"]["nodes"] == [
        {
            "id": "N02-requirements",
            "agent": "requirements-analyst",
            "executor": "claude-code",
            "attempts": 0,
            "status": "running",
        }
    ]


# trace-rereview.test.ts:263 (the evidence half: the node as plan complete leaves it; plan complete keeping the claim's
# executor is test_plan_complete.py's, so the two halves are driven apart)
def test_a_completed_node_keeps_the_executor_it_ran_on_so_evidence_lists_it(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)
    # as plan complete leaves a node claimed with `--executor copilot-cli`: complete, its executor kept
    edit(repo, lambda p: p["nodes"][-1].update(status="complete", executor="copilot-cli"))
    built(repo)
    last = active_plan(repo, None).plan["nodes"][-1]
    assert pack(repo)["plan"]["nodes"] == [
        {
            "id": last["id"],
            "agent": last["agent"],
            "executor": "copilot-cli",
            "attempts": last["attempts"],
            "status": "complete",
        }
    ]


# evidence-review.test.ts:242 (the audit store and auditRefs are M13's, D-52)
def test_regulated_evidence_refuses_naming_the_audit_store_m13(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_gate_verify import regulated

    repo = regulated(tmp_path, monkeypatch)
    with pytest.raises(RefusedError) as refused:
        built(repo)
    assert str(refused.value) == (
        "regulated evidence ships the change's audit log first and references its shipped records (auditRefs): the "
        "audit store comes in M13 (D-52); nothing was written"
    )
    assert not (repo / EVIDENCE).exists()


# evidence.test.ts:355 (a docs-only plan has no freeze and still builds evidence)
def test_a_plan_without_a_freeze_node_has_no_freeze_and_builds(change: Callable[..., Path]) -> None:
    repo = drafted(change)

    def docs_only(p: Any) -> None:
        p["nodes"] = [n for n in p["nodes"] if "spec-freeze-approval" not in n["gates"]]
        for n in p["nodes"]:
            n["dependsOn"] = [d for d in n["dependsOn"] if d != "N04-spec-freeze"]

    edit(repo, docs_only)
    built(repo)
    assert pack(repo)["specFreeze"] is None


# post-merge.test.ts:437, its evidence build refusal (carried DEV-291)
def test_a_post_merge_branch_builds_no_evidence(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    edit(repo, lambda p: p.update(branch="docs/CHG-0001-statements"))
    git(repo, "switch", "-q", "-c", "docs/CHG-0001-statements")
    with pytest.raises(RefusedError) as refused:
        built(repo)
    assert str(refused.value) == (
        "CHG-0001 has merged, and docs/CHG-0001-statements runs only its nodes after the merge: the change's evidence "
        "pack stands as its change PR merged it, so evidence build builds none here (gate verify asks for none on this "
        "branch); nothing was written"
    )


# --- conformance.test.ts: the evidence pack's conformance section (carried SDD 02 §13) ----------------------------


@pytest.fixture
def ready(tmp_path: Path) -> Callable[..., Path]:
    make = readied(tmp_path)

    def real(**options: Any) -> Path:
        """`ready` with a freeze record the evidence pack can carry (the shared fixture's is a placeholder)."""
        repo = make(**options)
        record = json.loads(read(repo, f"{CHG}/plan.json"))["specFreeze"]
        files = {f"{SPEC}/requirements.md": hashlib.sha256((repo / f"{SPEC}/requirements.md").read_bytes()).hexdigest()}
        put(repo, record, json.dumps({"files": files, "approvedBy": "@po", "approvedAt": "2026-12-01T00:00:00Z"}))
        commit(repo, "chore: freeze record (fixture)")
        return repo

    return real


def content_sha(repo: Path) -> str | None:
    return register_hash(read(repo, f"{CHG}/conformance.json"))


# conformance.test.ts:809
def test_with_the_pr_the_registers_hash_and_who_accepted_it_by_role_on_the_commit_they_reviewed(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    reviewed = git(repo, "rev-parse", "HEAD")
    put(repo, "docs/notes.md", "# Notes\n")
    commit(repo, "feat: unrelated, same register")
    head = git(repo, "rev-parse", "HEAD")
    # the product owner reviewed the register commit, not HEAD: that is the commit recorded; in lite only product
    # owners accept the register, so the tech lead is not listed
    gh = github(repo, ("po", reviewed), ("tl", head), ("someone", head))
    built(repo, gh, pr=7)
    assert pack(repo)["conformance"] == {
        "registerSha256": content_sha(repo),
        "acceptedBy": [{"login": "@po", "role": "product-owner", "ref": "PR #7", "commit": reviewed}],
    }


# conformance.test.ts:843
def test_regulated_the_product_owner_and_the_tech_lead_whose_reviews_satisfy_the_gate_each_in_its_role(
    ready: Callable[..., Path],
) -> None:
    repo = ready(profile="regulated")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    head = git(repo, "rev-parse", "HEAD")
    gh = github(repo, ("po", head), ("tl", head), ("dev", head))
    a = active_plan(repo, None)
    gov = governance(repo, a.change_id, a.plan, catalogue=CATALOGUE)
    failures, accepted_by = conformance_acceptance(repo, a, gov, gh, catalogue=CATALOGUE, pr=7)
    assert failures == []
    assert accepted_by == [
        {"login": "@po", "role": "product-owner", "ref": "PR #7", "commit": head},
        {"login": "@tl", "role": "tech-lead", "ref": "PR #7", "commit": head},
    ]


# conformance.test.ts:869
def test_a_profile_this_harness_does_not_know_asks_for_the_regulated_pair(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    gh = github(repo, ("po", git(repo, "rev-parse", "HEAD")))
    a = active_plan(repo, None)
    gov = governance(repo, a.change_id, a.plan, catalogue=CATALOGUE)
    from dataclasses import replace

    failures, accepted_by = conformance_acceptance(
        repo, a, replace(gov, profile="bespoke"), gh, catalogue=CATALOGUE, pr=7
    )
    assert any("needs approving reviews by a product owner and a tech lead, two people" in f for f in failures)
    assert accepted_by == []


# conformance.test.ts:888
def test_records_the_committed_register_and_warns_when_the_acceptance_cannot_be_read(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    committed = content_sha(repo)
    put(repo, f"{CHG}/conformance.json", read(repo, f"{CHG}/conformance.json").replace("CSV", "Csv"))
    r = built(repo, FakeGitHub(), pr=7)
    assert pack(repo)["conformance"] == {"registerSha256": committed, "acceptedBy": []}
    assert any(w.startswith("conformance: ") and "conformance.json" in w for w in r["warnings"]), r["warnings"]


# conformance.test.ts:901
def test_before_the_pr_or_with_every_row_met_no_acceptances_without_asking_github(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    built(repo)
    assert pack(repo)["conformance"] == {"registerSha256": content_sha(repo), "acceptedBy": []}
    build(repo, ALL_MET)
    commit(repo, "docs: every row met")
    built(repo, pr=7)  # ASKED: any call to GitHub fails
    assert pack(repo)["conformance"]["acceptedBy"] == []


# conformance.test.ts:918
def test_a_committed_register_that_is_not_a_json_object_gets_the_files_own_hash_with_a_warning(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    put(repo, f"{CHG}/conformance.json", "not json\n")
    commit(repo, "chore: a broken register (fixture)")
    r = built(repo)
    assert pack(repo)["conformance"]["registerSha256"] == hashlib.sha256(b"not json\n").hexdigest()
    assert (
        f"conformance: {CHG}/conformance.json is not a JSON object; registerSha256 is the file's own hash, which no "
        "acceptance binds to"
    ) in r["warnings"]


# conformance.test.ts:949
def test_a_change_without_a_register_has_no_conformance_section(ready: Callable[..., Path]) -> None:
    repo = ready(validator=False)
    built(repo)
    assert "conformance" not in pack(repo)


# evidence-review.test.ts:170 (critic M8: scan counting follows SARIF)
def test_scan_counting_uses_the_rules_level_skips_non_failures_maps_security_severity_one_entry_per_run(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    gitleaks = {
        "tool": {"driver": {"name": "gitleaks", "rules": [{"id": "aws", "defaultConfiguration": {"level": "error"}}]}},
        "results": [{"ruleId": "aws"}, {"ruleId": "aws", "level": "none"}, {"ruleId": "aws", "kind": "pass"}],
    }
    semgrep = {
        "tool": {"driver": {"name": "semgrep", "rules": [{"id": "sqli", "properties": {"security-severity": "9.8"}}]}},
        "results": [{"ruleId": "sqli", "level": "warning"}],
    }
    put(repo, "scan.sarif", json.dumps({"version": "2.1.0", "runs": [gitleaks, semgrep]}))
    evidence_attach(repo, None, kind="scan-report", path="scan.sarif")
    built(repo)
    report = f"{CHG}/evidence/scan-report/scan.sarif"
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    assert pack(repo)["security"]["scans"] == [
        {"tool": "gitleaks", "kind": "secrets", "blocking": 1, **counts, "high": 1, "report": report},
        {"tool": "semgrep", "kind": "sast", "blocking": 1, **counts, "critical": 1, "report": report},
    ]
    put(repo, "notes.txt", "not sarif\n")
    with pytest.raises(UsageError, match="not a SARIF report"):
        evidence_attach(repo, None, kind="scan-report", path="notes.txt")


# evidence-review.test.ts:331 (critic M9: only suppressions that are all accepted suppress)
def test_only_suppressions_that_are_all_accepted_suppress(change: Callable[..., Path]) -> None:
    repo = frozen(change)

    def result(*suppressions: dict[str, str]) -> dict[str, Any]:
        return {"ruleId": "r", "level": "error", "suppressions": list(suppressions)}

    results = [
        result({"kind": "inSource", "status": "rejected"}),
        result({"kind": "external", "status": "underReview"}),
        result({"kind": "inSource"}),
        result({"kind": "external", "status": "accepted"}),
        result({"kind": "inSource"}, {"kind": "external", "status": "rejected"}),
    ]
    run = {"tool": {"driver": {"name": "semgrep", "rules": [{"id": "r"}]}}, "results": results}
    put(repo, "scan.sarif", json.dumps({"version": "2.1.0", "runs": [run]}))
    evidence_attach(repo, None, kind="scan-report", path="scan.sarif")
    built(repo)
    scan = pack(repo)["security"]["scans"][0]
    assert (scan["high"], scan["blocking"]) == (3, 3)
