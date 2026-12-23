"""The conformance register: build, verify and the validator node's register check (REQ-GOV-009, REQ-GOV-010; carried
SDD 02 §13, DEV-211, owner decisions 133, 134, 138).

Ported from sdlc-harness `21adf8c` `packages/cli/test/conformance.test.ts` 260, 284, 323, 334, 569, 691, 708, 731, 980,
1019, 1064, 1098, 1170, 1250, 1268, 1291, 1327, 1410, 1421, 1429, 1485, 1530, 1590, 1672, 1696, 1714, 1804, 1835,
1869 and `conformance-cases.test.ts` 17, 28, at the library level: `conformance_build` has no command here, so a
case's `harness conformance build` is a call, and its hook simulation (`hookSim`) is `call_of`, the hooks' record of
the call.

The fixture stands in for commands not ported yet: the freeze record and the validator's verdict are written as files
(freeze and gate record are M04 PR 4), `traceability.json` is written as `trace build --out --results` leaves it (1410
and 1421 run trace build itself) and a test report is attached by writing its copy and index entry as `evidence
attach` leaves them.
`register_problems` is what plan complete asks; 1170's, 1590's and 1602's `plan complete` halves are here too.
1619 is `test_branches.py`'s extend case (the validator's register outputs and its three-level half).

Not ported, with the reason:
- 383, 392, 417, 517, 535, 557, 633, 646, 659, 744, 770, 1641 and the `conformance-accepted` halves of 323, 569,
  1098, 1804: `test_conformance_accepted.py` (gate verify); 464 is not carried (ADR-0004) and 569's merge half is the
  `sdlc` command's (PR 8).
- 809, 843, 869, 888, 901, 918, 949: the evidence pack's conformance section and acceptance, `test_evidence_build.py`;
  934 (`register_hash`) is `test_conformance_accepted.py`'s.
- 1672's `--help` half: the command's help text (no command here).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_core.load import parse_frontmatter, parse_yaml
from sdlc_core.schemas import validate_schema
from sdlc_state.conformance import (
    Built,
    conformance_build,
    conformance_verify,
    read_rows,
    register_problems,
    render_register,
)
from sdlc_state.conformance import testcases as junit_cases  # imported as `testcases`, pytest would collect it
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.plan_complete import complete
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import active_plan
from sdlc_state.trace_build import trace_build
from test_diagram_export import NOT_REGULAR, promptly
from test_plan_claim import CATALOGUE, plan

pytestmark = pytest.mark.usefixtures("no_actor")

CHANGE = "CHG-0001"
CHG = f".harness/changes/{CHANGE}"
SPEC = f"docs/specs/{CHANGE}"
PLAN = f"{CHG}/plan.json"
FREEZE = f"{CHG}/spec-freeze.json"
VAL = "N10-validate"
REQS = "## REQ-STM-001 List\n- AC-1: lists\n- AC-2: empty\n\n## REQ-STM-002 Export\n- AC-1: csv\n"
T1 = "web/a.test.ts::REQ-STM-001 AC-1 lists"
T2 = "web/a.test.ts::REQ-STM-001 AC-2 empty"
T3 = "web/a.test.ts::REQ-STM-002 AC-1 csv"
E2E = "web/e2e/list.spec.ts::REQ-STM-002 AC-1 exports csv"
SESSION = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
DEBT = {"type": "feature", "severity": "medium", "owner": "@po", "due": "2026-12-01"}
# each criterion's tests, as trace build maps web/a.test.ts
CRITERIA = {"REQ-STM-001/AC-1": [T1], "REQ-STM-001/AC-2": [T2], "REQ-STM-002/AC-1": [T3]}
GREEN = {T1: "pass", T2: "pass", T3: "pass"}


def MET(requirement: str, evidence: list[str]) -> dict[str, Any]:  # noqa: N802 - upstream's name
    return {"requirement": requirement, "status": "met", "evidence": evidence}


def DEFERRED(requirement: str) -> dict[str, Any]:  # noqa: N802 - upstream's name
    return {
        "requirement": requirement,
        "status": "deferred",
        "evidence": [],
        "divergence": "CSV export moves to the next change.",
        "debt": DEBT,
    }


PARTIAL_ROWS = [
    MET("REQ-STM-001", [T1, T2]),
    MET("REQ-STM-001/AC-1", [T1]),
    MET("REQ-STM-001/AC-2", [T2]),
    DEFERRED("REQ-STM-002"),
    DEFERRED("REQ-STM-002/AC-1"),
]
ALL_MET = [*PARTIAL_ROWS[:3], MET("REQ-STM-002", [T3]), MET("REQ-STM-002/AC-1", [T3])]


@pytest.fixture(autouse=True)
def person_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`author` is a person's own (carried DEV-211): these tests may themselves run in CI or a Claude Code shell; the
    squad session is minted afresh."""
    for k in ("HARNESS_RUN_AGENT", "CI", "GITHUB_ACTIONS", "CLAUDECODE", "HARNESS_SQUAD_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    yield


def commit(repo: Path, message: str, *more: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message, *(arg for m in more for arg in ("-m", m)))


def save(repo: Path, p: Any) -> None:
    put(repo, PLAN, json.dumps(p, indent=2))


def trace(
    repo: Path,
    results: dict[str, str] | None = None,
    *,
    tests: dict[str, list[str]] | None = None,
    projects: dict[str, dict[str, dict[str, str]]] | None = None,
    schema_version: int = 2,
    commit_it: bool = True,
) -> dict[str, Any]:
    """`traceability.json` as `trace build --out --results <report>` writes it at HEAD (upstream's `trace build`):
    each criterion's tests, the results the report gave and, for a test run in projects, each project's outcome."""
    results = GREEN if results is None else results
    mapped = {**CRITERIA, **(tests or {})}

    def criterion(c: str) -> dict[str, Any]:
        out: dict[str, Any] = {"id": c, "tests": mapped[c], "code": [], "status": "covered"}
        out["results"] = {t: results[t] for t in mapped[c] if t in results}
        if projects and c in projects:
            out["projects"] = projects[c]
        return out

    t = {
        "schemaVersion": schema_version,
        "changeId": CHANGE,
        "base": git(repo, "rev-parse", "develop"),
        "head": git(repo, "rev-parse", "HEAD"),
        "requirements": [
            {
                "id": "REQ-STM-001",
                "inScope": True,
                "acceptanceCriteria": [criterion("REQ-STM-001/AC-1"), criterion("REQ-STM-001/AC-2")],
            },
            {"id": "REQ-STM-002", "inScope": True, "acceptanceCriteria": [criterion("REQ-STM-002/AC-1")]},
        ],
        "unmappedHunks": [],
    }
    assert validate_schema("traceability", t).issues == []
    put(repo, f"{CHG}/traceability.json", f"{json.dumps(t, indent=2)}\n")
    if commit_it:
        git(repo, "add", CHG)
        git(repo, *IDENTITY, "commit", "-q", "-m", "chore: traceability")
    return t


def validator_node(**extra: Any) -> dict[str, Any]:
    return {
        "id": VAL,
        "kind": "agent",
        "agent": "validator",
        "phase": "6",
        "inputs": [],
        "outputs": [],
        "dependsOn": ["N04-spec-freeze"],
        "gates": ["validator"],
        "status": "pending",
        "executor": "any",
        "attempts": 0,
        "maxAttempts": 3,
        **extra,
    }


@pytest.fixture
def ready(tmp_path: Path) -> Callable[..., Path]:
    """Upstream's `ready`: a frozen change with a validator node, tests that name the requirements and a current
    traceability (every test passing)."""
    return readied(tmp_path)


def readied(tmp_path: Path) -> Callable[..., Path]:
    """`ready`'s builder, for the test modules that share it."""
    n = count()

    def make(*, validator: bool = True, frozen: bool = True, profile: str = "lite", requester: str = "@dev") -> Path:
        repo, _ = onboarded(tmp_path / f"scratch-{next(n)}", remote=False, profile=profile)
        if profile == "regulated":  # the regulated requester is the person running it, GITHUB_ACTOR, never named
            config = repo / ".harness/config.yaml"  # and the base branch records branch protection (D-49)
            config.write_text(f"{config.read_text()}github:\n  owner: o\n  enforcement: github\n")
            commit(repo, "chore: branch protection (fixture)")
            with pytest.MonkeyPatch.context() as env:
                env.setenv("GITHUB_ACTOR", requester.removeprefix("@"))
                plan_create(repo, PlanCreateOptions(title="Statements"), catalogue=CATALOGUE)
        else:
            plan_create(repo, PlanCreateOptions(title="Statements", requested_by=requester), catalogue=CATALOGUE)
        put(repo, ".gitignore", ".harness/tmp/\n")  # as init writes it: the sessions are never committed
        put(repo, f"{SPEC}/requirements.md", REQS)
        put(repo, f"{SPEC}/sdd.md", "# SDD\n")
        p = plan(repo)
        if frozen:
            put(repo, FREEZE, '{"fixture": "a freeze record"}\n')
            p["specFreeze"] = FREEZE
            for node in p["nodes"][:3]:
                node["status"] = "complete"
        if validator:
            p["nodes"].append(validator_node())
        save(repo, p)
        commit(repo, "chore: frozen (fixture)")
        put(
            repo,
            "web/a.test.ts",
            'it("REQ-STM-001 AC-1 lists", () => {});\nit("REQ-STM-001 AC-2 empty", () => {});\n'
            'it("REQ-STM-002 AC-1 csv", () => {});\n',
        )
        commit(repo, "test: statements")
        trace(repo)
        return repo

    return make


def call_of(repo: Path, run: str, agent: str = "validator", at: datetime | None = None) -> Path:
    """The agent-session hook's record of a build call by `run` (upstream's `callOf`)."""
    file = repo / f".harness/tmp/sessions/conformance-build/{CHANGE}/{run}.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    when = (at or datetime.now(UTC)).isoformat().replace("+00:00", "Z")
    file.write_text(json.dumps({"changeId": CHANGE, "agent": agent, "agentRunId": run, "at": when}))
    return file


def build(
    repo: Path,
    rows: Any,
    *,
    agent: str | None = "validator",
    run_id: str | None = "v1",
    author: tuple[str, ...] = (),
    hook: bool = True,
    raw: str | None = None,
) -> Built:
    """`harness conformance build --agent validator --run-id v1` with its rows on stdin: as upstream's `hookSim`, the
    hooks record the call of the run `run_id` names (a record it wrote is removed after the call)."""
    record = call_of(repo, run_id, agent or "validator") if hook and run_id is not None else None
    try:
        return conformance_build(
            repo,
            rows=json.dumps(rows) if raw is None else raw,
            catalogue=CATALOGUE,
            agent=agent,
            run_id=run_id,
            author=author,
        )
    finally:
        if record:
            record.unlink(missing_ok=True)


def refused(repo: Path, rows: Any, **options: Any) -> str:
    with pytest.raises(RefusedError) as e:
        build(repo, rows, **options)
    return str(e.value)


def front_of(repo: Path) -> Any:
    front, _ = parse_frontmatter(read(repo, f"{SPEC}/conformance.md"))
    return front


def register(repo: Path) -> Any:
    return json.loads(read(repo, f"{CHG}/conformance.json"))


def verify(repo: Path) -> list[str]:
    return conformance_verify(repo)


def put_validator_verdict(repo: Path, run: str = "v1") -> None:
    """The validator's verdict on its node, recorded by run `run` as gate record (M04 PR 4) writes it: the validator's
    own gate on its own node is an attestation (`reviewer.kind` tool) naming the run's session, against the freeze."""
    session = {"squadSessionId": SESSION, "changeId": CHANGE, "agent": "validator", "agentRunId": run}
    v = {
        "schemaVersion": 1,
        "changeId": CHANGE,
        "node": VAL,
        "gate": "validator",
        "verdict": "pass",
        "reviewer": {"kind": "tool", "id": "validator", "modelAlias": "harness/validator", "session": session},
        "createdAt": "2026-11-10T12:00:00Z",
        "findings": [],
    }
    if (repo / FREEZE).exists():
        v["specFreezeHash"] = hashlib.sha256((repo / FREEZE).read_bytes()).hexdigest()
    assert validate_schema("gate-verdict", v).issues == []
    put(repo, f"{CHG}/verdicts/{VAL}.validator.json", f"{json.dumps(v)}\n")


def attach_report(repo: Path, name: str, text: str, *, replaces: str | None = None) -> str:
    """A test report as `evidence attach --kind test-report --node N10-validate` leaves it on the change branch: its
    copy in evidence/test-report/ and its entry in the shared index."""
    copy = f"{CHG}/evidence/test-report/{name}"
    put(repo, copy, text)
    index = f"{CHG}/evidence/attachments.json"
    entries = json.loads(read(repo, index)) if (repo / index).exists() else []
    entries = [e for e in entries if e["path"] != copy]
    entries.append({"kind": "test-report", "path": copy, **({"replaces": replaces} if replaces else {})})
    put(repo, index, f"{json.dumps(entries, indent=2)}\n")
    return copy


# --- harness conformance build ----------------------------------------------------------------------------------------


# conformance.test.ts 260
def test_build_writes_a_schema_valid_register_and_its_rendering_with_chain_metadata(ready: Callable[..., Path]) -> None:
    repo = ready()
    r = build(repo, PARTIAL_ROWS)
    assert (r.json, r.md) == (f"{CHG}/conformance.json", f"{SPEC}/conformance.md")
    reg = register(repo)
    assert validate_schema("conformance-register", reg).issues == []
    assert reg["rows"] == PARTIAL_ROWS
    assert [u["path"] for u in reg["upstream"]] == [f"{SPEC}/requirements.md", f"{CHG}/traceability.json"]
    front = front_of(repo)
    assert validate_schema("artifact-frontmatter", front).issues == []
    assert front["stage"] == "conformance"
    assert front["changeId"] == CHANGE
    [author] = front["authors"]
    assert {k: author[k] for k in ("changeId", "agent", "agentRunId")} == {
        "changeId": CHANGE,
        "agent": "validator",
        "agentRunId": "v1",
    }
    assert front["upstream"] == reg["upstream"]
    md = read(repo, f"{SPEC}/conformance.md")
    assert "| REQ-STM-002/AC-1 | deferred |" in md
    assert "CSV export moves to the next change." in md


# conformance.test.ts 284
def test_build_refuses_a_missing_or_unknown_row_an_unproven_met_row_a_row_without_divergence_and_debt(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    for rows, why in [
        (PARTIAL_ROWS[:4], r"missing rows: REQ-STM-002/AC-1"),
        ([*PARTIAL_ROWS, MET("REQ-XYZ-009", [T1])], r"not in requirements.md: REQ-XYZ-009"),
        (
            [*PARTIAL_ROWS[:2], MET("REQ-STM-001/AC-2", [T1]), *PARTIAL_ROWS[3:]],
            r"REQ-STM-001/AC-2 is met but no evidence is a passing test of it",
        ),
        (
            [*PARTIAL_ROWS[:4], {"requirement": "REQ-STM-002/AC-1", "status": "partial", "evidence": []}],
            r"REQ-STM-002/AC-1 is partial: it needs divergence and debt",
        ),
    ]:
        assert re.search(why, refused(repo, rows))
    with pytest.raises(
        UsageError,
        match=r"needs its author: run it in the validator's run with the sdlc-core hooks "
        r".*or as a person with --author @login",
    ):
        build(repo, PARTIAL_ROWS, agent=None, run_id=None)
    trace(repo, {T1: "fail"})
    assert re.search(
        r"REQ-STM-001/AC-1 is met but .*web/a.test.ts::REQ-STM-001 AC-1 lists fails", refused(repo, PARTIAL_ROWS)
    )


# conformance.test.ts 323 (build's half; gate verify's is `test_conformance_accepted.py`'s)
def test_a_plan_without_a_validator_node_has_no_register(ready: Callable[..., Path]) -> None:
    repo = ready(validator=False)
    assert "no conformance register: the plan has no phase 6 validator node" in refused(repo, PARTIAL_ROWS)
    a = active_plan(repo)
    assert register_problems(repo, a, a.plan["nodes"][0]) == []


# conformance.test.ts 569 (the rows and freeze halves; the PR half: `test_conformance_accepted.py`; merge: PR 8)
def test_refuses_rows_that_are_not_json_and_a_spec_that_is_not_frozen(ready: Callable[..., Path]) -> None:
    repo = ready()
    with pytest.raises(UsageError, match=r"the rows are not JSON: "):
        build(repo, None, agent=None, run_id=None, author=("@po",), raw="rows?")
    early = ready(frozen=False)
    assert "the spec is not frozen" in refused(early, PARTIAL_ROWS)


# conformance.test.ts 691
def test_malformed_rows_are_refused_clearly_a_register_needs_a_traceability(ready: Callable[..., Path]) -> None:
    repo = ready()
    for rows in ([{"requirement": "REQ-STM-001/AC-1", "status": "met"}], [None]):
        assert "register refused: rows are not valid: " in refused(repo, rows)
    git(repo, "rm", "-q", f"{CHG}/traceability.json")
    commit(repo, "chore: no traceability")
    assert "traceability.json is missing" in refused(repo, [DEFERRED(r["requirement"]) for r in PARTIAL_ROWS])


# conformance.test.ts 708
def test_agent_alone_needs_the_hooks_record_the_frontmatter_must_be_valid_chain_metadata(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    assert "no record of the calling agent run" in refused(repo, PARTIAL_ROWS, run_id=None, author=("@po",))
    assert "not valid chain metadata" in refused(repo, PARTIAL_ROWS, agent="Validator")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    md = read(repo, f"{SPEC}/conformance.md")
    section = md.split("---\n")[1]
    put(repo, f"{SPEC}/conformance.md", md.replace(section, f"{json.dumps({**parse_yaml(section), 'authors': []})}\n"))
    assert f"{SPEC}/conformance.md is not valid chain metadata" in verify(repo)


# --- harness conformance verify ---------------------------------------------------------------------------------------


# conformance.test.ts 334 (verify's half and gate verify --gate chain's)
def test_verify_passes_on_a_fresh_register_detects_an_edited_rendering_and_a_stale_upstream(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    assert verify(repo) == []
    md = read(repo, f"{SPEC}/conformance.md")
    put(repo, f"{SPEC}/conformance.md", md.replace("deferred", "met", 1))
    assert f"{SPEC}/conformance.md is not the rendering of conformance.json" in verify(repo)
    put(repo, f"{SPEC}/conformance.md", md)
    trace(repo, {}, commit_it=False)  # trace build --out without results
    assert f"upstream {CHG}/traceability.json changed since the register was built" in verify(repo)
    # carried SDD 02 §13: gate verify's chain check reads conformance.md's own frontmatter upstreams too
    chain = gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="chain")
    assert any(
        re.fullmatch(
            rf"chain: {SPEC}/conformance\.md names {CHG}/traceability\.json at [0-9a-f]{{12}}, which has changed.*", f
        )
        for f in chain
    ), chain


# conformance.test.ts 731
def test_verify_the_upstream_list_must_be_what_the_change_has_now(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    put(repo, f"{SPEC}/plan.md", "# Plan\n")
    assert f"upstream list differs: {SPEC}/plan.md is not in the register" in verify(repo)
    (repo / f"{SPEC}/plan.md").unlink()
    (repo / f"{SPEC}/requirements.md").rename(repo / f"{SPEC}/requirements.old")
    failures = verify(repo)
    assert f"upstream list differs: {SPEC}/requirements.md is no longer an upstream" in failures
    assert f"{SPEC}/requirements.md cannot be read" in failures  # coverage top-up: fail closed


# conformance.test.ts 1019
def test_verify_the_register_is_the_runs_that_recorded_the_validator_nodes_latest_verdict(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)  # run v1
    commit(repo, "docs: register")
    put_validator_verdict(repo, "v2")
    commit(repo, "chore(harness): validator verdict")
    assert (
        f"{SPEC}/conformance.md was built by validator run v1, but the latest validator verdict on {VAL} is run v2's: "
        "build it again in that run, or record the verdict from the run that built it"
    ) in verify(repo)
    build(repo, PARTIAL_ROWS, run_id="v2")
    commit(repo, "docs: register (v2)")
    assert verify(repo) == []


# --- who built it, what proves a row, and when the validator node is done -------------------------------------------

REAL = "a0aaf455b2813090e"


# conformance.test.ts 980
def test_run_id_is_the_hooks_record_of_the_calling_run_an_agents_run_cannot_pass_as_a_person(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    assert "no record of the calling agent run" in refused(repo, PARTIAL_ROWS, run_id="probe", hook=False)
    call_of(repo, REAL)
    assert f"--run-id probe is not the run that called conformance build ({REAL})" in refused(
        repo, PARTIAL_ROWS, run_id="probe", hook=False
    )
    person = refused(repo, PARTIAL_ROWS, agent=None, run_id=None, author=("@po",), hook=False)
    assert re.search(r"validator run .* called it: --author is a person's", person)
    critic = call_of(repo, REAL, "critic")
    assert "the validator builds the register, not critic" in refused(repo, PARTIAL_ROWS, agent=None, run_id=None)
    critic.unlink()
    record = call_of(repo, REAL)
    build(repo, PARTIAL_ROWS, agent=None, run_id=None)
    [author] = front_of(repo)["authors"]
    assert (author["agent"], author["agentRunId"]) == ("validator", REAL)
    assert not record.exists()  # the record is used once


# conformance.test.ts 1064
def test_a_met_row_without_a_passing_result_is_refused_row_by_row_with_the_closest_testcase(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    report = "<testsuite>{}</testsuite>\n".format(
        "".join(
            f'<testcase classname="{c}" name="{n}"/>'
            for c, n in [
                ("web/a.test.ts", "REQ-STM-001 AC-1 lists"),
                ("web/a.test.ts", "REQ-STM-002 AC-1 csv"),
                ("web/b.test.ts", "REQ-STM-001 AC-2 empty list shown"),
            ]
        )
    )
    trace(repo, {T1: "pass", T3: "pass"})  # the report has no result for AC-2's test
    attach_report(repo, f"{VAL}.junit.xml", report)
    commit(repo, "chore: the report attached")
    out = refused(repo, ALL_MET)
    for row in ("REQ-STM-001", "REQ-STM-001/AC-2"):
        of = "REQ-STM-001/AC-2" if row == "REQ-STM-001" else "it"
        assert (
            f"{row} is met but no evidence is a passing test of {of}: {T2} has no result; closest testcase in "
            f"{CHG}/evidence/test-report/{VAL}.junit.xml: web/b.test.ts::REQ-STM-001 AC-2 empty list shown"
        ) in out
    assert not re.search(r"\.\.\.$", out, re.MULTILINE)


def INSPECTED(requirement: str, cite: str = "web/a.test.ts:L3-L3", **extra: Any) -> dict[str, Any]:  # noqa: N802
    return {
        "requirement": requirement,
        "status": "inspected",
        "evidence": {"kind": "inspection", "cite": cite, **extra},
    }


# conformance.test.ts 1098 (build and verify; the conformance-accepted half is `test_conformance_accepted.py`'s)
def test_an_inspected_row_cites_code_that_resolves_at_head_and_records_the_validators_run(
    ready: Callable[..., Path],
) -> None:
    repo = ready()

    def with2(a: Any, b: Any) -> list[Any]:
        return [*PARTIAL_ROWS[:3], a, b]

    build(repo, with2(INSPECTED("REQ-STM-002"), INSPECTED("REQ-STM-002/AC-1")))
    reg = register(repo)
    assert validate_schema("conformance-register", reg).issues == []
    assert reg["rows"][-1] == {
        "requirement": "REQ-STM-002/AC-1",
        "status": "inspected",
        "evidence": {"kind": "inspection", "cite": "web/a.test.ts:L3-L3", "reviewer": "v1"},
    }
    md = read(repo, f"{SPEC}/conformance.md")
    assert "| REQ-STM-002/AC-1 | inspected | inspection of `web/a.test.ts:L3-L3` by validator run v1 |" in md
    commit(repo, "docs: register")
    assert verify(repo) == []
    for row, why in [
        (
            INSPECTED("REQ-STM-002/AC-1", "web/missing.ts:L1-L2"),
            r"citation web/missing\.ts:L1-L2 does not resolve at HEAD",
        ),
        (
            INSPECTED("REQ-STM-002/AC-1", "web/a.test.ts:L2-L9"),
            r"citation web/a\.test\.ts:L2-L9 does not resolve at HEAD",
        ),
        (INSPECTED("REQ-STM-002/AC-1", "web/a.test.ts"), r"cite <file>:L<a>-L<b>"),
        (INSPECTED("REQ-STM-002/AC-1", "../x.ts:L1-L1"), r"cite <file>:L<a>-L<b>"),
        (
            INSPECTED("REQ-STM-002/AC-1", reviewer="someone"),
            r"reviewer someone is not the run that built the register \(v1\)",
        ),
        (
            {"requirement": "REQ-STM-002/AC-1", "status": "inspected", "evidence": ["web/a.test.ts:L3-L3"]},
            r"an inspected row's evidence is \{kind: \"inspection\", cite",
        ),
        (
            {**MET("REQ-STM-002/AC-1", []), "evidence": {"kind": "inspection", "cite": "web/a.test.ts:L3-L3"}},
            r"only an inspected row has an inspection",
        ),
    ]:
        assert re.search(why, refused(repo, with2(INSPECTED("REQ-STM-002"), row))), row


# conformance.test.ts 1170 (register_problems: what plan complete asks; its plan complete half follows)
def test_the_validator_nodes_register_check_refuses_without_a_register_and_with_one_not_current(
    ready: Callable[..., Path],
) -> None:
    repo = ready()

    def running(p: Any) -> None:
        next(n for n in p["nodes"] if n["id"] == VAL)["status"] = "running"

    p = plan(repo)
    running(p)
    save(repo, p)
    commit(repo, "chore: the validator node runs (fixture)")
    put_validator_verdict(repo, "v1")

    def problems() -> list[str]:
        a = active_plan(repo)
        return register_problems(repo, a, next(n for n in a.plan["nodes"] if n["id"] == VAL))

    assert problems() == ["no conformance register"]
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    put(repo, "web/late.ts", "export const late = 1;\n")
    commit(repo, "feat: a late change")
    stale = problems()
    assert any(re.search(r"traceability\.json is out of date", x) for x in stale)
    assert len(stale) == len(set(stale))  # verify's own copy of it is not repeated
    trace(repo)
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register again")
    assert problems() == []
    # coverage top-up: without its traceability the register's check says so once
    (repo / f"{CHG}/traceability.json").unlink()
    assert [x for x in problems() if x.endswith("is missing")] == [f"{CHG}/traceability.json is missing"]
    # another node has no register to check
    a = active_plan(repo)
    assert register_problems(repo, a, a.plan["nodes"][0]) == []


# conformance.test.ts 1170 (the plan complete half): refused without spending an attempt, as no review failed
def test_plan_complete_of_the_validator_node_refuses_without_a_register_and_with_one_not_current(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == VAL)["status"] = "running"
    save(repo, p)
    commit(repo, "chore: the validator node runs (fixture)")
    put_validator_verdict(repo, "v1")

    def refused_complete(pattern: str) -> None:
        head = git(repo, "rev-parse", "HEAD")
        with pytest.raises(RefusedError, match=pattern):
            complete(repo, VAL, catalogue=CATALOGUE)
        assert git(repo, "rev-parse", "HEAD") == head
        node = next(n for n in plan(repo)["nodes"] if n["id"] == VAL)
        assert (node["status"], node["attempts"]) == ("running", 0)

    refused_complete(f"^{VAL} cannot complete: no conformance register$")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    put(repo, "web/late.ts", "export const late = 1;\n")
    commit(repo, "feat: a late change")
    refused_complete(rf"^{VAL} cannot complete: .*traceability\.json is out of date")
    trace(repo)
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register again")
    assert complete(repo, VAL, catalogue=CATALOGUE)["status"] == "complete"


# conformance.test.ts 1590 (the register half: plan complete takes the register committed with the node's line)
def test_the_register_built_in_the_validator_nodes_run_and_committed_with_its_line_passes(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    p = plan(repo)
    n = next(x for x in p["nodes"] if x["id"] == VAL)
    n["status"] = "running"
    n["outputs"] = [f"{CHG}/traceability.json"]
    save(repo, p)
    commit(repo, "chore: the validator node runs (fixture)")
    put_validator_verdict(repo)
    build(repo, PARTIAL_ROWS)
    commit(repo, "chore(trace): traceability, conformance register and validator verdict", f"Harness-Node: {VAL}")
    a = active_plan(repo)
    assert register_problems(repo, a, n) == []


# conformance.test.ts 1590 and 1602 (plan complete's halves): the register committed with the node's Harness-Node line
# is the node's work; a stray path in that commit is refused with the outputs as declared, and no attempt is spent
def test_plan_complete_takes_the_register_committed_with_the_nodes_line_and_refuses_a_stray_path(
    ready: Callable[..., Path],
) -> None:
    def running(repo: Path) -> None:
        p = plan(repo)
        n = next(x for x in p["nodes"] if x["id"] == VAL)
        n["status"] = "running"
        n["outputs"] = [f"{CHG}/traceability.json"]
        save(repo, p)
        commit(repo, "chore: the validator node runs (fixture)")
        put_validator_verdict(repo)
        build(repo, PARTIAL_ROWS)

    stray = ready()
    running(stray)
    put(stray, "docs/stray.md", "# stray\n")
    commit(stray, "chore(trace): register and a stray file", f"Harness-Node: {VAL}")
    short = git(stray, "rev-parse", "--short=7", "HEAD")
    with pytest.raises(RefusedError) as err:
        complete(stray, VAL, catalogue=CATALOGUE)
    assert str(err.value).startswith(f"{VAL}: ")
    assert (
        f"commit {short} (Harness-Node: {VAL}) changes docs/stray.md, outside the node's outputs "
        f"({CHG}/traceability.json, {CHG}/conformance.json, {SPEC}/conformance.md)"
    ) in str(err.value)
    assert "outputs (none)" not in str(err.value)
    assert not re.search(r"changes [^,]*conformance\.md", str(err.value))
    node = next(n for n in plan(stray)["nodes"] if n["id"] == VAL)
    assert (node["status"], node["attempts"]) == ("running", 0)

    clean = ready()
    running(clean)
    commit(clean, "chore(trace): traceability, conformance register and validator verdict", f"Harness-Node: {VAL}")
    assert complete(clean, VAL, catalogue=CATALOGUE)["status"] == "complete"


# conformance.test.ts 1250 (GITHUB_ACTIONS set and empty is a coverage top-up: set at all is CI)
def test_author_is_a_persons_own_refused_in_an_agents_run_a_claude_code_session_or_ci(
    ready: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = ready()
    for k, v in (("HARNESS_RUN_AGENT", "validator"), ("CLAUDECODE", "1"), ("CI", "true"), ("GITHUB_ACTIONS", "")):
        with monkeypatch.context() as m:
            m.setenv(k, v)
            out = refused(repo, PARTIAL_ROWS, agent=None, run_id=None, author=("@po",))
        assert "building the register as a person is a person's, in their own terminal" in out, k
    build(repo, PARTIAL_ROWS, agent=None, run_id=None, author=("po",))
    assert front_of(repo)["authors"] == [{"login": "@po"}]


# conformance.test.ts 1268
def test_two_runs_at_once_refuse_an_old_record_is_not_the_callers(ready: Callable[..., Path]) -> None:
    repo = ready()
    call_of(repo, "r1")
    call_of(repo, "r2")
    assert "two runs (validator r1, validator r2) called conformance build at once" in refused(
        repo, PARTIAL_ROWS, agent=None, run_id=None
    )
    folder = repo / ".harness/tmp/sessions/conformance-build"
    for f in (folder / CHANGE).iterdir():
        f.unlink()
    call_of(repo, "old", at=datetime.now(UTC) - timedelta(minutes=3))
    # coverage top-up: a record that cannot be read, one from the future and one that names no run name no caller
    (folder / CHANGE / "broken.json").write_text("{ not json")
    call_of(repo, "soon", at=datetime.now(UTC) + timedelta(minutes=1))
    (folder / CHANGE / "nameless.json").write_text(json.dumps({"at": datetime.now(UTC).isoformat()}))
    (folder / CHANGE / "notes.txt").write_text("not a record")
    with pytest.raises(UsageError, match=r"run it in the validator's run with the sdlc-core hooks .*or as a person"):
        build(repo, PARTIAL_ROWS, agent=None, run_id=None)


# conformance.test.ts 1291
def test_an_inspected_only_register_is_current_only_while_its_traceability_is(ready: Callable[..., Path]) -> None:
    repo = ready()
    every = ["REQ-STM-001", "REQ-STM-001/AC-1", "REQ-STM-001/AC-2", "REQ-STM-002", "REQ-STM-002/AC-1"]
    build(repo, [INSPECTED(r, "web/a.test.ts:L1-L1") for r in every])
    commit(repo, "docs: register")
    assert verify(repo) == []
    put(repo, "web/a.ts", "export const a = 2;\n")
    commit(repo, "feat: a later change")
    assert any(re.search(r"traceability\.json is out of date", f) for f in verify(repo))
    # a backwards range is refused with its reason
    back = refused(
        repo, [*(INSPECTED(r, "web/a.test.ts:L1-L1") for r in every[:4]), INSPECTED(every[4], "web/a.test.ts:L3-L1")]
    )
    assert "the range is backwards" in back


# conformance.test.ts 1327 (the reports written as evidence attach --replaces leaves them; DEV-207 moves the replaced
# copy to the history, and an index of DEV-195's layout keeps it in place: neither is read)
def test_the_closest_testcase_comes_from_the_newest_report_a_replaced_one_is_never_read(
    ready: Callable[..., Path],
) -> None:
    repo = ready()

    def report(name: str) -> str:
        return (
            '<testsuite><testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"/>'
            f'<testcase classname="web/b.test.ts" name="{name}"/></testsuite>\n'
        )

    trace(repo, {T1: "pass", T3: "pass"})
    history = f"{CHG}/evidence/history/test-report/{VAL}.r3.replaced-1.xml"
    put(repo, history, report("REQ-STM-001 AC-2 empty list shown in r3"))
    index = [{"kind": "test-report", "path": history}]
    put(repo, f"{CHG}/evidence/attachments.json", json.dumps(index))
    attach_report(repo, f"{VAL}.r4.xml", report("REQ-STM-001 AC-2 empty list shown in r4"), replaces=history)
    commit(repo, "chore: the reports attached")
    out = refused(repo, ALL_MET)
    assert (
        f"closest testcase in {CHG}/evidence/test-report/{VAL}.r4.xml: web/b.test.ts::REQ-STM-001 AC-2 empty list "
        "shown in r4"
    ) in out
    assert "in r3" not in out
    # DEV-195's layout: the replaced copy stays in evidence/test-report/ and is skipped there
    (repo / history).unlink()
    r3 = f"{CHG}/evidence/test-report/{VAL}.r3.xml"
    put(repo, r3, report("REQ-STM-001 AC-2 empty list shown in r3 exactly"))
    put(repo, f"{CHG}/evidence/attachments.json", json.dumps([{"kind": "test-report", "path": r3}]))
    attach_report(repo, f"{VAL}.r4.xml", report("REQ-STM-001 AC-2 empty list shown in r4"), replaces=r3)
    out = refused(repo, ALL_MET)
    assert f"closest testcase in {CHG}/evidence/test-report/{VAL}.r4.xml" in out
    assert "in r3" not in out


# coverage top-up (conformance.ts `closest`, `reportCases`): no report, an index that cannot be read, a report past the
# budget, no shared word, a test listed but not cited, and a nested folder of reports
def test_the_closest_testcase_hint_names_what_it_could_not_read(
    ready: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = ready()
    trace(repo, {T1: "pass", T3: "pass"})
    out = refused(repo, ALL_MET)
    assert "closest testcase" not in out
    assert (
        f"REQ-STM-001/AC-2 is met but no evidence is a passing test of it: {T2} has no result; no test report is "
        "attached"
    ) in out
    put(repo, f"{CHG}/evidence/attachments.json", "{ broken")
    assert "the attached test reports cannot be read: " in refused(repo, ALL_MET)
    (repo / f"{CHG}/evidence/attachments.json").unlink()
    put(repo, f"{CHG}/evidence/test-report/nested/{VAL}.a.xml", '<testcase name="zzz"/>')
    out = refused(repo, ALL_MET)
    assert "no testcase in the attached reports shares a word with it" in out
    for i in range(4):
        put(repo, f"{CHG}/evidence/test-report/{VAL}.big{i}.xml", '<testcase name="REQ-STM-001 AC-2 empty"/>')
    monkeypatch.setattr("sdlc_state.conformance.REPORTS_MAX", 30)
    out = refused(repo, ALL_MET)
    assert re.search(r"\(4 reports past 0 MiB not read: .*big0\.xml, .*big1\.xml, .*big2\.xml …\)", out)
    monkeypatch.setattr("sdlc_state.conformance.REPORTS_MAX", 64 * 1024 * 1024)
    many = [f"web/z{i}.test.ts::x" for i in range(5)]
    trace(repo, {T1: "pass", T3: "pass"}, tests={"REQ-STM-001/AC-2": many})
    out = refused(repo, ALL_MET)
    assert (
        "REQ-STM-001/AC-2 is met but no evidence is a passing test of it: no test of it is cited (traceability.json "
        f"lists {', '.join(many[:3])} and 2 more); closest testcase in "
    ) in out
    trace(repo, {T1: "pass", T3: "pass"}, tests={"REQ-STM-001/AC-2": []})
    assert "no test of it is cited (traceability.json lists none)" in refused(repo, ALL_MET)


# --- per-project results (carried owner decision 133) ----------------------------------------------------------------

E2E_PROJECTS = {E2E: {"chromium": "pass", "webkit": "pass", "firefox": "fail"}}
FIREFOX = {
    "requirement": "CHANGE/firefox-not-run",
    "status": "diverged",
    "evidence": [],
    "divergence": "Firefox cannot launch on this macOS host; the e2e runs on chromium and webkit.",
    "debt": {"type": "test", "severity": "low", "owner": "@po", "due": "2026-12-01"},
    "projects": ["firefox"],
}


def with_e2e(repo: Path, *, results: dict[str, str] | None = None) -> None:
    """The Playwright e2e test of REQ-STM-002 AC-1 traced, with each project's outcome (firefox fails), as trace build
    writes it with no requiredProjects."""
    put(repo, "web/playwright.config.ts", "export default { testDir: './e2e' };\n")
    put(
        repo,
        "web/e2e/list.spec.ts",
        "test.describe('export', () => {\n  test('REQ-STM-002 AC-1 exports csv', async () => {});\n});\n",
    )
    commit(repo, "test: e2e")
    trace(
        repo,
        {**GREEN, E2E: "fail"} if results is None else results,
        tests={"REQ-STM-002/AC-1": [T3, E2E]},
        projects={"REQ-STM-002/AC-1": E2E_PROJECTS},
    )


def built_with_e2e(repo: Path, tmp_path: Path, required: list[str] | None = None) -> dict[str, Any]:
    """Upstream's `withE2e`: trace build run on the e2e test with the unit report and a Playwright report (chromium and
    webkit pass, firefox fails), `tests.requiredProjects` set when given."""
    if required:
        config = repo / ".harness/config.yaml"
        config.write_text(f"{config.read_text()}tests:\n  requiredProjects: [{', '.join(required)}]\n")
    put(repo, "web/playwright.config.ts", "export default { testDir: './e2e' };\n")
    put(
        repo,
        "web/e2e/list.spec.ts",
        "test.describe('export', () => {\n  test('REQ-STM-002 AC-1 exports csv', async () => {});\n});\n",
    )
    commit(repo, "test: e2e")
    unit = tmp_path / f"junit-{repo.name}.xml"
    unit.write_text(
        "<testsuites>"
        + "".join(f'<testcase classname="web/a.test.ts" name="{t.split("::")[1]}"/>' for t in (T1, T2, T3))
        + "</testsuites>\n"
    )

    def one(project: str, failed: bool) -> str:
        error = '<error message="browserType.launch: Failed to launch the browser process."/>' if failed else ""
        return (
            f'<testsuite name="list.spec.ts" hostname="{project}"><testcase classname="list.spec.ts" '
            f'name="export \u203a REQ-STM-002 AC-1 exports csv">{error}</testcase></testsuite>'
        )

    e2e = tmp_path / f"e2e-{repo.name}.xml"
    runs = one("chromium", False) + one("webkit", False) + one("firefox", True)
    e2e.write_text(f'<testsuites id="" name="" tests="3">{runs}</testsuites>\n')
    trace_build(repo, None, out=True, results=[str(unit), str(e2e)])
    commit(repo, "chore: traceability")
    built: dict[str, Any] = json.loads(read(repo, f"{CHG}/traceability.json"))
    return built


def criterion_of(t: dict[str, Any], req: str, c: str) -> dict[str, Any]:
    r = next(r for r in t["requirements"] if r["id"] == req)
    return next(a for a in r["acceptanceCriteria"] if a["id"] == c)


# conformance.test.ts 1410
def test_keeps_each_projects_outcome_with_no_required_projects_every_project_counts(
    ready: Callable[..., Path], tmp_path: Path
) -> None:
    t = built_with_e2e(ready(), tmp_path)
    assert t["schemaVersion"] == 2
    assert validate_schema("traceability", t).issues == []
    c = criterion_of(t, "REQ-STM-002", "REQ-STM-002/AC-1")
    assert c["projects"] == {E2E: {"chromium": "pass", "webkit": "pass", "firefox": "fail"}}
    assert c["results"][E2E] == "fail"
    assert c["results"][T3] == "pass"  # a runner without projects keeps a plain outcome


# conformance.test.ts 1421
def test_required_projects_chromium_webkit_pass_with_firefox_fail(ready: Callable[..., Path], tmp_path: Path) -> None:
    two = built_with_e2e(ready(), tmp_path, ["chromium", "webkit"])
    assert criterion_of(two, "REQ-STM-002", "REQ-STM-002/AC-1")["results"][E2E] == "pass"
    three = built_with_e2e(ready(), tmp_path, ["chromium", "webkit", "firefox"])
    assert criterion_of(three, "REQ-STM-002", "REQ-STM-002/AC-1")["results"][E2E] == "fail"


# conformance.test.ts 1429
def test_a_project_a_diverged_change_level_row_names_never_fails_a_met_row_projects_go_only_on_that_row(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    with_e2e(repo)
    rows = [*PARTIAL_ROWS[:3], MET("REQ-STM-002", [E2E]), MET("REQ-STM-002/AC-1", [E2E]), FIREFOX]
    # without the waiver the e2e evidence fails
    unwaived = {k: v for k, v in FIREFOX.items() if k != "projects"}
    assert re.search(
        r"REQ-STM-002/AC-1 is met but its evidence .*list\.spec\.ts.* fails", refused(repo, [*rows[:5], unwaived])
    )
    build(repo, rows)
    reg = register(repo)
    assert reg["schemaVersion"] == 3
    assert validate_schema("conformance-register", reg).issues == []
    assert reg["rows"][5]["projects"] == ["firefox"]
    assert "projects not counted: firefox" in read(repo, f"{SPEC}/conformance.md")
    # a register of decision 133's form (projects on a diverged requirement row) still verifies once built
    old = {
        **reg,
        "schemaVersion": 2,
        "rows": [*reg["rows"][:3], {**FIREFOX, "requirement": "REQ-STM-002"}, reg["rows"][4]],
    }
    assert validate_schema("conformance-register", old).issues == []
    authors = front_of(repo)["authors"]
    put(repo, f"{CHG}/conformance.json", f"{json.dumps(old, indent=2)}\n")
    put(repo, f"{SPEC}/conformance.md", render_register(old, authors))
    commit(repo, "docs: a register of decision 133's form (fixture)")
    assert verify(repo) == []
    misplaced = refused(
        repo, [*PARTIAL_ROWS[:3], DEFERRED("REQ-STM-002"), {**MET("REQ-STM-002/AC-1", [T3]), "projects": ["firefox"]}]
    )
    assert re.search(
        r"REQ-STM-002/AC-1 names projects: a project the change does not count goes on a change-level row", misplaced
    )


# conformance.test.ts 1485
def test_a_failing_run_that_names_no_project_still_fails_the_test(ready: Callable[..., Path]) -> None:
    repo = ready()
    put(
        repo,
        ".harness/config.yaml",
        f"{read(repo, '.harness/config.yaml')}tests:\n  requiredProjects:\n    - chromium\n",
    )
    commit(repo, "chore: chromium is required")
    # trace build counted the plain report's failure, which no project explains
    with_e2e(repo, results={**GREEN, E2E: "fail"})
    out = refused(repo, [*PARTIAL_ROWS[:3], DEFERRED("REQ-STM-002"), MET("REQ-STM-002/AC-1", [E2E])])
    assert re.search(r"REQ-STM-002/AC-1 is met but its evidence .*list\.spec\.ts.* fails", out)
    # coverage top-up: with the required project passing and no unexplained failure it passes
    trace(
        repo,
        {**GREEN, E2E: "pass"},
        tests={"REQ-STM-002/AC-1": [T3, E2E]},
        projects={"REQ-STM-002/AC-1": E2E_PROJECTS},
    )
    build(repo, [*PARTIAL_ROWS[:3], DEFERRED("REQ-STM-002"), MET("REQ-STM-002/AC-1", [E2E])])


# conformance.test.ts 1530
def test_a_traceability_of_schema_version_1_still_reads(ready: Callable[..., Path]) -> None:
    repo = ready()
    trace(repo, schema_version=1)
    build(repo, PARTIAL_ROWS)


# --- flags and rows (P3-8) --------------------------------------------------------------------------------------------


# conformance.test.ts 1672 (its --help half is the command's)
def test_agent_alone_or_run_id_alone_is_checked_against_the_hooks_record(ready: Callable[..., Path]) -> None:
    repo = ready()
    assert "no record of the calling agent run" in refused(repo, PARTIAL_ROWS, run_id=None)
    call_of(repo, "r1")
    build(repo, PARTIAL_ROWS, run_id=None)
    call_of(repo, "r2")
    build(repo, PARTIAL_ROWS, agent=None, run_id="r2", hook=False)
    call_of(repo, "r3")
    assert "--agent critic is not the agent that called" in refused(repo, PARTIAL_ROWS, agent="critic", run_id=None)


# conformance.test.ts 1696
def test_rows_that_are_not_json_the_parse_error_with_its_position(ready: Callable[..., Path]) -> None:
    repo = ready()
    with pytest.raises(UsageError, match=r"the rows are not JSON: .*position 1"):
        build(repo, None, raw="[")
    with pytest.raises(UsageError, match=r"the rows are not JSON: .*position 2"):
        build(repo, None, raw="[{'requirement': 'REQ-STM-001'}]")
    # departure (stricter): a duplicate key is refused, as every JSON file the harness reads
    with pytest.raises(UsageError, match=r"the rows are not JSON: duplicate key"):
        build(repo, None, raw='[{"requirement": "a", "requirement": "b"}]')


# conformance.test.ts 1714
def test_rows_file_reads_the_rows_from_a_file_in_the_checkout_a_file_outside_it_is_refused(
    ready: Callable[..., Path], tmp_path: Path
) -> None:
    repo = ready()
    put(repo, ".harness/tmp/rows.json", json.dumps(PARTIAL_ROWS))
    build(repo, None, raw=read_rows(repo, repo, ".harness/tmp/rows.json"))
    assert register(repo)["rows"] == PARTIAL_ROWS
    put(repo, ".harness/tmp/short.json", json.dumps(PARTIAL_ROWS[:4]))
    assert "missing rows: REQ-STM-002/AC-1" in refused(repo, None, raw=read_rows(repo, repo, ".harness/tmp/short.json"))
    outside = tmp_path / "rows-outside" / "rows.json"
    outside.parent.mkdir()
    outside.write_text(json.dumps(PARTIAL_ROWS))
    (repo / "linked-rows.json").symlink_to(outside)
    with pytest.raises(UsageError, match=r"--rows no-such\.json not found"):
        read_rows(repo, repo, "no-such.json")
    put(repo, ".harness/tmp/huge.json", "[]")
    os.truncate(repo / ".harness/tmp/huge.json", 9 * 1024 * 1024)
    with pytest.raises(UsageError, match=r"is \d+ bytes; a rows file is at most"):
        read_rows(repo, repo, ".harness/tmp/huge.json")
    for f in (str(outside), "../rows.json", "linked-rows.json"):
        with pytest.raises(UsageError, match=r"--rows .* a file in the checkout"):
            read_rows(repo, repo, f)
    # coverage top-up: a folder is no rows file, and a file that is not UTF-8 is refused (departure: stricter)
    with pytest.raises(UsageError, match=r"--rows \.harness is not a regular file"):
        read_rows(repo, repo, ".harness")
    (repo / ".harness/tmp/latin1.json").write_bytes(b'["\xe9"]')
    with pytest.raises(UsageError, match=r"is not UTF-8 text"):
        read_rows(repo, repo / "web", "../.harness/tmp/latin1.json")


# --- change-level divergence rows (P3-10, carried owner decision 138) -------------------------------------------------


def CHANGE_ROW(slug: str, **extra: Any) -> dict[str, Any]:  # noqa: N802 - upstream's CHANGE
    return {
        "requirement": f"CHANGE/{slug}",
        "status": "diverged",
        "evidence": [],
        "divergence": f"{slug} differs from the plan for the whole change.",
        "debt": DEBT,
        **extra,
    }


# conformance.test.ts 1804 (build, rendering and verify; the acceptance half is `test_conformance_accepted.py`'s)
def test_several_change_rows_schema_version_3_their_own_section_in_conformance_md(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, [*ALL_MET, CHANGE_ROW("jdk-23-release-21"), CHANGE_ROW("firefox-macos-27", projects=["firefox"])])
    reg = register(repo)
    assert reg["schemaVersion"] == 3
    assert validate_schema("conformance-register", reg).issues == []
    md = read(repo, f"{SPEC}/conformance.md")
    before, section = md.split("## Change-level divergences")
    assert "| CHANGE/jdk-23-release-21 | diverged |" in section
    assert "(projects not counted: firefox)" in section
    assert "CHANGE/" not in before
    commit(repo, "docs: register")
    assert verify(repo) == []


# conformance.test.ts 1835
def test_refuses_a_duplicate_or_malformed_slug_a_change_row_not_diverged_or_without_debt_and_projects_on_a_requirement(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    bare = {k: v for k, v in CHANGE_ROW("x").items() if k not in ("divergence", "debt")}
    nodebt = {k: v for k, v in CHANGE_ROW("x").items() if k != "debt"}
    for extra, why in [
        ([CHANGE_ROW("a"), CHANGE_ROW("a")], r"duplicate row CHANGE/a"),
        ([CHANGE_ROW("Bad Slug")], r"CHANGE/Bad Slug: a change-level row's id is CHANGE/<slug>"),
        ([CHANGE_ROW("")], r"a change-level row's id is CHANGE/<slug>"),
        ([{**CHANGE_ROW("x"), "status": "deferred"}], r"CHANGE/x is deferred: a change-level row is diverged"),
        ([{**bare, "status": "met"}], r"CHANGE/x is met: a change-level row is diverged"),
        ([nodebt], r"CHANGE/x is diverged: it needs divergence and debt"),
    ]:
        out = refused(repo, [*ALL_MET, *extra])
        assert re.search(why, out), extra
        assert "not in requirements.md: CHANGE" not in out
    on_req = refused(
        repo, [*PARTIAL_ROWS[:4], {**DEFERRED("REQ-STM-002/AC-1"), "status": "diverged", "projects": ["firefox"]}]
    )
    assert re.search(
        r"REQ-STM-002/AC-1 names projects: a project the change does not count goes on a change-level row "
        r"\(CHANGE/<slug>, diverged, with projects\)",
        on_req,
    )


# conformance.test.ts 1869
def test_a_change_rows_projects_are_waived_for_every_met_row(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, [*ALL_MET, CHANGE_ROW("firefox", projects=["firefox"])])
    assert register(repo)["rows"][-1]["projects"] == ["firefox"]


# --- verify's edges (coverage top-up) ---------------------------------------------------------------------------------


# coverage top-up (conformance.ts `conformanceVerify`, `readRegister`): no register, one that is not valid, a
# conformance.md that is missing or whose authors are not a list, and a validator verdict that names no run
def test_verify_refuses_a_missing_or_invalid_register_and_a_rendering_it_cannot_read(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    missing = [f"{CHG}/conformance.json is missing or not a valid register"]
    assert verify(repo) == missing
    put(repo, f"{CHG}/conformance.json", '{"rows": []}\n')
    assert verify(repo) == missing
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    md = read(repo, f"{SPEC}/conformance.md")
    (repo / f"{SPEC}/conformance.md").unlink()
    failures = verify(repo)
    assert f"{SPEC}/conformance.md is not valid chain metadata" in failures
    assert f"{SPEC}/conformance.md is not the rendering of conformance.json" in failures
    section = md.split("---\n")[1]
    put(repo, f"{SPEC}/conformance.md", md.replace(section, f"{json.dumps({**parse_yaml(section), 'authors': 'x'})}\n"))
    assert f"{SPEC}/conformance.md is not valid chain metadata" in verify(repo)
    put(repo, f"{SPEC}/conformance.md", md)
    v_session = {"squadSessionId": SESSION, "changeId": CHANGE, "agent": "validator", "agentRunId": "v9"}
    v = {
        "schemaVersion": 1,
        "changeId": CHANGE,
        "node": VAL,
        "gate": "validator",
        "verdict": "pass",
        "reviewer": {"kind": "tool", "id": "validator"},
        "authors": [v_session],
        "createdAt": "2026-11-10T12:00:00Z",
        "findings": [],
    }
    put(repo, f"{CHG}/verdicts/{VAL}.validator.json", json.dumps(v))
    assert (
        f"{SPEC}/conformance.md was built by validator run v1, but the latest validator verdict on {VAL} is run "
        "(none named)'s"
    ) in "\n".join(verify(repo))


# coverage top-up (conformance.ts `conformanceVerify` under a release, carried DEV-114): the head the traceability was
# built for has gone, and an inspected row's citation is not read again
def test_verify_under_a_release_checks_the_traceability_only_for_validity(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, [*PARTIAL_ROWS[:3], INSPECTED("REQ-STM-002"), INSPECTED("REQ-STM-002/AC-1")])
    commit(repo, "docs: register")
    put(repo, "web/a.test.ts", "// one line now\n")
    commit(repo, "feat: a later change")
    assert verify(repo) != []
    assert conformance_verify(repo, under_release=True) == []


# coverage top-up (conformance.ts `conformanceBuild`): rows under a `rows` key, an object that is no row list, and a
# schema refusal no content check makes (a debt of a type the schema does not know)
def test_build_reads_rows_under_a_rows_key_and_refuses_what_the_schema_refuses(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, {"rows": PARTIAL_ROWS})
    assert register(repo)["rows"] == PARTIAL_ROWS
    assert "row 1 needs requirement" in refused(repo, {"rows": 5})
    assert "row 1 needs requirement" in refused(repo, 5)
    bad = [*PARTIAL_ROWS[:4], {**DEFERRED("REQ-STM-002/AC-1"), "debt": {**DEBT, "type": "other"}}]
    assert re.search(r"register refused \(1 problem\):\n  - /rows/4/debt/type ", refused(repo, bad))


# --- the attached reports' testcases (conformance-cases.test.ts) ------------------------------------------------------


# conformance-cases.test.ts 17
def test_testcases_reads_classname_and_name_entities_decoded_and_a_self_closed_or_opened_case_alike() -> None:
    assert junit_cases(
        '<testsuite><testcase classname="web/a.test.ts" name="A &gt; REQ-X-001 AC-1 &amp; more"/>'
        '<testcase name="bare"></testcase></testsuite>'
    ) == [
        {"key": "web/a.test.ts::A > REQ-X-001 AC-1 & more", "name": "A > REQ-X-001 AC-1 & more"},
        {"key": "bare", "name": "bare"},
    ]
    # coverage top-up: numeric entities, one past Unicode kept as written, and a case with no name skipped
    assert junit_cases('<testcase name="&#65;&#x42;&#9999999;"/><testcase classname="x"/>') == [
        {"key": "AB&#9999999;", "name": "AB&#9999999;"}
    ]


def _fastest(f: Callable[[], object], n: int = 3) -> float:
    best = float("inf")
    for _ in range(n):
        t = time.perf_counter()
        f()
        best = min(best, time.perf_counter() - t)
    return best


# conformance-cases.test.ts 28
def test_testcases_grows_linearly_on_unterminated_testcase_tags() -> None:
    small = "<testcase " * 20_000
    large = "<testcase " * 160_000
    a = _fastest(lambda: junit_cases(small))
    b = _fastest(lambda: junit_cases(large))
    assert b < max(a, 0.001) * 32


# coverage top-up (conformance.ts `rowProblems`): a requirement without criteria is its own single row, and a register
# with no met or inspected row rests on no traceability
def test_a_requirement_without_criteria_is_its_own_row_and_a_register_without_met_rows_reads_no_traceability(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    put(repo, f"{SPEC}/requirements.md", f"{REQS}\n## REQ-STM-003 Audit\nEvery read is audited.\n")
    commit(repo, "docs(spec): audit")
    rows = [DEFERRED(r) for r in ("REQ-STM-001", "REQ-STM-001/AC-1", "REQ-STM-001/AC-2", "REQ-STM-002")]
    rows += [DEFERRED("REQ-STM-002/AC-1")]
    assert "missing rows: REQ-STM-003" in refused(repo, rows)
    build(repo, [*rows, DEFERRED("REQ-STM-003")])
    (repo / f"{CHG}/traceability.json").unlink()
    # the rows need no traceability; the register's upstream still names it
    assert verify(repo) == [
        f"upstream {CHG}/traceability.json changed since the register was built",
        f"upstream list differs: {CHG}/traceability.json is no longer an upstream",
    ]


# security review (CLAUDE.md 19, repository content is data): a symbolic link committed at conformance.json,
# conformance.md or the change's folder never sends the build's writes outside the repository; every check comes
# before the first write, so a refused build writes nothing
@pytest.mark.parametrize("linked", [f"{CHG}/conformance.json", f"{SPEC}/conformance.md", CHG])
def test_build_never_writes_through_a_symbolic_link(ready: Callable[..., Path], tmp_path: Path, linked: str) -> None:
    repo = ready()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "target"
    if linked == CHG:
        (repo / CHG).rename(target)  # the change's own files, now behind a link
    (repo / linked).symlink_to(target)
    commit(repo, "chore: a link (fixture)")
    before = sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*"))
    out = refused(repo, PARTIAL_ROWS)
    assert out == f"{linked} is a symbolic link; conformance build writes only regular files in the repository"
    assert sorted(p.relative_to(outside).as_posix() for p in outside.rglob("*")) == before  # nothing outside
    for written in (f"{CHG}/conformance.json", f"{SPEC}/conformance.md"):
        assert not (repo / written).exists(), written  # nothing inside (a dangling link reads as absent)


# security review (CLAUDE.md 19 and 21, repository content is data): a symbolic link committed at a file the register
# reads, or at a folder above it, is never read through, and a device is never read (a read of /dev/zero never ends)
def test_verify_never_reads_a_register_that_is_a_link_to_a_device(ready: Callable[..., Path]) -> None:
    repo = ready()
    (repo / f"{CHG}/conformance.json").symlink_to("/dev/zero")
    commit(repo, "chore: a link (fixture)")
    with promptly():
        assert verify(repo) == [f"{CHG}/conformance.json is missing or not a valid register"]


def test_build_never_hashes_an_upstream_through_a_link(ready: Callable[..., Path], tmp_path: Path) -> None:
    repo = ready()
    outside = tmp_path / "outside.md"
    (repo / f"{SPEC}/requirements.md").rename(outside)
    (repo / f"{SPEC}/requirements.md").symlink_to(outside)
    commit(repo, "chore: a link (fixture)")
    assert refused(repo, PARTIAL_ROWS) == f"{SPEC}/requirements.md {NOT_REGULAR}"


def test_the_closest_testcase_hint_never_reads_a_linked_report_folder(
    ready: Callable[..., Path], tmp_path: Path
) -> None:
    repo = ready()
    trace(repo, {T1: "pass", T3: "pass"})
    copy = attach_report(repo, f"{VAL}.a.xml", '<testcase name="REQ-STM-001 AC-2 empty"/>')
    folder = repo / f"{CHG}/evidence/test-report"
    folder.rename(tmp_path / "outside")
    folder.symlink_to(tmp_path / "outside")
    commit(repo, "chore: a link (fixture)")
    out = refused(repo, ALL_MET)
    assert f"the attached test reports cannot be read: {copy} {NOT_REGULAR}" in out
    assert "closest testcase in" not in out


def test_a_session_record_behind_a_linked_folder_names_no_run_and_nothing_is_written_there(
    ready: Callable[..., Path], tmp_path: Path
) -> None:
    repo = ready()
    record = call_of(repo, "v1")  # the record, as the hooks write it, now in a folder outside
    tmp = repo / ".harness/tmp"
    tmp.rename(tmp_path / "outside")
    tmp.symlink_to(tmp_path / "outside")
    commit(repo, "chore: a link (fixture)")
    before = sorted(p.relative_to(tmp_path / "outside").as_posix() for p in (tmp_path / "outside").rglob("*"))
    assert not record.is_symlink() and record.is_file()  # reached through the link
    out = refused(repo, PARTIAL_ROWS, hook=False)
    assert out.startswith("no record of the calling agent run: --agent and --run-id are checked against the hooks'")
    after = sorted(p.relative_to(tmp_path / "outside").as_posix() for p in (tmp_path / "outside").rglob("*"))
    assert after == before
    assert not (repo / f"{CHG}/conformance.json").exists()


# the worker's records on the run volume (owner 2026-12-23, M06): a sessions folder read in place of the checkout's
def test_the_calling_run_is_read_from_a_sessions_folder_when_one_is_given(
    ready: Callable[..., Path], tmp_path: Path
) -> None:
    repo = ready()
    volume = tmp_path / "volume" / "changes" / CHANGE / "sessions"
    moved = volume / "conformance-build" / CHANGE / f"{REAL}.json"
    moved.parent.mkdir(parents=True)
    shutil.move(call_of(repo, REAL), moved)
    rows = json.dumps(PARTIAL_ROWS)
    conformance_build(repo, rows=rows, catalogue=CATALOGUE, sessions=volume)
    [author] = front_of(repo)["authors"]
    assert (author["agent"], author["agentRunId"]) == ("validator", REAL)
    assert not moved.exists()  # used once, there too
    call_of(repo, REAL)  # given the folder, the checkout's record is not read
    with pytest.raises(RefusedError, match="no record of the calling agent run"):
        conformance_build(repo, rows=rows, catalogue=CATALOGUE, agent="validator", run_id=REAL, sessions=volume)
