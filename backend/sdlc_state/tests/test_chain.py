"""Chain stamp and the chain artifacts' upstream hashes (REQ-GOV-010; carried SDD 02 §13).

Ported from sdlc-harness `21adf8c` `packages/cli/test/chain.test.ts` 60-321, 560 (the chain half: a changed plan file
makes conformance.md stale; the freeze half is `test_freeze.py`'s) and 696-770. `chain stamp` is the `chain_stamp`
library function (the orchestrator's typed tool in M06; D-51 gives it no `sdlc` command), so the cases call it and
`stale_upstreams`, the check `gate verify --gate chain` runs; `test_gate_verify.py` runs that check through gate verify.
Messages drop upstream's `harness chain stamp` and `harness intent new` hints (D-51). Beyond upstream: an upstream over
MAX_FILE_BYTES is reported, never read whole. The provider-repository cases (418-671) are M16's; see the ledger.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_core.load import parse_yaml
from sdlc_core.schemas import validate_schema
from sdlc_state.chain import chain_stage, chain_stamp, stale_upstreams
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from test_plan_claim import CATALOGUE

pytestmark = pytest.mark.usefixtures("no_actor")

CHANGE = "CHG-0001"
SPEC = f"docs/specs/{CHANGE}"
AUTHOR: dict[str, Any] = {"agent": "orchestrator", "run_id": "o1"}
ZEROS = '"' + "0" * 64 + '"'  # quoted: unquoted zeros are a YAML number


def front(text: str) -> Any:
    """The first frontmatter block, closed by a --- line of its own (an indented --- is a value)."""
    m = re.match(r"^﻿?---[ \t]*\r?\n([\s\S]*?)\r?\n---\r?\n", text)
    return parse_yaml(m[1] if m else "")


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def stamp(repo: Path, file: str, *, cwd: Path | None = None, **who: Any) -> dict[str, Any]:
    return chain_stamp(repo, None, cwd or repo, file, catalogue=CATALOGUE, **(who or AUTHOR))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A change with its requirements.md and sdd.md committed (upstream's `change()`)."""
    repo, _ = onboarded(tmp_path, remote=False)
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)
    plan_create(repo, PlanCreateOptions(title="X"), catalogue=CATALOGUE)
    put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n- AC-1: lists\n")
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    commit(repo, "docs(spec): draft")
    return repo


# chain.test.ts:60
def test_writes_schema_valid_chain_metadata_with_the_tables_upstreams_keeping_the_body_and_other_keys(
    repo: Path,
) -> None:
    put(
        repo,
        f"{SPEC}/intent.md",
        '---\nstage: intent\nchangeId: null\nauthors:\n  - login: "@o"\nupstream: []\n---\n\n# Intent\n',
    )
    put(
        repo,
        f"{SPEC}/requirements.md",
        "---\ntitle: Statements\ndependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: contracts/p.yaml }\n"
        "---\n\n## REQ-STM-001 List\n- AC-1: lists\n",
    )
    out = stamp(repo, f"{SPEC}/requirements.md")
    assert out["stage"] == "requirements"
    req = read(repo, f"{SPEC}/requirements.md")
    f = front(req)
    assert validate_schema("artifact-frontmatter", f).issues == []
    assert f["stage"] == "requirements" and f["changeId"] == CHANGE and f["title"] == "Statements"
    assert f["dependsOn"] == [{"changeId": "CHG-0042", "repo": "payments-api", "path": "contracts/p.yaml"}]
    assert [{k: a[k] for k in ("changeId", "agent", "agentRunId")} for a in f["authors"]] == [
        {"changeId": CHANGE, "agent": "orchestrator", "agentRunId": "o1"}
    ]
    assert [u["path"] for u in f["upstream"]] == [f"{SPEC}/intent.md"]
    assert "\n## REQ-STM-001 List\n- AC-1: lists\n" in req

    stamp(repo, f"{SPEC}/sdd.md", author=["@arch"])
    sdd = front(read(repo, f"{SPEC}/sdd.md"))
    assert sdd["stage"] == "sdd" and sdd["authors"] == [{"login": "@arch"}]
    assert [u["path"] for u in sdd["upstream"]] == [f"{SPEC}/requirements.md"]
    assert "# SDD\n" in read(repo, f"{SPEC}/sdd.md")


# chain.test.ts:96
def test_stamps_plan_files_with_requirements_md_and_sdd_md_as_upstream(repo: Path) -> None:
    put(repo, f"{SPEC}/plan/N06-build-web.md", "## Files\n\n- `web/a.ts`\n")
    stamp(repo, f"{SPEC}/plan/N06-build-web.md")
    f = front(read(repo, f"{SPEC}/plan/N06-build-web.md"))
    assert f["stage"] == "plan-node"
    assert [u["path"] for u in f["upstream"]] == [f"{SPEC}/requirements.md", f"{SPEC}/sdd.md"]


# chain.test.ts:108
@pytest.mark.parametrize(
    ("file", "why"),
    [
        (f"{SPEC}/intent.md", "intent.md is stamped when its intent is written, not by chain stamp"),
        (f"{SPEC}/conformance.md", "conformance.md is stamped by conformance build, not by chain stamp"),
        ("README.md", "README.md is not a chain artifact of CHG-0001"),
    ],
)
def test_refuses_files_it_must_not_stamp(repo: Path, file: str, why: str) -> None:
    with pytest.raises(RefusedError, match=re.escape(why)):
        stamp(repo, file)


# chain.test.ts:108 (the authors half)
def test_refuses_a_stamp_without_authors(repo: Path) -> None:
    with pytest.raises(UsageError, match="chain stamp needs its authors"):
        chain_stamp(repo, None, repo, f"{SPEC}/sdd.md", catalogue=CATALOGUE)


# chain.test.ts:126
def test_refuses_a_file_whose_frontmatter_is_not_valid_yaml_and_leaves_it_untouched(repo: Path) -> None:
    broken = "---\ntitle: [unclosed\n---\n\n## REQ-STM-001 List\n"
    put(repo, f"{SPEC}/requirements.md", broken)
    with pytest.raises(RefusedError, match=re.escape("requirements.md has invalid frontmatter")):
        stamp(repo, f"{SPEC}/requirements.md")
    assert read(repo, f"{SPEC}/requirements.md") == broken


# chain.test.ts:136
def test_keeps_exactly_one_frontmatter_block_reads_crlf_files_and_stamps_requirements_without_an_intent(
    repo: Path,
) -> None:
    (repo / SPEC / "requirements.md").write_bytes(b"---\r\ntitle: Statements\r\n---\r\n\r\n## REQ-STM-001 List\r\n")
    stamp(repo, f"{SPEC}/requirements.md")
    stamp(repo, f"{SPEC}/requirements.md", author=["@po"])
    text = (repo / SPEC / "requirements.md").read_bytes().decode()
    assert len(re.findall(r"^---\r?$", text, re.MULTILINE)) == 2
    f = front(text)
    assert f["title"] == "Statements" and f["upstream"] == [] and f["authors"] == [{"login": "@po"}]
    assert "## REQ-STM-001 List\r\n" in text  # the body keeps its line endings


# chain.test.ts:155
def test_closes_frontmatter_only_at_a_line_of_its_own_and_stamps_through_a_symlinked_cwd(
    repo: Path, tmp_path: Path
) -> None:
    put(
        repo,
        f"{SPEC}/requirements.md",
        "---\ntitle: |\n  Payments\n  ---\ndependsOn:\n  - changeId: CHG-0042\n    repo: payments-api\n"
        "    path: contracts/v2 ---\n---\n\n# R\n",
    )
    link = tmp_path / "link"
    link.symlink_to(repo)
    stamp(repo, f"{SPEC}/requirements.md", cwd=link)
    text = read(repo, f"{SPEC}/requirements.md")
    f = front(text)
    assert f["title"] == "Payments\n---\n"
    assert f["dependsOn"] == [{"changeId": "CHG-0042", "repo": "payments-api", "path": "contracts/v2 ---"}]
    assert text.endswith("\n---\n\n# R\n")


# chain.test.ts:175
@pytest.mark.parametrize("opener", ["﻿---\n", "---  \n"])
def test_reads_frontmatter_after_a_byte_order_mark_or_with_a_padded_opener(repo: Path, opener: str) -> None:
    put(repo, f"{SPEC}/requirements.md", f"{opener}title: Statements\n---\n\n# R\n")
    stamp(repo, f"{SPEC}/requirements.md")
    text = read(repo, f"{SPEC}/requirements.md")
    f = front(text)
    assert f["title"] == "Statements" and f["stage"] == "requirements"
    assert len(re.findall(r"^﻿?---[ \t]*$", text, re.MULTILINE)) == 2


# chain.test.ts:187
def test_refuses_an_sdd_whose_requirements_is_missing_a_plan_file_not_a_nodes_and_a_symlink(
    repo: Path, tmp_path: Path
) -> None:
    git(repo, "rm", "-q", f"{SPEC}/requirements.md")
    with pytest.raises(RefusedError, match=re.escape("requirements.md is missing")):
        stamp(repo, f"{SPEC}/sdd.md")

    put(repo, f"{SPEC}/plan/README.md", "# Notes\n")
    with pytest.raises(RefusedError, match=re.escape("plan/README.md is not a chain artifact")):
        stamp(repo, f"{SPEC}/plan/README.md")

    outside = tmp_path / "outside" / "x.md"
    (repo / SPEC / "plan" / "N06-build-web.md").symlink_to(outside)
    with pytest.raises(RefusedError, match="is a symbolic link"):
        stamp(repo, f"{SPEC}/plan/N06-build-web.md")
    assert not outside.exists()


# chain.test.ts:210
def test_an_artifact_is_stale_when_its_upstream_changed_after_the_stamp_and_current_after_a_re_stamp(
    repo: Path,
) -> None:
    stamp(repo, f"{SPEC}/sdd.md")
    put(repo, f"{SPEC}/plan.md", "# Plan\n")
    stamp(repo, f"{SPEC}/plan.md")
    commit(repo, "docs: stamped")
    assert stale_upstreams(repo, CHANGE) == []
    put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n- AC-1: lists everything\n")
    commit(repo, "docs: requirements changed")
    problems = stale_upstreams(repo, CHANGE)
    assert any(
        re.fullmatch(
            rf"{SPEC}/sdd.md names {SPEC}/requirements.md at [0-9a-f]{{12}}, which has changed: re-stamp it", p
        )
        for p in problems
    ), problems
    assert any(p.startswith(f"{SPEC}/plan.md names {SPEC}/requirements.md") for p in problems), problems
    stamp(repo, f"{SPEC}/sdd.md")
    stamp(repo, f"{SPEC}/plan.md")
    commit(repo, "docs: re-stamped")
    assert stale_upstreams(repo, CHANGE) == []


# chain.test.ts:238
def test_reports_invalid_frontmatter_an_invalid_upstream_list_and_upstreams_outside_or_not_files(repo: Path) -> None:
    put(repo, f"{SPEC}/sdd.md", "---\nstage: sdd\nupstream: [unclosed\n---\n\n# SDD\n")
    put(repo, f"{SPEC}/plan.md", "---\nstage: plan\nupstream:\n  - path: x.md\n---\n\n# Plan\n")
    put(
        repo,
        f"{SPEC}/plan/N06-build-web.md",
        f"---\nupstream:\n  - {{ path: ../outside.md, sha256: {'a' * 64} }}\n  - {{ path: docs, sha256: {'b' * 64} }}\n"
        "---\n\n# N06\n",
    )
    commit(repo, "docs: broken chain metadata")
    problems = stale_upstreams(repo, CHANGE)
    assert f"{SPEC}/sdd.md has invalid frontmatter" in problems
    assert any(p.startswith(f"{SPEC}/plan.md has an invalid upstream list") for p in problems)
    assert f"{SPEC}/plan/N06-build-web.md names ../outside.md, which is outside the repository" in problems
    assert f"{SPEC}/plan/N06-build-web.md names docs, which is not a file" in problems


# chain.test.ts:268
def test_reads_an_upstream_list_after_an_indented_rule_and_never_follows_a_symlinked_upstream(
    repo: Path, tmp_path: Path
) -> None:
    put(
        repo,
        f"{SPEC}/sdd.md",
        f"---\nnotes: |\n  ---\nupstream:\n  - {{ path: {SPEC}/requirements.md, sha256: {ZEROS} }}\n---\n\n# SDD\n",
    )
    secret = tmp_path / "outside" / "secret.md"
    secret.parent.mkdir()
    secret.write_text("secret")
    (repo / "docs" / "link.md").symlink_to(secret)
    put(repo, f"{SPEC}/plan.md", f"---\nupstream:\n  - {{ path: docs/link.md, sha256: {ZEROS} }}\n---\n\n# Plan\n")
    commit(repo, "docs: tricky chain metadata")
    problems = stale_upstreams(repo, CHANGE)
    assert f"{SPEC}/sdd.md names {SPEC}/requirements.md at 000000000000, which has changed: re-stamp it" in problems
    assert f"{SPEC}/plan.md names docs/link.md, which is a symbolic link" in problems


# chain.test.ts:298
def test_an_upstream_through_a_symlinked_folder_is_outside_and_a_dotted_name_is_in_the_repository(
    repo: Path, tmp_path: Path
) -> None:
    away = tmp_path / "away"
    away.mkdir()
    (away / "file.md").write_text("secret")
    (repo / "docs" / "ext").symlink_to(away)
    put(
        repo,
        f"{SPEC}/plan.md",
        f"---\nupstream:\n  - {{ path: docs/ext/file.md, sha256: {ZEROS} }}\n"
        f"  - {{ path: ..notes/x.md, sha256: {ZEROS} }}\n---\n\n# Plan\n",
    )
    commit(repo, "docs: upstreams through a link and a dotted name")
    problems = stale_upstreams(repo, CHANGE)
    assert f"{SPEC}/plan.md names docs/ext/file.md, which is outside the repository" in problems
    assert f"{SPEC}/plan.md names ..notes/x.md at 000000000000, which is missing" in problems


# beyond upstream (critic review, PR 5a): a folder link inside the repository is not followed either
def test_an_upstream_through_a_folder_link_inside_the_repository_is_not_read(repo: Path) -> None:
    (repo / "docs" / "inside").symlink_to(repo / "docs" / "specs")
    put(
        repo,
        f"{SPEC}/plan.md",
        f"---\nupstream:\n  - {{ path: docs/inside/{CHANGE}/requirements.md, sha256: {ZEROS} }}\n---\n\n# Plan\n",
    )
    commit(repo, "docs: an upstream through a folder link inside the repository")
    problems = stale_upstreams(repo, CHANGE)
    assert f"{SPEC}/plan.md names docs/inside/{CHANGE}/requirements.md, which is reached through a symbolic link" in (
        problems
    ), problems


# chain.test.ts:321
def test_names_an_upstream_that_is_gone(repo: Path) -> None:
    stamp(repo, f"{SPEC}/sdd.md")
    git(repo, "rm", "-q", f"{SPEC}/requirements.md")
    commit(repo, "docs: requirements removed")
    problems = stale_upstreams(repo, CHANGE)
    assert any(
        re.fullmatch(rf"{SPEC}/sdd.md names {SPEC}/requirements.md at [0-9a-f]{{12}}, which is missing", p)
        for p in problems
    ), problems


# chain.test.ts:560 (the chain half)
def test_a_changed_plan_file_makes_conformance_md_stale(repo: Path) -> None:
    node = "## Files\n\n- `web/a.ts`\n"
    put(repo, f"{SPEC}/plan/N06-build-web.md", node)
    sha = hashlib.sha256(node.encode()).hexdigest()
    put(
        repo,
        f"{SPEC}/conformance.md",
        f"---\nstage: conformance\nupstream:\n  - {{ path: {SPEC}/plan/N06-build-web.md, sha256: {sha} }}\n---\n\n"
        "# Conformance\n",
    )
    commit(repo, "docs: plan and register")
    assert stale_upstreams(repo, CHANGE) == []
    put(repo, f"{SPEC}/plan/N06-build-web.md", "## Files\n\n- `web/b.ts`\n")
    commit(repo, "docs: the plan file changed")
    problems = stale_upstreams(repo, CHANGE)
    assert any(
        re.fullmatch(
            rf"{SPEC}/conformance.md names {SPEC}/plan/N06-build-web.md at [0-9a-f]{{12}}, which has changed: "
            "re-stamp it",
            p,
        )
        for p in problems
    ), problems


# chain.test.ts:696
@pytest.mark.parametrize(
    ("path", "stage"),
    [
        (f"{SPEC}/intent.md", "intent"),
        (f"{SPEC}/requirements.md", "requirements"),
        (f"{SPEC}/sdd.md", "sdd"),
        (f"{SPEC}/plan.md", "plan"),
        (f"{SPEC}/plan/N06-build-web.md", "plan-node"),
        (f"{SPEC}/conformance.md", "conformance"),
        ("docs/architecture/solution.md", "solution-architecture"),
        (f"{SPEC}/design/ux/ux-design.md", None),
        (f"{SPEC}/design/architecture/overview.md", None),
        (f"{SPEC}/adr/0001-react.md", None),
        (f"{SPEC}/contracts/api.md", None),
        (f"{SPEC}/plan/README.md", None),
        (f"{SPEC}/plan/sub/N06-build-web.md", None),
        (f"{SPEC}/notes.md", None),
        ("docs/specs/CHG-0002/sdd.md", None),
        ("README.md", None),
    ],
)
def test_the_chain_artifacts_are_the_tables_rows_of_the_change_and_nothing_else(path: str, stage: str | None) -> None:
    assert chain_stage(CHANGE, path) == stage


# chain.test.ts:720
def test_ignores_upstream_keys_outside_the_chain_artifacts(repo: Path) -> None:
    put(
        repo,
        f"{SPEC}/design/ux/ux-design.md",
        f"---\nstage: design-ux\nchangeId: {CHANGE}\nupstream:\n  - {SPEC}/requirements.md\n  - {SPEC}/sdd.md\n---\n\n"
        "# UX design\n",
    )
    put(repo, f"{SPEC}/design/ux/tokens.json", '{"color":{}}\n')
    put(
        repo,
        f"{SPEC}/design/architecture/overview.md",
        f"---\nupstream:\n  - {{ path: {SPEC}/requirements.md, sha256: {ZEROS} }}\n---\n\n# Views\n",
    )
    put(repo, f"{SPEC}/adr/0001-react.md", "---\nupstream: [unclosed\n---\n\n# ADR\n")
    notes = f"---\nupstream:\n  - {{ path: missing.md, sha256: {ZEROS} }}\n---\n\n# Notes\n"
    put(repo, f"{SPEC}/plan/README.md", notes)
    stamp(repo, f"{SPEC}/sdd.md")
    commit(repo, "docs(design): design outputs")
    assert stale_upstreams(repo, CHANGE) == []
    # a chain artifact is still checked
    put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n- AC-1: lists everything\n")
    commit(repo, "docs: requirements changed")
    problems = stale_upstreams(repo, CHANGE)
    assert len(problems) == 1 and problems[0].startswith(f"{SPEC}/sdd.md names {SPEC}/requirements.md at"), problems


# chain.test.ts:755
def test_reports_a_chain_artifact_or_the_plan_folder_that_is_a_symbolic_link_never_following_it(
    repo: Path, tmp_path: Path
) -> None:
    away = tmp_path / "away"
    (away / "plan").mkdir(parents=True)
    (away / "plan.md").write_text("# Plan\n")
    (repo / SPEC / "plan.md").symlink_to(away / "plan.md")
    (repo / SPEC / "plan").symlink_to(away / "plan")
    commit(repo, "docs: linked plan")
    assert stale_upstreams(repo, CHANGE) == [
        f"{SPEC}/plan is a symbolic link: chain artifacts are regular files",
        f"{SPEC}/plan.md is a symbolic link: chain artifacts are regular files",
    ]


# chain.test.ts:770
def test_chain_stamp_refuses_a_design_file_as_not_a_chain_artifact(repo: Path) -> None:
    put(repo, f"{SPEC}/design/ux/ux-design.md", "# UX design\n")
    with pytest.raises(RefusedError, match=re.escape("design/ux/ux-design.md is not a chain artifact of CHG-0001")):
        stamp(repo, f"{SPEC}/design/ux/ux-design.md")
    assert read(repo, f"{SPEC}/design/ux/ux-design.md") == "# UX design\n"


# Beyond upstream: an upstream too large to hash is reported, never read whole.
def test_reports_an_upstream_over_the_size_limit(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sdlc_state.chain as chain

    put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n" + "x" * 4000 + "\n")
    stamp(repo, f"{SPEC}/sdd.md")
    monkeypatch.setattr(chain, "MAX_FILE_BYTES", 2000)
    assert stale_upstreams(repo, CHANGE) == [
        f"{SPEC}/requirements.md is over 2000 bytes",
        f"{SPEC}/sdd.md names {SPEC}/requirements.md, which is over 2000 bytes",
    ]


def test_a_frozen_file_is_never_stamped_in_place(repo: Path) -> None:
    """chainStamp's D-45 refusal: a file the freeze record lists is stamped in its re-freeze draft."""
    record = f".harness/changes/{CHANGE}/spec-freeze.json"
    sha = hashlib.sha256((repo / SPEC / "requirements.md").read_bytes()).hexdigest()
    put(
        repo,
        record,
        json.dumps(
            {
                "schemaVersion": 1,
                "changeId": CHANGE,
                "files": {f"{SPEC}/requirements.md": sha},
                "requestedBy": "@dev",
                "approvedBy": "@po",
                "approvedAt": "2026-12-16T10:00:00.000Z",
            }
        ),
    )
    plan_json = repo / f".harness/changes/{CHANGE}/plan.json"
    plan_json.write_text(plan_json.read_text().replace('"specFreeze": null', f'"specFreeze": "{record}"'))
    with pytest.raises(
        RefusedError,
        match=re.escape(
            f"{SPEC}/requirements.md is frozen in CHG-0001's spec: stamp its re-freeze draft instead, "
            f"docs/proposals/{CHANGE}/supersede-1/requirements.md"
        ),
    ):
        stamp(repo, f"{SPEC}/requirements.md")
    os.remove(repo / record)
    with pytest.raises(RefusedError, match=r"cannot be read, so .*requirements\.md may be frozen: restore it first"):
        stamp(repo, f"{SPEC}/requirements.md")
