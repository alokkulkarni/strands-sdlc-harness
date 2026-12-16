"""The clarifications reader and the `clarified` gate's re-check (REQ-ORC-001, REQ-GOV-006; carried SDD 02 §5, skill
clarify-requirements).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`readClarifications`, `withoutFences`, and the
`clarified` branch of `attestationProblems`). The cases are the reader's halves of:

- `gates.test.ts` 223 (gate record's re-check; the record itself is gate record's, which calls `clarified_problems`)
  and 620 (gate verify's re-check: the verify half is `test_gate_verify.py`'s);
- `gates-review.test.ts` 400, 422, 443 and `gates-rereview.test.ts` 106 (the missing-file half; its attestation half is
  a verdict rule, `test_verdicts.py`), each read through gate verify upstream (`test_gate_verify.py`);
- `gates-edges.test.ts` 268 (the clarifications half; the requester half is a verdict rule, and the case is gate
  verify's, `test_gate_verify.py`);
- `gate-verify-pending.test.ts` 158 and 219 (the open questions the reader finds; the note that prints them is
  `test_gate_verify_pending.py`'s) and 238 (the reader: fences, CRLF, linear work).

Beyond upstream: a clarifications file that is a symbolic link, in a linked folder, over the size limit or not UTF-8
is a problem, never read through and never an exception (CLAUDE.md rules 19, 21). `plan/port-ledger-m04.md` maps every
case.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path

import pytest
from sdlc_state.clarifications import clarified_problems, read_clarifications

CHG = ".harness/changes/CHG-0001"
FILE = f"{CHG}/clarifications.md"
FORMAT = (
    'is not in the ## Q<n>. format: write "## Q1. <question>" then "**Answer:** …" or "**Waived:** <who> — <why>" '
    "(skill clarify-requirements)"
)


def write(root: Path, text: str | bytes) -> None:
    (root / CHG).mkdir(parents=True, exist_ok=True)
    data = text.encode() if isinstance(text, str) else text
    (root / FILE).write_bytes(data)


def problems(root: Path) -> list[str]:
    return clarified_problems(root, "CHG-0001", "N01-clarify")


# gates.test.ts 223
def test_a_passing_clarified_needs_clarifications_md_to_pass_its_re_check_when_it_is_recorded(tmp_path: Path) -> None:
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md is missing"]
    write(tmp_path, "# Clarifications\n\nNo questions.\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md has no questions (## Q1. …)"]
    write(tmp_path, "# Clarifications\n\n## Q1. Where?\n\n**Answer:**\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md: Q1 is neither answered nor waived"]
    write(tmp_path, "# Clarifications\n\n## Q1. Where?\n\n**Answer:** At the end.\n")
    assert problems(tmp_path) == []


# gates.test.ts 620
def test_re_checks_clarified_every_question_answered_or_waived(tmp_path: Path) -> None:
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md is missing"]
    text = (
        "# Clarifications\n\n## Q1. Which teams?\n**Answer:** all of them\n\n## Q2. Which period?\n\n"
        "## Q3. Export?\n**Waived:** @po — later change\n"
    )
    write(tmp_path, text)
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md: Q2 is neither answered nor waived"]
    text = text.replace("## Q2. Which period?\n", "## Q2. Which period?\n**Answer:** 90 days\n")
    write(tmp_path, text)
    assert problems(tmp_path) == []
    # carried DEV-168: a later phase's question left open fails the re-check until the person answers or waives it
    write(tmp_path, f"{text}\n## Q4. Should completed items stay visible?\n\nAsked in phase 3.\n\n**Answer:**\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md: Q4 is neither answered nor waived"]


# gates-review.test.ts 400
def test_only_q_sections_count_an_empty_answer_is_unanswered_malformed_headings_are_reported() -> None:
    assert read_clarifications("# C\n## Open questions\nnone\n").problems == [
        "clarifications.md has no questions (## Q1. …)"
    ]
    found = read_clarifications("## Q1. Scope?\n**Answer:**\nsomething later\n\n## Q2: Period?\n**Answer:** 90 days\n")
    assert found.problems == [
        "clarifications.md: Q1 is neither answered nor waived",
        f'clarifications.md: "## Q2: Period?" {FORMAT}',
    ]
    assert found.open == ["Q1"]


# gates-review.test.ts 422
def test_a_question_heading_at_another_level_or_style_is_reported_with_the_format_to_use() -> None:
    text = (
        '# Clarifications\n\n## Questions\n\n### Q1 — Definition of "team"\nWhere does the mapping come from?\n\n'
        "**Answer:** GitHub Teams\n"
    )
    assert read_clarifications(text).problems == [f'clarifications.md: "### Q1 — Definition of "team"" {FORMAT}']
    assert read_clarifications("# Q7 Top level\n").problems == [f'clarifications.md: "# Q7 Top level" {FORMAT}']


# gates-review.test.ts 443
def test_an_answer_under_a_subheading_of_its_question_counts_fenced_code_is_not_read() -> None:
    text = "\n".join(
        [
            "## Q1. Where does the team mapping come from?",
            "",
            "### Context",
            "The seats API has no team field.",
            "",
            "**Answer:** GitHub Teams",
            "",
            "## Q2. How should a bad heading look?",
            "",
            "```markdown",
            "### Q3 — like this",
            "## Q4. or a fenced question",
            "```",
            "",
            "**Waived:** @po — not needed",
            "",
        ]
    )
    assert read_clarifications(text).problems == []
    assert read_clarifications(text).open == []


# gates-rereview.test.ts 106 (the re-check's half)
def test_a_hand_written_clarified_is_re_checked_against_the_file(tmp_path: Path) -> None:
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md is missing"]


# gates-edges.test.ts 268 (the clarifications half)
def test_clarifications_without_questions(tmp_path: Path) -> None:
    write(tmp_path, "# Clarifications\n\nNone yet.\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md has no questions (## Q1. …)"]


# gate-verify-pending.test.ts 158 (the reader's half)
def test_the_open_questions_are_those_neither_answered_nor_waived_a_fenced_answer_is_none() -> None:
    text = "\n".join(
        [
            "# Clarifications",
            "",
            "## Q1. Which accounts?",
            "",
            "**Answer:**",
            "",
            "## Q2. Which currency?",
            "",
            "**Answer:** GBP",
            "",
            "## Q3. Who exports?",
            "",
            "```",
            "**Answer:** an example in a fence is not an answer",
            "```",
            "",
            "## Q4. Retention?",
            "",
            "**Waived:** @po — later",
            "",
            "## Q5. Format?",
            "",
            "**Answer:**   ",
            "",
        ]
    )
    assert read_clarifications(text).open == ["Q1", "Q3", "Q5"]
    assert read_clarifications("# Clarifications\n\n## Q1. Which accounts?\n\n**Answer:**\n").open == ["Q1"]
    assert read_clarifications("# Clarifications\n\n## Q1. Which accounts?\n\n**Answer:** all\n").open == []


# gate-verify-pending.test.ts 219 (the reader's half)
def test_every_open_question_is_found_in_order() -> None:
    n = 2000
    body = "\n".join(f"## Q{i + 1}. q{i + 1}?\n\n**Answer:**\n" for i in range(n))
    found = read_clarifications(f"# Clarifications\n\n{body}")
    assert found.open == [f"Q{i + 1}" for i in range(n)]
    # an id is Q and digits, cut short: the file is anyone's text
    assert read_clarifications(f"## Q{'9' * 40}. long?\n").open == [f"Q{'9' * 11}"]


def _fences(n: int) -> str:
    return "## Q1. a?\n\n" + "```a\n" * n + "**Answer:**\n"


def _open_seconds(raw: str, runs: int) -> float:
    best = math.inf
    for _ in range(runs):
        started = time.perf_counter()
        assert read_clarifications(raw).open == ["Q1"]
        best = min(best, time.perf_counter() - started)
    return best


# gate-verify-pending.test.ts 238
def test_the_reader_fences_closed_or_not_and_linear_in_the_file_size() -> None:
    assert read_clarifications("## Q1. a?\n\n```\n**Answer:** no\n```\n\n## Q2. b?\n\n~~~x\n**Answer:** no\n").open == [
        "Q1"
    ]
    assert read_clarifications("## Q1. a?\n```\n## Q2. b?\n```\n**Answer:** yes\n").open == []
    # CRLF lines close a fence as LF ones do (a fenced example never answers a question)
    assert read_clarifications("## Q1. a?\r\n```\r\n**Answer:** x\r\n```\r\n").open == ["Q1"]
    # a fence closes on its own marker alone, trailing blanks allowed; another marker does not close it
    assert read_clarifications("## Q1. a?\n```\n~~~\n**Answer:** x\n```  \t\n").open == ["Q1"]
    # Every fence left open once scanned to the end of the file (quadratic). Twenty times the fences take about
    # twenty times as long when the reader is linear; the limit is twice that growth (the repository's growth test,
    # owner 2026-12-15), so a slow machine does not fail it. A second pair is timed only after a near miss.
    small_raw, large_raw = _fences(5_000), _fences(100_000)
    for _ in range(2):
        small = _open_seconds(small_raw, runs=3)
        large = _open_seconds(large_raw, runs=1)
        if large < 40 * small or large >= 80 * small:
            break
    assert large < 40 * small, f"100,000 fences took {large:.3f} s, 5,000 took {small:.3f} s ({large / small:.1f}x)"


# beyond upstream (CLAUDE.md rules 19, 21): the file is data, read bounded and never through a link
def test_a_file_that_cannot_be_read_as_data_is_a_problem(tmp_path: Path) -> None:
    write(tmp_path, b"## Q1. a?\n**Answer:** \xff\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md is not UTF-8 text"]
    (tmp_path / FILE).unlink()
    (tmp_path / "elsewhere.md").write_text("## Q1. a?\n**Answer:** yes\n")
    os.symlink(tmp_path / "elsewhere.md", tmp_path / FILE)
    assert problems(tmp_path) == [
        "N01-clarify.clarified: clarifications.md is a symbolic link or not a regular file: it is not read"
    ]
    (tmp_path / FILE).unlink()
    (tmp_path / FILE).mkdir()
    assert problems(tmp_path) == [
        "N01-clarify.clarified: clarifications.md is a symbolic link or not a regular file: it is not read"
    ]


def test_a_clarifications_file_in_a_linked_folder_is_not_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    write(outside, "## Q1. a?\n**Answer:** yes\n")
    repo = tmp_path / "repo"
    (repo / ".harness").mkdir(parents=True)
    os.symlink(outside / ".harness/changes", repo / ".harness/changes")
    assert problems(repo) == [
        "N01-clarify.clarified: clarifications.md is a symbolic link or not a regular file: it is not read"
    ]


def test_an_oversized_file_is_a_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sdlc_state.clarifications as clarifications

    monkeypatch.setattr(clarifications, "MAX_CLARIFICATIONS_BYTES", 8)
    write(tmp_path, "## Q1. a?\n**Answer:** yes\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md is over 8 bytes: it is not read"]


def test_a_file_where_a_folder_should_be_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / ".harness/changes").mkdir(parents=True)
    (tmp_path / CHG).write_text("not a folder\n")
    assert problems(tmp_path) == ["N01-clarify.clarified: clarifications.md cannot be read (Not a directory)"]
