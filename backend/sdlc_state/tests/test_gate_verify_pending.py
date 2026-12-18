"""gate verify's note on a gate that a node still needs a verdict for (carried DEV-283, DEV-293; REQ-GOV-005,
REQ-GOV-008; carried SDD 02 §5, §7).

Ported from sdlc-harness `21adf8c` `packages/cli/test/gate-verify-pending.test.ts` 69, 87, 107, 119, 141, 158 and 219,
at the library level: `gate_verify` returns the failures and `pending_gate_notes` the note. The `sdlc gate verify`
command, which prints `gate verify: ok (<note>)` and the `--json` `notes`, is PR 8's. Upstream's hint "with harness
gate record --node <n> --gate <g>" names an agent operation, a typed tool from M06 (D-51), and is dropped; a person's
approval names the change PR in place of "recorded with harness gate record … --human --pr <n> (the PR harness plan
status lists)".
126 (the verdicts a two-level node worktree reads) comes with node worktrees, the worker's (M07). 238's reader is
`test_clarifications.py`'s.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import put
from sdlc_state.gate_verify import gate_verify, pending_gate_notes
from test_gate_verify import frozen
from test_plan_claim import CATALOGUE, edit
from test_refreeze_draft import phase_0_2_verdicts

pytestmark = pytest.mark.usefixtures("no_actor")
FILE = ".harness/changes/CHG-0001/clarifications.md"
HOW = "N01-clarify needs one before plan complete: orchestrator records it"


def notes(repo: Path, gate: str) -> list[str]:
    return pending_gate_notes(repo, None, gate, catalogue=CATALOGUE)


def verify(repo: Path, gate: str) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate=gate)


def docs_node(
    repo: Path,
    node_id: str,
    *,
    claimed: bool = False,
    gates: tuple[str, ...] = ("critic-verdict", "docs-valid"),
    status: str | None = None,
) -> None:
    """A phase 8 docs node, as a plan with the documenter carries it; `claimed` gives it a live claim."""
    lease = (datetime.now(UTC) + timedelta(hours=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    node: dict[str, Any] = {
        "id": node_id,
        "kind": "agent",
        "agent": "okf-documenter",
        "phase": "8",
        "description": "docs",
        "inputs": [],
        "outputs": ["docs/knowledge/"],
        "dependsOn": [],
        "gates": list(gates),
        "status": status or ("running" if claimed else "pending"),
        **({"claim": {"runId": "run-docs", "executor": "claude-code", "leaseUntil": lease}} if claimed else {}),
        "executor": "any",
        "isolation": "none",
        "attempts": 0,
        "maxAttempts": 3,
    }
    edit(repo, lambda p: p["nodes"].append(node), "chore(harness): docs node (fixture)")


# gate-verify-pending.test.ts 69
def test_a_claimed_node_with_no_verdict_passes_with_the_note(change: Callable[..., Path]) -> None:
    repo = change()
    docs_node(repo, "N14-docs", claimed=True)
    assert verify(repo, "docs-valid") == []
    assert notes(repo, "docs-valid") == [
        "docs-valid: no verdict recorded yet — N14-docs needs one before plan complete: okf-documenter records it"
    ]


# gate-verify-pending.test.ts 87
def test_a_pending_node_too_a_review_is_its_reviewers_a_persons_gate_is_an_approval(
    change: Callable[..., Path],
) -> None:
    repo = change()
    assert notes(repo, "clarified") == [f"clarified: no verdict recorded yet — {HOW}"]
    [human] = notes(repo, "spec-freeze-approval")
    assert re.fullmatch(
        r"spec-freeze-approval: no verdict recorded yet — N\d+-[a-z-]+ needs one before it completes: a person's "
        r"approval on the change PR",
        human,
    ), human
    [review] = notes(repo, "critic-verdict")
    assert re.match(
        r"critic-verdict: no verdict recorded yet — \d+ nodes need one before plan complete: N\d+-[a-z-]+ \(its "
        r"reviewer records it\)",
        review,
    ), review


# gate-verify-pending.test.ts 107
def test_names_at_most_five_nodes_and_counts_the_rest(change: Callable[..., Path]) -> None:
    repo = change()
    for i in range(8):
        docs_node(repo, f"N{20 + i}-docs", gates=("docs-valid",))
    [note] = notes(repo, "docs-valid")
    assert note.startswith("docs-valid: no verdict recorded yet — 8 nodes need one before plan complete: "), note
    assert note.count("okf-documenter records it") == 5
    assert note.endswith("; and 3 more")


# gate-verify-pending.test.ts 119
def test_a_node_awaiting_its_merge_passed_its_gates_and_is_not_named(change: Callable[..., Path]) -> None:
    repo = change()
    docs_node(repo, "N14-docs", status="awaiting-merge", gates=("docs-valid",))
    assert notes(repo, "docs-valid") == []
    assert verify(repo, "docs-valid") == []


# gate-verify-pending.test.ts 141
def test_a_recorded_verdict_or_a_check_no_node_carries_has_no_note(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    phase_0_2_verdicts(repo)  # upstream's throughFreeze records them
    assert notes(repo, "chain") == []
    for gate in ("clarified", "spec-freeze-approval"):
        assert verify(repo, gate) == []
        assert notes(repo, gate) == []


# gate-verify-pending.test.ts 158 (carried DEV-293): the open questions, counted and named, as gate record reads them
def test_clarified_the_note_counts_and_names_the_open_questions(change: Callable[..., Path]) -> None:
    repo = change()
    assert notes(repo, "clarified") == [f"clarified: no verdict recorded yet — {HOW}"]
    put(
        repo,
        FILE,
        "\n".join(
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
        ),
    )
    assert verify(repo, "clarified") == []
    assert notes(repo, "clarified") == [
        f"clarified: no verdict recorded yet; 3 questions open in {FILE} (Q1, Q3, Q5) — {HOW}"
    ]
    put(repo, FILE, "# Clarifications\n\n## Q1. Which accounts?\n\n**Answer:**\n")
    assert notes(repo, "clarified") == [f"clarified: no verdict recorded yet; 1 question open in {FILE} (Q1) — {HOW}"]
    put(repo, FILE, "# Clarifications\n\n## Q1. Which accounts?\n\n**Answer:** all\n")
    assert notes(repo, "clarified") == [f"clarified: no verdict recorded yet — {HOW}"]


# gate-verify-pending.test.ts 219
def test_clarified_more_than_five_open_questions_five_named_the_rest_counted(change: Callable[..., Path]) -> None:
    repo = change()
    n = 2000
    put(repo, FILE, "# Clarifications\n\n" + "\n".join(f"## Q{i + 1}. q{i + 1}?\n\n**Answer:**\n" for i in range(n)))
    [note] = notes(repo, "clarified")
    assert f"{n} questions open in {FILE} (Q1, Q2, Q3, Q4, Q5 and {n - 5} more) — N01-clarify" in note


# not upstream's (CLAUDE.md rule 21): a clarifications file that is a link is not read for the note
def test_clarified_a_linked_clarifications_file_is_not_read_for_the_note(change: Callable[..., Path]) -> None:
    repo = change()
    outside = repo.parent / "elsewhere.md"
    outside.write_text("# Clarifications\n\n## Q1. Which accounts?\n\n**Answer:**\n", encoding="utf-8")
    (repo / FILE).parent.mkdir(parents=True, exist_ok=True)
    (repo / FILE).symlink_to(outside)
    assert notes(repo, "clarified") == [f"clarified: no verdict recorded yet — {HOW}"]
