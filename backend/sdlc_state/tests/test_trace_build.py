"""trace build: requirements to acceptance criteria to tests and code for the change's diff, read from HEAD, with every
other change listed as unmapped (carried REQ-AGT-005, SDD 02 §5, §13; the critic and validator findings of upstream's
M03d reviews).

Ported from sdlc-harness `21adf8c` `packages/cli/test/trace.test.ts` 87, 130 (the library half: without `out` nothing
is written), 162 (its missing requirements half; the report half is `test_trace_results.py`'s) and 172;
`trace-review.test.ts` 43, 58, 81, 91, 108, 120, 130 and 151; `trace-rereview.test.ts` 75 (its refusal; the parsing
halves of 66, 75 and 331 are `test_trace.py`'s), 84, 99, 117, 351, 364, 376, 387 and 406. `harness trace build --out`
is `trace_build(root, None, out=True)` (D-51; the typed tool `trace_build` is M06's, the command map).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import git, put, read
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import UsageError
from sdlc_state.trace_build import trace_build

CHG = ".harness/changes/CHG-0001"
SPEC = "docs/specs/CHG-0001"


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def specced(change: Callable[..., Path], requirements: str) -> Path:
    """The change with its requirements and SDD committed (upstream's `change(requirements)`)."""
    repo = change()
    put(repo, f"{SPEC}/requirements.md", requirements)
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    commit(repo, "docs(spec): draft")
    return repo


def on_base(repo: Path, path: str, text: str) -> None:
    """A file that already exists on the base branch (develop), merged into the change branch."""
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    put(repo, path, text)
    commit(repo, f"chore: {path} on develop")
    git(repo, "switch", "-q", branch)
    git(repo, "merge", "-q", "--no-edit", "develop")


def trace(repo: Path) -> dict[str, Any]:
    trace_build(repo, None, out=True)
    t: dict[str, Any] = json.loads(read(repo, f"{CHG}/traceability.json"))
    return t


def crit(t: dict[str, Any], req: str, criterion: str) -> dict[str, Any]:
    r = next(x for x in t["requirements"] if x["id"] == req)
    c: dict[str, Any] = next(x for x in r["acceptanceCriteria"] if x["id"] == criterion)
    return c


STATEMENTS = "\n".join(
    [
        "# Requirements",
        "",
        "## REQ-STM-001 List statements",
        "- AC-1: Given an account, when I list statements, then I see the last 12.",
        "- AC-2: Given no statements, then I see an empty list.",
        "",
        "## REQ-STM-002 Page size",
        "- AC-1: Page size is at most 100.",
        "",
        "## REQ-STM-003 Audit",
        "Every read is audited.",
        "",
    ]
)


def statements(change: Callable[..., Path]) -> Path:
    """trace.test.ts's `change`: tests that name their requirements, code annotated with them, and one stray hunk."""
    repo = specced(change, STATEMENTS)
    put(
        repo,
        "service/src/test/java/acme/StatementsTest.java",
        "\n".join(
            [
                "class StatementsTest {",
                "  // REQ-STM-001 AC-1",
                "  @Test void listsLastTwelve() {}",
                '  @Test @DisplayName("REQ-STM-001 AC-2 empty list") void emptyList() {}',
                "  @Test void unrelated() {}",
                "}",
                "",
            ]
        ),
    )
    put(repo, "web/src/statements.test.ts", 'it("REQ-STM-002 AC-1 caps the page size at 100", () => {});\n')
    put(
        repo,
        "service/src/main/java/acme/Statements.java",
        "class Statements {\n  // REQ-STM-001\n  List<Statement> last12() { return null; }\n}\n",
    )
    put(repo, "service/src/main/java/acme/Page.java", "class Page { int max = 100; } // REQ-STM-002\n")
    put(repo, "service/src/main/java/acme/Extra.java", "class Extra {}\n")
    commit(repo, "feat(api): statements")
    return repo


# trace.test.ts:87
def test_maps_requirements_to_criteria_to_tests_and_code_and_reports_unmapped_hunks(
    change: Callable[..., Path],
) -> None:
    repo = statements(change)
    t = trace(repo)
    assert validate_schema("traceability", t).issues == []
    assert t["changeId"] == "CHG-0001"
    assert t["base"] == git(repo, "merge-base", "HEAD", "develop")
    assert t["head"] == git(repo, "rev-parse", "HEAD")
    assert [r["id"] for r in t["requirements"]] == ["REQ-STM-001", "REQ-STM-002", "REQ-STM-003"]
    ac1 = crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")
    assert ac1["tests"] == ["service/src/test/java/acme/StatementsTest.java::listsLastTwelve"]
    assert ac1["code"] == ["service/src/main/java/acme/Statements.java:L1-L4"]
    assert ac1["status"] == "covered"
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["tests"] == [
        "service/src/test/java/acme/StatementsTest.java::REQ-STM-001 AC-2 empty list"
    ]
    page = crit(t, "REQ-STM-002", "REQ-STM-002/AC-1")
    assert page["tests"] == ["web/src/statements.test.ts::REQ-STM-002 AC-1 caps the page size at 100"]
    assert page["code"] == ["service/src/main/java/acme/Page.java:L1-L1"]
    assert page["status"] == "covered"
    # a requirement without AC lines is its own single criterion; no test and no code here
    audit = crit(t, "REQ-STM-003", "REQ-STM-003")
    assert (audit["tests"], audit["code"], audit["status"]) == ([], [], "missing-test")
    assert t["unmappedHunks"] == [
        {"location": "service/src/main/java/acme/Extra.java:L1-L1", "classification": "creep"},
        {
            "location": "service/src/test/java/acme/StatementsTest.java:L5-L5",
            "classification": "test-support",
            "note": "test names no requirement",
        },
    ]


# trace.test.ts:130 (the library half: no command prints it, trace build is a typed tool in M06, D-51)
def test_without_out_returns_the_traceability_and_writes_nothing(change: Callable[..., Path]) -> None:
    repo = statements(change)
    built = trace_build(repo, None)
    assert len(built["traceability"]["requirements"]) == 3
    assert git(repo, "status", "--porcelain") == ""


# trace.test.ts:162 (the missing requirements half)
def test_refuses_without_the_changes_requirements(change: Callable[..., Path]) -> None:
    repo = change()
    with pytest.raises(UsageError, match=r"requirements\.md not found"):
        trace_build(repo, None)


# trace.test.ts:172
def test_classifies_generated_and_test_support_hunks_instead_of_calling_them_creep(
    change: Callable[..., Path],
) -> None:
    repo = statements(change)
    put(repo, "web/src/generated/api.ts", "// GENERATED by openapi — do not edit\nexport type A = 1;\n")
    put(repo, "web/test/helpers.ts", "export const seed = 1;\n")
    commit(repo, "chore: generated and helpers")
    unmapped = trace(repo)["unmappedHunks"]
    assert {"location": "web/src/generated/api.ts:L1-L2", "classification": "generated"} in unmapped
    assert {"location": "web/test/helpers.ts:L1-L1", "classification": "test-support"} in unmapped


REVIEW = (
    "## REQ-STM-001 List\n- AC-1: lists\n- AC-2: empty\n\n## REQ-STM-002 Page\n- AC-1: capped\n"
    "- REQ-GOV-003 applies here too, unlike AC-7 of the old spec\n\n## Notes\n- AC-9 belongs to nothing\n"
)


# trace-review.test.ts:43
def test_only_headings_start_a_requirement_a_non_req_heading_ends_one_criteria_are_qualified(
    change: Callable[..., Path],
) -> None:
    t = trace(specced(change, REVIEW))
    assert [r["id"] for r in t["requirements"]] == ["REQ-STM-001", "REQ-STM-002"]
    assert [c["id"] for c in t["requirements"][0]["acceptanceCriteria"]] == ["REQ-STM-001/AC-1", "REQ-STM-001/AC-2"]
    assert [c["id"] for c in t["requirements"][1]["acceptanceCriteria"]] == ["REQ-STM-002/AC-1"]


# trace-review.test.ts:58
def test_pairs_each_criterion_with_the_requirement_before_it_alone_or_unknown_covers_nothing(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                'it("REQ-STM-001 AC-1 and REQ-STM-002 AC-1 together", () => {});',
                'it("REQ-STM-001 only the requirement", () => {});',
                'it("REQ-STM-001 AC-9 a typo", () => {});',
                "",
            ]
        ),
    )
    commit(repo, "test: mapping")
    t = trace(repo)
    both = ["web/a.test.ts::REQ-STM-001 AC-1 and REQ-STM-002 AC-1 together"]
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["tests"] == both
    assert crit(t, "REQ-STM-002", "REQ-STM-002/AC-1")["tests"] == both
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["tests"] == []


# trace-review.test.ts:81
def test_reads_tests_from_head_not_from_uncommitted_edits(change: Callable[..., Path]) -> None:
    repo = specced(change, REVIEW)
    put(repo, "web/a.test.ts", 'it("REQ-STM-001 AC-1 lists", () => {});\n')
    commit(repo, "test: a")
    put(repo, "web/a.test.ts", 'it("REQ-STM-001 AC-2 claimed but not committed", () => {});\n')
    t = trace(repo)
    assert len(crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["tests"]) == 1
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["tests"] == []


# trace-review.test.ts:91
def test_keeps_apostrophes_in_names_and_does_not_take_regex_test_calls_for_tests(change: Callable[..., Path]) -> None:
    repo = specced(change, REVIEW)
    put(
        repo,
        "web/a.test.ts",
        "it(\"REQ-STM-001 AC-1 doesn't break\", () => { expect(/REQ-STM-001 AC-2/.test('x')).toBe(false); });\n",
    )
    commit(repo, "test: names")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["tests"] == ["web/a.test.ts::REQ-STM-001 AC-1 doesn't break"]
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["tests"] == []


# trace-review.test.ts:108
def test_an_edit_inside_an_annotated_function_maps_to_the_annotation_above_it(change: Callable[..., Path]) -> None:
    repo = specced(change, REVIEW)
    on_base(repo, "src/a.ts", "// REQ-STM-001 AC-1\nexport function list() {\n  return 1;\n}\n")
    put(repo, "src/a.ts", "// REQ-STM-001 AC-1\nexport function list() {\n  return 2;\n}\n")
    commit(repo, "fix: list")
    t = trace(repo)
    assert "src/a.ts:L3-L3" in crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"]
    assert t["unmappedHunks"] == []


# trace-review.test.ts:120
def test_parses_paths_with_spaces_and_non_ascii_names_and_lines_that_start_with_plus_plus(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    put(repo, "src/with space.ts", "// REQ-STM-001 AC-1\n++counter;\n")
    put(repo, "src/café.ts", "export const x = 1;\n")
    commit(repo, "feat: odd paths")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == ["src/with space.ts:L1-L2"]
    assert t["unmappedHunks"] == [{"location": "src/café.ts:L1-L1", "classification": "creep"}]


# trace-review.test.ts:130
def test_does_not_hide_hunks_code_under_a_test_folder_unmapped_tests_and_deletions(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    on_base(repo, "src/old.ts", "// REQ-STM-001 AC-2\nexport const old = 1;\n")
    git(repo, "rm", "-q", "src/old.ts")
    put(repo, "src/main/java/acme/test/Backdoor.java", "class Backdoor {}\n")
    put(repo, "web/b.test.ts", 'it("does something unrelated", () => {});\n')
    commit(repo, "chore: mixed")
    unmapped = trace(repo)["unmappedHunks"]
    for hunk in (
        {"location": "src/main/java/acme/test/Backdoor.java:L1-L1", "classification": "creep"},
        {"location": "web/b.test.ts:L1-L1", "classification": "test-support", "note": "test names no requirement"},
        {"location": "src/old.ts:deleted", "classification": "creep", "note": "deleted"},
    ):
        assert hunk in unmapped


# trace-review.test.ts:151
def test_a_comment_mentioning_user_generated_content_is_not_a_generated_file_header(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    put(repo, "src/upload.ts", "/** Sanitises user-generated uploads */\nexport const u = 1;\n")
    put(repo, "src/api.gen.ts", "// GENERATED by openapi-generator — do not edit\nexport const g = 1;\n")
    commit(repo, "feat: upload")
    unmapped = trace(repo)["unmappedHunks"]
    assert {"location": "src/upload.ts:L1-L2", "classification": "creep"} in unmapped
    assert {"location": "src/api.gen.ts:L1-L2", "classification": "generated"} in unmapped


REREVIEW = (
    "## REQ-STM-001 List\n\n### Acceptance criteria\n\n1. AC-1: lists\n- [ ] AC-2: empty\n\n"
    "## REQ-STM-002 Page\n- AC-1: capped\n"
)


# trace-rereview.test.ts:75 (its refusal)
def test_refuses_a_requirements_file_with_no_requirement_it_can_read(change: Callable[..., Path]) -> None:
    repo = specced(change, "# Requirements\n\n- REQ-STM-001: lists\n")
    with pytest.raises(UsageError, match="no requirements found"):
        trace_build(repo, None)


# trace-rereview.test.ts:84
def test_reads_comment_lines_top_down_before_the_test_name(change: Callable[..., Path]) -> None:
    repo = specced(change, REREVIEW)
    put(
        repo,
        "web/a.test.ts",
        '// REQ-STM-001\n// AC-1\nit("lists", () => {});\n// REQ-STM-001\nit("AC-2 empty", () => {});\n',
    )
    commit(repo, "test: comments")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["tests"] == ["web/a.test.ts::lists"]
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["tests"] == ["web/a.test.ts::AC-2 empty"]


# trace-rereview.test.ts:99
def test_an_edit_in_an_unannotated_function_far_below_anothers_annotation_is_creep(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)
    filler = "\n".join(f"  const v{i} = {i};" for i in range(30))
    head = f"// REQ-STM-001 AC-1\nexport function list() {{\n{filler}\n}}\n\nexport function other() {{\n"
    on_base(repo, "src/a.ts", f"{head}  return 1;\n}}\n")
    put(repo, "src/a.ts", f"{head}  return 42; // backdoor\n}}\n")
    commit(repo, "chore: other")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == []
    assert t["unmappedHunks"] == [{"location": "src/a.ts:L36-L36", "classification": "creep"}]


# trace-rereview.test.ts:117
def test_lists_pure_line_deletions_edits_inside_test_bodies_and_binary_files(change: Callable[..., Path]) -> None:
    repo = specced(change, REREVIEW)
    on_base(
        repo, "src/auth.ts", "export function admin(u) {\n  if (!u.admin) throw new Error('no');\n  return true;\n}\n"
    )
    on_base(repo, "web/c.test.ts", 'it("REQ-STM-001 AC-1 lists", () => {\n  expect(list()).toHaveLength(12);\n});\n')
    put(repo, "src/auth.ts", "export function admin(u) {\n  return true;\n}\n")
    put(repo, "web/c.test.ts", 'it("REQ-STM-001 AC-1 lists", () => {\n  expect(true).toBe(true);\n});\n')
    (repo / "blob.bin").write_bytes(bytes([0, 1, 2, 0, 255]))
    commit(repo, "chore: weaken")
    unmapped = trace(repo)["unmappedHunks"]
    for hunk in (
        {"location": "src/auth.ts:deleted L2-L2", "classification": "creep", "note": "lines deleted"},
        {
            "location": "web/c.test.ts:L2-L2",
            "classification": "test-support",
            "note": "edits test REQ-STM-001 AC-1 lists",
        },
        {"location": "blob.bin:binary", "classification": "creep", "note": "binary file"},
    ):
        assert hunk in unmapped


# trace-rereview.test.ts:351
def test_an_edit_inside_an_annotated_method_maps_to_the_methods_annotation_not_the_classs(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)

    def source(ret: str) -> str:
        return (
            "// REQ-STM-002 AC-1\nexport class S {\n  other() {\n    return 0;\n  }\n\n"
            f"  // REQ-STM-001 AC-1\n  @Get()\n  list() {{\n    return {ret};\n  }}\n}}\n"
        )

    on_base(repo, "src/S.ts", source("1"))
    put(repo, "src/S.ts", source("2"))
    commit(repo, "fix: list")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == ["src/S.ts:L10-L10"]
    assert crit(t, "REQ-STM-002", "REQ-STM-002/AC-1")["code"] == []
    assert t["unmappedHunks"] == []


# trace-rereview.test.ts:364
def test_an_annotated_method_in_an_unannotated_class_maps_and_its_unannotated_sibling_is_creep(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)

    def source(a: str, b: str) -> str:
        return (
            f"export class S {{\n  // REQ-STM-001 AC-1\n  list() {{\n    return {a};\n  }}\n\n"
            f"  other() {{\n    return {b};\n  }}\n}}\n"
        )

    on_base(repo, "src/S.ts", source("1", "0"))
    put(repo, "src/S.ts", source("2", "42"))
    commit(repo, "chore: both")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == ["src/S.ts:L4-L4"]
    assert t["unmappedHunks"] == [{"location": "src/S.ts:L8-L8", "classification": "creep"}]


# trace-rereview.test.ts:376
def test_a_new_function_appended_after_an_annotated_one_does_not_borrow_its_annotation(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)
    listing = "// REQ-STM-001 AC-1\nexport function list() {\n  return 1;\n}\n"
    on_base(repo, "src/a.ts", listing)
    put(repo, "src/a.ts", f"{listing}\nexport function evil() {{\n  return 2;\n}}\n")
    commit(repo, "feat: evil")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == []
    assert t["unmappedHunks"] == [{"location": "src/a.ts:L5-L8", "classification": "creep"}]


# trace-rereview.test.ts:387
def test_a_new_declaration_whose_hunk_starts_with_a_comment_does_not_borrow_the_siblings_annotation(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)
    py = "# REQ-STM-001 AC-1\n@app.get('/')\ndef list():\n    return 1\n"
    ts = "// REQ-STM-001 AC-1\nexport const LIMIT = 1;\n"
    on_base(repo, "src/a.py", py)
    on_base(repo, "src/k.ts", ts)
    put(repo, "src/a.py", f"{py}\n# helper\ndef evil():\n    return 2\n")
    put(repo, "src/k.ts", f"{ts}\n// tweak\nexport const EVIL = 2;\n")
    commit(repo, "feat: siblings")
    t = trace(repo)
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["code"] == []
    assert {"location": "src/a.py:L5-L8", "classification": "creep"} in t["unmappedHunks"]
    assert {"location": "src/k.ts:L3-L5", "classification": "creep"} in t["unmappedHunks"]


# trace-rereview.test.ts:406
def test_a_mode_only_change_is_listed_as_a_mode_change(change: Callable[..., Path]) -> None:
    repo = specced(change, REREVIEW)
    on_base(repo, "tools/run.sh", "echo hi\n")
    os.chmod(repo / "tools/run.sh", 0o755)  # noqa: S103 (upstream's mode change)
    commit(repo, "chore: executable")
    assert trace(repo)["unmappedHunks"] == [
        {"location": "tools/run.sh:mode", "classification": "creep", "note": "mode changed"}
    ]
