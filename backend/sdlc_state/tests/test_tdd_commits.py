"""The evidence pack's `tddCommits`: one red and one green result per acceptance criterion (carried REQ-AGT-007, SDD 10
§2; DEV-118, DEV-266, DEV-267; D-32 and owner decision 52 for the node's commit).

Ported from sdlc-harness `21adf8c`: `packages/cli/test/stacks.test.ts` 654, 722, 760, 845, 905, 955, 996, 1027, 1065
and 1095, through evidence build. A java + react change frozen and extended as upstream's `extendedChange` leaves it:
two QA nodes, then one build node per stack depending on both.

Departure: a report over 16 MiB (the harness's file-read cap, `MAX_FILE_BYTES`) is not read, where upstream's cap is
20 MB; evidence attach refuses such a file, so the case replaces the stored copy after attaching it. Not here: the
regulated build (regulated.test.ts 472, M13's audit store); 505 and 879's tddCommits half are
`test_evidence_complete.py`'s.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import record, tool
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence import evidence_attach
from test_evidence_build import EVIDENCE, built
from test_plan_extend import FREEZE, PLAN, SPEC, frozen, plan, run  # noqa: F401 (frozen is a fixture)

pytestmark = pytest.mark.usefixtures("no_actor")

CHG = ".harness/changes/CHG-0001"
REPORTS = f"{CHG}/evidence/test-report"
REQUIREMENTS = "## REQ-ACC-010 API\n- AC-1\n- AC-2\n- AC-3\n## REQ-ACC-011 Web\n- AC-1\n"
QA, WQA, JAVA, REACT = "N05-tests-backend", "N06-tests-web", "N07-build-java", "N08-build-react"


@pytest.fixture
def extended(frozen: Callable[..., Path]) -> Callable[..., Path]:  # noqa: F811 (the imported fixture)
    """Upstream's `extendedChange`: java and react, frozen with REQ-ACC-010 (3 criteria) and REQ-ACC-011 (1), then
    extended with service/ and web/ as their modules."""

    def make(profile: str = "lite") -> Path:
        plugins = "sdlc-core,sdlc-backend,sdlc-web,sdlc-quality"
        repo = frozen(stacks="java,react", plugins=plugins, profile=profile)
        put(repo, f"{SPEC}/requirements.md", REQUIREMENTS)
        sha = hashlib.sha256(REQUIREMENTS.encode()).hexdigest()
        files = {f"{SPEC}/requirements.md": sha}
        approved = {"approvedBy": "@po", "approvedAt": "2026-12-01T00:00:00Z", "requestedBy": "@dev"}
        put(repo, FREEZE, json.dumps({"schemaVersion": 1, "changeId": "CHG-0001", "files": files, **approved}))
        commit_all(repo, "chore: requirements and freeze record (fixture)")
        run(repo, "java=service", "react=web")
        return repo

    return make


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def junit(cases: list[tuple[str, bool]]) -> str:
    failures = sum(1 for _, ok in cases if not ok)
    lines = [
        f'  <testcase name="{name}" classname="t"/>'
        if ok
        else f'  <testcase name="{name}" classname="t"><failure message="expected"/></testcase>'
        for name, ok in cases
    ]
    return f'<testsuite tests="{len(cases)}" failures="{failures}">\n' + "\n".join(lines) + "\n</testsuite>\n"


def attach(repo: Path, node: str, file: str) -> None:
    evidence_attach(repo, None, kind="test-report", path=file, node=node)


def red_first(repo: Path, node: str, red: str, agent: str = "backend-qa") -> None:
    record(repo, node, "tests-red-first", tool(agent, reviewedCommit=red))


def tdd(repo: Path) -> Any:
    return json.loads(read(repo, EVIDENCE)).get("tddCommits")


def entry(ac: str, red: tuple[str, str], green: tuple[str, str]) -> dict[str, Any]:
    return {
        "ac": ac,
        "red": {"commit": red[0], "failed": 1, "passed": 0, "report": red[1]},
        "green": {"commit": green[0], "failed": 0, "passed": 1, "report": green[1]},
    }


# stacks.test.ts:654
def test_warns_never_invents_a_red_ac_with_no_green_report_and_a_build_node_with_no_trailer_commit(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False), ("REQ_ACC_010_AC2_b", False)]))
    attach(repo, QA, "r/red.xml")
    red_first(repo, QA, red)
    # the green report covers AC-1 only, and no commit names the build node yet
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True)]))
    attach(repo, JAVA, "r/green.xml")
    commit_all(repo, "chore: reports")
    first = built(repo)
    assert (
        f"tddCommits: no commit names {JAVA} (Harness-Node trailer); its green result is skipped" in first["warnings"]
    )
    assert tdd(repo) is None
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    green = commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    second = built(repo)
    assert (
        "tddCommits: REQ-ACC-010/AC-2 has a red result but no green one in N07-build-java's reports"
        in (second["warnings"])
    )
    assert tdd(repo) == [
        entry("REQ-ACC-010/AC-1", (red, f"{REPORTS}/{QA}.red.xml"), (green, f"{REPORTS}/{JAVA}.green.xml"))
    ]


# stacks.test.ts:722 (owner decision 52, D-32)
def test_reads_the_nodes_line_before_a_co_authored_by_paragraph_and_a_commit_naming_two_nodes_counts_for_each(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    tail = "\n\nCo-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}{tail}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False)]))
    attach(repo, QA, "r/red.xml")
    red_first(repo, QA, red)
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True)]))
    attach(repo, JAVA, "r/green.xml")
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    green = commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {QA}\nHarness-Node: {JAVA}{tail}")
    built(repo)
    assert tdd(repo)[0]["green"]["commit"] == green


# stacks.test.ts:760
def test_warns_never_records_a_red_with_no_failing_test_or_a_green_that_does_not_pass(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}")
    cases = [("REQ_ACC_010_AC1_a", True), ("REQ_ACC_010_AC2_b", False), ("REQ_ACC_010_AC3_c", False)]
    put(repo, "r/red.xml", junit(cases))
    attach(repo, QA, "r/red.xml")
    red_first(repo, QA, red)
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    green = commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    put(
        repo,
        "r/green.xml",
        junit([("REQ_ACC_010_AC1_a", True), ("REQ_ACC_010_AC2_b", False), ("REQ_ACC_010_AC3_c", True)]),
    )
    attach(repo, JAVA, "r/green.xml")
    # a build node's gates do not carry tests-red-first, so its red and green reports never mix
    with pytest.raises((UsageError, RefusedError)):
        red_first(repo, JAVA, red)
    commit_all(repo, "chore: reports")
    warnings = built(repo)["warnings"]
    assert f"tddCommits: REQ-ACC-010/AC-1: no test fails at the red commit ({QA})" in warnings
    assert f"tddCommits: REQ-ACC-010/AC-2: the green result has failing tests or none passing ({JAVA})" in warnings
    assert tdd(repo) == [
        entry("REQ-ACC-010/AC-3", (red, f"{REPORTS}/{QA}.red.xml"), (green, f"{REPORTS}/{JAVA}.green.xml"))
    ]


# stacks.test.ts:845
def test_needs_the_red_commit_before_the_green_names_each_reports_sha256_and_warns_per_ac(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    # the code commit comes first, the "red" test commit after it: red is not an ancestor of green
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False), ("REQ_ACC_099_AC1_x", False)]))
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True), ("REQ_ACC_099_AC1_x", True)]))
    attach(repo, QA, "r/red.xml")
    attach(repo, JAVA, "r/green.xml")
    red_first(repo, QA, red)
    commit_all(repo, "chore: reports")
    r = built(repo)
    warnings = r["warnings"]
    assert any(
        re.fullmatch(
            rf"tddCommits: REQ-ACC-010/AC-1: the red commit {red[:7]} is not an ancestor of the green commit \w{{7}}", w
        )
        for w in warnings
    )
    assert f"tddCommits: REQ-ACC-099 is not a requirement of CHG-0001 (a test in {QA}'s reports names it)" in warnings
    for ac in ("REQ-ACC-010/AC-1", "REQ-ACC-010/AC-2", "REQ-ACC-011/AC-1"):
        assert f"tddCommits: {ac} has no verified red/green entry" in warnings
    assert tdd(repo) is None
    # each report the pairing read is named with its sha256 (the schema has no field for it)
    copy = f"{REPORTS}/{QA}.red.xml"
    sha = hashlib.sha256((repo / copy).read_bytes()).hexdigest()
    assert f"tddCommits: {copy} sha256 {sha}" in r["notes"]


# stacks.test.ts:905 (the size half departs: 16 MiB, the harness's read cap)
def test_no_entry_when_red_and_green_are_one_commit_and_a_report_over_the_read_cap_is_skipped(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    put(repo, "service/NicknameTest.java", "// red\n")
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    both = commit_all(repo, f"feat(api): tests and code at once\n\nHarness-Node: {JAVA}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False)]))
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True)]))
    put(repo, "r/huge.xml", "<testsuite/>\n")
    for node, file in ((QA, "r/red.xml"), (JAVA, "r/green.xml"), (JAVA, "r/huge.xml")):
        attach(repo, node, file)
    # evidence attach refuses a file over the cap, so the stored copy grows after it was attached
    put(repo, f"{REPORTS}/{JAVA}.huge.xml", f"<testsuite>{' ' * (16 * 1024 * 1024)}</testsuite>\n")
    red_first(repo, QA, both)
    commit_all(repo, "chore: reports")
    warnings = built(repo)["warnings"]
    assert f"tddCommits: REQ-ACC-010/AC-1: the red and green results are the same commit ({both[:7]})" in warnings
    assert f"tddCommits: {REPORTS}/{JAVA}.huge.xml is larger than 16 MiB; it is not read" in warnings
    assert tdd(repo) is None


# stacks.test.ts:955 (DEV-266)
def test_a_criterion_two_stacks_each_verify_is_one_entry_and_one_note_and_a_name_with_several_criteria_counts_for_each(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    put(repo, "service/NicknameTest.java", "// red\n")
    put(repo, "web/e2e/nickname.spec.ts", "// red\n")
    red = commit_all(repo, f"test: red\n\nHarness-Node: {QA}\nHarness-Node: {WQA}")
    put(repo, "r/api-red.xml", junit([("REQ-ACC-010 AC-1 AC-2 saves and reads it", False)]))
    put(repo, "r/web-red.xml", junit([("REQ-ACC-010 AC-1 REQ-ACC-011 AC-1 shows it", False)]))
    attach(repo, QA, "r/api-red.xml")
    attach(repo, WQA, "r/web-red.xml")
    red_first(repo, QA, red)
    red_first(repo, WQA, red, "web-qa")
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    put(repo, "web/src/nickname.ts", "export {};\n")
    green = commit_all(repo, f"feat: nickname\n\nHarness-Node: {JAVA}\nHarness-Node: {REACT}")
    put(repo, "r/api-green.xml", junit([("REQ-ACC-010 AC-1 AC-2 saves and reads it", True)]))
    put(repo, "r/web-green.xml", junit([("REQ-ACC-010 AC-1 REQ-ACC-011 AC-1 shows it", True)]))
    attach(repo, JAVA, "r/api-green.xml")
    attach(repo, REACT, "r/web-green.xml")
    commit_all(repo, "chore: reports")
    r = built(repo)
    assert [w for w in r["warnings"] if "more than one" in w] == []
    assert (
        "tddCommits: 1 criterion is verified by more than one red/green pair (each from another build node); "
        "the first pair is kept"
    ) in r["notes"]
    entries = tdd(repo)
    assert [t["ac"] for t in entries] == ["REQ-ACC-010/AC-1", "REQ-ACC-010/AC-2", "REQ-ACC-011/AC-1"]
    assert all([t["red"]["commit"], t["green"]["commit"]] == [red, green] for t in entries)


def twin(repo: Path, of: str, build: str) -> str:
    """A second tests node like `of`, which `build` also depends on (fixture)."""
    p = plan(repo)
    at = next(i for i, n in enumerate(p["nodes"]) if n["id"] == of)
    p["nodes"].insert(at + 1, {**p["nodes"][at], "id": f"{of}-2"})
    next(n for n in p["nodes"] if n["id"] == build)["dependsOn"].append(f"{of}-2")
    put(repo, PLAN, f"{json.dumps(p, indent=2)}\n")
    commit_all(repo, "chore: a second tests node (fixture)")
    return f"{of}-2"


# stacks.test.ts:996 (DEV-266)
def test_two_test_nodes_feeding_one_build_node_both_reporting_a_criterion_still_warn(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    second = twin(repo, QA, JAVA)
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test: red\n\nHarness-Node: {QA}\nHarness-Node: {second}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False)]))
    for node in (QA, second):
        attach(repo, node, "r/red.xml")
        red_first(repo, node, red)
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True)]))
    attach(repo, JAVA, "r/green.xml")
    commit_all(repo, "chore: reports")
    assert (
        f"tddCommits: REQ-ACC-010/AC-1 is reported by more than one of {JAVA}'s test nodes ({QA}, {second}); "
        "the first is kept"
    ) in built(repo)["warnings"]


# stacks.test.ts:1027 (DEV-266)
def test_two_test_nodes_of_one_build_node_warn_even_when_another_build_node_recorded_the_criterion_first(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    second = twin(repo, WQA, REACT)
    put(repo, "service/NicknameTest.java", "// red\n")
    put(repo, "web/e2e/nickname.spec.ts", "// red\n")
    red = commit_all(repo, f"test: red\n\nHarness-Node: {QA}\nHarness-Node: {WQA}\nHarness-Node: {second}")
    put(repo, "r/red.xml", junit([("REQ-ACC-010 AC-1 saves it", False)]))
    for node, agent in ((QA, "backend-qa"), (WQA, "web-qa"), (second, "web-qa")):
        attach(repo, node, "r/red.xml")
        red_first(repo, node, red, agent)
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    put(repo, "web/src/nickname.ts", "export {};\n")
    commit_all(repo, f"feat: nickname\n\nHarness-Node: {JAVA}\nHarness-Node: {REACT}")
    put(repo, "r/green.xml", junit([("REQ-ACC-010 AC-1 saves it", True)]))
    for node in (JAVA, REACT):
        attach(repo, node, "r/green.xml")
    commit_all(repo, "chore: reports")
    assert (
        f"tddCommits: REQ-ACC-010/AC-1 is reported by more than one of {REACT}'s test nodes ({WQA}, {second}); "
        "the first is kept"
    ) in built(repo)["warnings"]


# stacks.test.ts:1065
def test_a_requirement_a_test_only_mentions_is_no_claim_even_for_another_changes(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}")
    cases = [
        ("REQ-ACC-010 AC-1 saves it", False),
        ("REQ-OLD-001 still answers the health check", False),
        ("REQ-ACC-010 smoke", False),
    ]
    put(repo, "r/red.xml", junit(cases))
    attach(repo, QA, "r/red.xml")
    red_first(repo, QA, red)
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    put(repo, "r/green.xml", junit([(name, True) for name, _ in cases]))
    attach(repo, JAVA, "r/green.xml")
    commit_all(repo, "chore: reports")
    warnings = built(repo)["warnings"]
    assert [w for w in warnings if re.search(r"REQ-OLD-001|REQ-ACC-010 (is|has)|not an acceptance", w)] == []
    assert [t["ac"] for t in tdd(repo)] == ["REQ-ACC-010/AC-1"]


# stacks.test.ts:1095 (DEV-267)
def test_the_criteria_the_register_records_as_inspected_are_one_warning_every_other_missing_criterion_its_own(
    extended: Callable[[], Path],
) -> None:
    repo = extended()
    inspection = {"kind": "inspection", "cite": "service/pom.xml:L1-L2", "reviewer": "v1"}
    register = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "generatedAt": "2026-11-11T10:00:00.000Z",
        "upstream": [{"path": f"{SPEC}/requirements.md", "sha256": "0" * 64}],
        "rows": [
            {"requirement": "REQ-ACC-010/AC-2", "status": "inspected", "evidence": inspection},
            {"requirement": "REQ-ACC-010/AC-3", "status": "inspected", "evidence": inspection},
            {
                "requirement": "REQ-ACC-011/AC-1",
                "status": "deferred",
                "evidence": [],
                "divergence": "later",
                "debt": {"type": "feature", "severity": "low", "owner": "@po", "due": "2026-12-01"},
            },
        ],
    }
    put(repo, f"{CHG}/conformance.json", f"{json.dumps(register, indent=2)}\n")
    commit_all(repo, "docs: register (fixture)")
    # an uncommitted edit is not the register reviewers saw: it summarises nothing
    text = read(repo, f"{CHG}/conformance.json")
    put(repo, f"{CHG}/conformance.json", text.replace('"status": "deferred"', '"status": "inspected"'))
    warnings = [w for w in built(repo)["warnings"] if w.startswith("tddCommits:")]
    assert warnings == [
        "tddCommits: REQ-ACC-010/AC-1 has no verified red/green entry",
        "tddCommits: REQ-ACC-011/AC-1 has no verified red/green entry",
        "tddCommits: 2 criteria the register records as inspected (verified by reading code or config) have no "
        "red/green entry, as expected: REQ-ACC-010/AC-2, REQ-ACC-010/AC-3",
    ]
