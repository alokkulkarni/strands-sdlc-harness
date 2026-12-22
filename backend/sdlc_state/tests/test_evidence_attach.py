"""evidence attach: a report from the change copied into its evidence and recorded (REQ-GOV-003, REQ-ORC-005,
REQ-AGT-007; carried SDD 02 §5, §6, DEV-195, DEV-207).

Ported from sdlc-harness `21adf8c` `packages/cli/src/evidence.ts` `evidenceAttach`: the attach halves of
`evidence.test.ts` 265, 286, 323 and 335; `evidence-replaces.test.ts` 93, 140, 247, 305, 322, 350, 392, 408, 428, 475,
494, 513, 530 and 544; `evidence-review.test.ts` 111, 151, 278 and 300; and `solution-arch.test.ts` 832.
`evidence attach` is the `evidence_attach` library function (the agents' typed tool in M06, D-51), so a case calls it
with one path; the command's argument checks (`--replaces takes one file`, `--kind once`) are the CLI's. A "node
worktree" here is the earlier model's (a branch that is not the plan's), as upstream's `earlier-model.ts` mock makes
it: the change is named. Its build halves are `test_evidence_build.py`'s; the gates' halves (tests-red-first and the
security gate reading the newest report) are `test_gate_verify_evidence.py`'s.

Not here: a Trivy JSON report of an image (owner decision 155 (1)) is the delivery node's, M10; until then a scan report
is SARIF only.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import UsageError
from sdlc_state.evidence import evidence_attach

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")

CHANGE = "CHG-0001"
CHG = f".harness/changes/{CHANGE}"
NODE = "N02-requirements"
P = f"{CHG}/evidence/test-report"
H = f"{CHG}/evidence/history/test-report"
INDEX = f"{CHG}/evidence/attachments.json"
RED = '<testsuite failures="1"><testcase name="AC-1 lists"><failure/></testcase></testsuite>\n'
GREEN = '<testsuite failures="0"><testcase name="AC-1 lists"/></testsuite>\n'
SARIF = json.dumps({"version": "2.1.0", "runs": []})


def attach(repo: Path, file: str, *, kind: str = "test-report", **options: Any) -> dict[str, Any]:
    return evidence_attach(repo, CHANGE, kind=kind, path=file, **options)


def report(repo: Path, file: str, **options: Any) -> dict[str, Any]:
    return attach(repo, file, node=NODE, **options)


def index(repo: Path) -> Any:
    return json.loads(read(repo, INDEX))


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


# evidence.test.ts:265
def test_never_writes_through_a_linked_attachments_index(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    put(repo, "out/deploy.json", '{"env":"dev"}\n')
    outside = tmp_path / "outside-index"
    outside.mkdir()
    (outside / "list.json").write_text("[]\n")
    (repo / CHG / "evidence").mkdir(parents=True)
    (repo / INDEX).symlink_to(outside / "list.json")
    with pytest.raises(UsageError, match=r"attachments\.json is a link or not a file"):
        attach(repo, "out/deploy.json", kind="deploy-record")
    assert (outside / "list.json").read_text() == "[]\n"


# evidence.test.ts:286 (the attach half)
def test_copies_the_file_into_its_kinds_folder_and_records_a_schema_valid_entry(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "out/deploy.json", '{"env":"dev","sha":"abc"}\n')
    entry = attach(repo, "out/deploy.json", kind="deploy-record", description="dev deploy of the merge")
    copy = f"{CHG}/evidence/deploy-record/deploy.json"
    assert entry == {"kind": "deploy-record", "path": copy, "description": "dev deploy of the merge"}
    assert read(repo, copy) == '{"env":"dev","sha":"abc"}\n'
    assert index(repo) == [entry]


# evidence.test.ts:323 (the attach half)
def test_attaching_the_same_file_again_keeps_one_entry_unknown_kinds_and_missing_files_are_refused(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "sbom.json", "{}\n")
    attach(repo, "sbom.json", kind="sbom")
    attach(repo, "sbom.json", kind="sbom")
    assert len(index(repo)) == 1
    with pytest.raises(UsageError, match=r"^unknown attachment kind photo \(one of recipe-log, "):
        attach(repo, "sbom.json", kind="photo")
    with pytest.raises(UsageError, match=r"^nope\.json not found$"):
        attach(repo, "nope.json", kind="sbom")


# evidence.test.ts:335 (the attach half)
def test_attaches_a_nodes_test_report_under_its_kinds_folder(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "build/N05-tests-api.xml", '<testsuite tests="1" failures="1"/>\n')
    attach(repo, "build/N05-tests-api.xml")
    assert index(repo) == [{"kind": "test-report", "path": f"{P}/N05-tests-api.xml"}]


# solution-arch.test.ts:832
def test_refuses_the_kinds_only_the_harness_writes(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "solution.pdf", "%PDF\n")
    with pytest.raises(UsageError, match=r"^attachments of kind solution-architecture are written by docs render"):
        attach(repo, "solution.pdf", kind="solution-architecture")
    with pytest.raises(UsageError, match=r"^attachments of kind delivery-report are written by delivery verify"):
        attach(repo, "solution.pdf", kind="delivery-report")


def test_a_node_the_plan_does_not_have_is_refused(change: Callable[..., Path]) -> None:  # coverage
    repo = change()
    put(repo, "report.xml", RED)
    with pytest.raises(UsageError, match=r"^no node N99-x in CHG-0001$"):
        attach(repo, "report.xml", node="N99-x")


# evidence-replaces.test.ts:93
def test_records_the_newer_report_as_replacing_the_earlier_one_which_moves_to_the_history(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    put(repo, "report-r2.xml", GREEN)
    entry = report(repo, "report-r2.xml", replaces=f"{NODE}.report.xml")
    assert entry == {
        "kind": "test-report",
        "path": f"{P}/{NODE}.report-r2.xml",
        "replaces": f"{H}/{NODE}.report.replaced-1.xml",
    }
    assert read(repo, f"{H}/{NODE}.report.replaced-1.xml") == RED
    assert not (repo / P / f"{NODE}.report.xml").exists()
    assert index(repo) == [{"kind": "test-report", "path": f"{H}/{NODE}.report.replaced-1.xml"}, entry]
    # the full path of the earlier copy is accepted too, and a third round replaces the second
    put(repo, "report-r3.xml", GREEN.replace("lists", "lists again"))
    report(repo, "report-r3.xml", replaces=f"{P}/{NODE}.report-r2.xml")


# evidence-replaces.test.ts:140 (`--replaces takes one file` is the command's)
def test_refuses_what_it_cannot_bind(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    put(repo, "other.xml", RED)
    report(repo, "report.xml")
    attach(repo, "other.xml", node="N03-spec")
    put(repo, "r2.xml", GREEN)
    with pytest.raises(UsageError, match=r"--replaces needs --node"):
        attach(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    with pytest.raises(UsageError, match=r"no test-report attachment N02-requirements\.nope\.xml"):
        report(repo, "r2.xml", replaces=f"{NODE}.nope.xml")
    with pytest.raises(UsageError, match=r"N03-spec\.other\.xml is not N02-requirements's"):
        report(repo, "r2.xml", replaces="N03-spec.other.xml")
    with pytest.raises(UsageError, match=r"no other attachment N02-requirements\.report\.xml"):
        report(repo, "r2.xml", kind="other", replaces=f"{NODE}.report.xml")
    put(repo, "report.xml", RED)
    with pytest.raises(UsageError, match=r"--replaces names the file being attached"):
        report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    put(repo, "r3.xml", GREEN.replace("lists", "lists 3"))
    with pytest.raises(UsageError, match=r"already replaced by .*N02-requirements\.r2\.xml: replace that one"):
        report(repo, "r3.xml", replaces=f"{NODE}.report.xml")


# evidence-replaces.test.ts:247
def test_a_record_whose_replaces_names_no_attachment_is_refused(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    listed = index(repo)
    listed[0]["replaces"] = f"{P}/{NODE}.gone.xml"
    put(repo, INDEX, json.dumps(listed))
    put(repo, "r2.xml", GREEN)
    with pytest.raises(UsageError, match=r"replaces .*N02-requirements\.gone\.xml, which is not attached"):
        report(repo, "r2.xml")


# evidence-replaces.test.ts:305
def test_repeating_an_attach_with_or_without_replaces_keeps_the_replacement(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    put(repo, "r2.xml", GREEN)
    report(repo, "report.xml")
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    report(repo, "r2.xml")
    assert next(e for e in index(repo) if e["path"] == f"{P}/{NODE}.r2.xml")["replaces"] == (
        f"{H}/{NODE}.report.replaced-1.xml"
    )


# evidence-replaces.test.ts:322
def test_an_earlier_rounds_file_attached_again_replacing_its_successor_is_a_new_round(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    put(repo, "r2.xml", GREEN)
    report(repo, "report.xml")
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    report(repo, "report.xml", replaces=f"{NODE}.r2.xml")
    assert index(repo) == [
        {"kind": "test-report", "path": f"{H}/{NODE}.report.replaced-1.xml"},
        {
            "kind": "test-report",
            "path": f"{H}/{NODE}.r2.replaced-1.xml",
            "replaces": f"{H}/{NODE}.report.replaced-1.xml",
        },
        {"kind": "test-report", "path": f"{P}/{NODE}.report.xml", "replaces": f"{H}/{NODE}.r2.replaced-1.xml"},
    ]
    put(repo, "report.xml", RED.replace("lists", "lists again"))
    with pytest.raises(UsageError, match=r"--replaces N02-requirements\.report\.xml"):
        report(repo, "report.xml")


# evidence-replaces.test.ts:350
def test_an_index_that_replaces_one_copy_twice_names_both_one_that_replaces_another_nodes_copy_is_invalid(
    change: Callable[..., Path],
) -> None:
    repo = change()
    for f in ("report.xml", "a.xml", "b.xml"):
        put(repo, f, RED.replace("lists", f))
        report(repo, f)
    listed = index(repo)
    for e in listed:
        if not e["path"].endswith("report.xml"):
            e["replaces"] = f"{P}/{NODE}.report.xml"
    put(repo, INDEX, json.dumps(listed))
    put(repo, "c.xml", GREEN)
    with pytest.raises(
        UsageError,
        match=r"N02-requirements\.report\.xml is replaced twice, by .*N02-requirements\.a\.xml and "
        r".*N02-requirements\.b\.xml: keep the newest round's",
    ):
        report(repo, "c.xml")
    for e in listed:
        e.pop("replaces", None)
    listed[1]["replaces"] = f"{P}/N03-spec.other.xml"
    put(repo, f"{P}/N03-spec.other.xml", RED)
    listed.append({"kind": "test-report", "path": f"{P}/N03-spec.other.xml"})
    put(repo, INDEX, json.dumps(listed))
    with pytest.raises(UsageError, match=r"not a valid attachment list"):
        report(repo, "c.xml")


# evidence-replaces.test.ts:392
def test_in_a_node_worktree_the_replacing_reports_own_record_carries_replaces(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    commit(repo, "test: round 1 report")
    git(repo, "switch", "-q", "-c", "feature/CHG-0001-x--n2")
    put(repo, "r2.xml", GREEN)
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    record = json.loads(read(repo, f"{CHG}/evidence/index/test-report/{NODE}.r2.xml.json"))
    assert record["replaces"] == f"{H}/{NODE}.report.replaced-1.xml"


# evidence-replaces.test.ts:408
def test_attaching_the_same_copy_again_replacing_another_copy_is_refused(change: Callable[..., Path]) -> None:
    repo = change()
    for f in ("report.xml", "a.xml"):
        put(repo, f, RED.replace("lists", f))
        report(repo, f)
    put(repo, "r2.xml", GREEN)
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    with pytest.raises(UsageError, match=r"N02-requirements\.r2\.xml already replaces .*N02-requirements\.report\.xml"):
        report(repo, "r2.xml", replaces=f"{NODE}.a.xml")


# evidence-replaces.test.ts:428 (the attach half; the gate's is test_gate_verify_evidence.py's)
def test_a_report_under_the_same_name_replaces_the_earlier_one_on_the_change_branch_twice(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    put(repo, "report.xml", GREEN)
    entry = report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    assert entry == {
        "kind": "test-report",
        "path": f"{P}/{NODE}.report.xml",
        "replaces": f"{H}/{NODE}.report.replaced-1.xml",
    }
    assert read(repo, f"{P}/{NODE}.report.xml") == GREEN
    assert read(repo, f"{H}/{NODE}.report.replaced-1.xml") == RED
    report(repo, "report.xml")  # the same attach again is a repeat
    third = RED.replace("lists", "lists 3")
    put(repo, "report.xml", third)
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    assert read(repo, f"{P}/{NODE}.report.xml") == third
    assert read(repo, f"{H}/{NODE}.report.replaced-2.xml") == GREEN
    assert index(repo) == [
        {"kind": "test-report", "path": f"{H}/{NODE}.report.replaced-1.xml"},
        {
            "kind": "test-report",
            "path": f"{H}/{NODE}.report.replaced-2.xml",
            "replaces": f"{H}/{NODE}.report.replaced-1.xml",
        },
        {"kind": "test-report", "path": f"{P}/{NODE}.report.xml", "replaces": f"{H}/{NODE}.report.replaced-2.xml"},
    ]


# evidence-replaces.test.ts:475
def test_in_a_node_worktree_the_replaced_copys_record_moves_with_it(change: Callable[..., Path]) -> None:
    repo = change()
    git(repo, "switch", "-q", "-c", "feature/CHG-0001-x--n2")
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    put(repo, "report.xml", GREEN)
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    records = f"{CHG}/evidence/index/test-report"
    assert json.loads(read(repo, f"{records}/{NODE}.report.xml.json")) == {
        "kind": "test-report",
        "path": f"{P}/{NODE}.report.xml",
        "replaces": f"{H}/{NODE}.report.replaced-1.xml",
    }
    assert json.loads(read(repo, f"{records}/{NODE}.report.replaced-1.xml.json")) == {
        "kind": "test-report",
        "path": f"{H}/{NODE}.report.replaced-1.xml",
    }
    assert read(repo, f"{H}/{NODE}.report.replaced-1.xml") == RED


# evidence-replaces.test.ts:494
def test_in_a_node_worktree_a_copy_attached_on_the_change_branch_moves_out_of_the_shared_index(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    commit(repo, "test: round 1 report")
    git(repo, "switch", "-q", "-c", "feature/CHG-0001-x--n2")
    put(repo, "report.xml", GREEN)
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    assert index(repo) == [{"kind": "test-report", "path": f"{H}/{NODE}.report.replaced-1.xml"}]
    assert json.loads(read(repo, f"{CHG}/evidence/index/test-report/{NODE}.report.xml.json")) == {
        "kind": "test-report",
        "path": f"{P}/{NODE}.report.xml",
        "replaces": f"{H}/{NODE}.report.replaced-1.xml",
    }


# evidence-replaces.test.ts:513
def test_the_identical_file_is_still_not_its_own_replacement(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    with pytest.raises(UsageError, match=r"--replaces names the file being attached"):
        report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    assert read(repo, f"{P}/{NODE}.report.xml") == RED


# evidence-replaces.test.ts:530
def test_repeating_a_replacement_by_name_or_by_path_is_a_repeat(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    put(repo, "report.xml", GREEN)
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    put(repo, "r2.xml", GREEN.replace("lists", "lists 2"))
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    report(repo, "r2.xml", replaces=f"{P}/{NODE}.report.xml")


# evidence-replaces.test.ts:544
def test_a_nodes_later_round_replaces_a_copy_attached_without_a_node(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "gitleaks.sarif", SARIF)
    attach(repo, "gitleaks.sarif", kind="scan-report")
    put(repo, "gitleaks.sarif", SARIF.replace("[]", '[{"results":[]}]'))
    attach(repo, "gitleaks.sarif", kind="scan-report", node=NODE, replaces="gitleaks.sarif")
    assert index(repo) == [
        {"kind": "scan-report", "path": f"{CHG}/evidence/history/scan-report/gitleaks.replaced-1.sarif"},
        {
            "kind": "scan-report",
            "path": f"{CHG}/evidence/scan-report/{NODE}.gitleaks.sarif",
            "replaces": f"{CHG}/evidence/history/scan-report/gitleaks.replaced-1.sarif",
        },
    ]


# evidence-review.test.ts:111
def test_refuses_files_outside_the_repository_links_that_leave_it_and_folders(change: Callable[..., Path]) -> None:
    repo = change()
    (repo.parent / "secret.txt").write_text("placeholder\n")
    with pytest.raises(UsageError, match="outside the repository"):
        attach(repo, "../secret.txt", kind="other")
    (repo / "link.txt").symlink_to(repo.parent / "secret.txt")
    with pytest.raises(UsageError, match="outside the repository"):
        attach(repo, "link.txt", kind="other")
    put(repo, "reports/a/scan.sarif", SARIF)
    with pytest.raises(UsageError, match="not a regular file"):
        attach(repo, "reports", kind="scan-report")
    attach(repo, "scan.sarif", kind="scan-report", cwd=repo / "reports/a")
    attach(repo, str(repo / "reports/a/scan.sarif"), kind="scan-report")


# evidence-review.test.ts:151 (the attach half)
def test_refuses_a_different_file_with_the_same_name_and_a_corrupt_index(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "a/report.json", "{}")
    put(repo, "b/report.json", '{"x":1}')
    attach(repo, "a/report.json", kind="other")
    with pytest.raises(UsageError, match=r"already holds a different report\.json"):
        attach(repo, "b/report.json", kind="other")
    put(repo, INDEX, "{}")
    with pytest.raises(UsageError, match=r"attachments\.json is not a valid attachment list"):
        attach(repo, "a/report.json", kind="other")


# evidence-review.test.ts:278
def test_never_writes_through_a_link_at_the_destination_or_a_linked_evidence_folder(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = change()
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / CHG / "evidence/sbom").mkdir(parents=True)
    (repo / CHG / "evidence/sbom/sbom.json").symlink_to(outside / "pwned.json")
    put(repo, "sbom.json", '{"bomFormat":"CycloneDX"}\n')
    with pytest.raises(UsageError, match="symbolic link"):
        attach(repo, "sbom.json", kind="sbom")
    assert not (outside / "pwned.json").exists()
    (repo / CHG / "evidence/sbom/sbom.json").unlink()
    (repo / CHG / "evidence/sbom").rmdir()
    (repo / CHG / "evidence").rmdir()
    (repo / CHG / "evidence").symlink_to(outside)
    with pytest.raises(UsageError, match="outside the repository"):
        attach(repo, "sbom.json", kind="sbom")
    assert list(outside.iterdir()) == []


# beyond upstream (CLAUDE.md rule 19): a folder link inside the repository is not written through either
def test_never_writes_through_a_folder_link_inside_the_repository(change: Callable[..., Path]) -> None:
    repo = change()
    (repo / "elsewhere").mkdir()
    (repo / CHG / "evidence").symlink_to(repo / "elsewhere")
    put(repo, "sbom.json", "{}\n")
    with pytest.raises(UsageError, match=r"evidence/sbom/ is reached through a symbolic link"):
        attach(repo, "sbom.json", kind="sbom")
    assert list((repo / "elsewhere").iterdir()) == []


# evidence-review.test.ts:300 (the attach half)
def test_refuses_sarif_whose_results_or_rules_are_not_lists(change: Callable[..., Path]) -> None:
    repo = change()
    runs: list[dict[str, Any]] = [{"results": {}}, {"tool": {"driver": {"name": "x", "rules": {}}}, "results": []}]
    for run in runs:
        put(repo, "bad.sarif", json.dumps({"version": "2.1.0", "runs": [run]}))
        with pytest.raises(UsageError, match="not a SARIF report"):
            attach(repo, "bad.sarif", kind="scan-report")
    put(repo, "bad.sarif", "not json")
    with pytest.raises(UsageError, match="not a SARIF report"):
        attach(repo, "bad.sarif", kind="scan-report")
