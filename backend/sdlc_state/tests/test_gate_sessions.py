"""gate record takes a review's run, squad session and authors from the agent-session hook's records (carried M05e,
DEV-172, owner decision 115; carried SDD 02 §5, SDD 10 §9.2; REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/test/gates-run.test.ts`, `run-integrity.test.ts` (401 to 473, 608,
617) and `review-authors.test.ts`, each case citing its upstream line. The records are written by the tests in the
hook's own shape (`gate_hooks`): nothing in this repository writes them until the runtime's hooks (M06). Upstream's
review-authors cases ran the shipped hook in Claude Code worktrees; here a run's commits are made on a branch of the
checkout and its HEAD moves recorded as the hook records them. Not here, each with where it goes:

- gates-run.test.ts:116 and 135 (a `worktree-agent-*` branch's change from HARNESS_CHANGE_ID, the shipped hook's own
  record): the runtime's hooks and the change a worktree's run binds (M06);
- gates-run.test.ts:216's finding of the change from a node branch (`<branch>--n2`): a node's worktree, the worker's
  (M07); the record read from the main checkout is ported, with the change named;
- worktree-sessions.test.ts's DEV-202 runs (change `none` in a linked worktree): not carried (an upstream legacy).
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import (
    AUTHOR,
    CATALOGUE,
    CHANGE,
    CHG,
    SESSIONS,
    SQS_A,
    SQS_B,
    agent_node,
    call,
    committed,
    drafted,
    named,
    record,
    replan,
    review,
    session,
    started,
    tool,
    verdict,
)
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_record import RecordOptions, gate_record

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

NODE = "N02-requirements"
GATE = "critic-verdict"


@pytest.fixture(autouse=True)
def no_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)
    yield


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return drafted(tmp_path)


def critic(**session: str) -> dict[str, Any]:
    return review(reviewer={"kind": "agent", "id": "critic", "session": {"agent": "critic", **session}})


def unhooked(repo: Path, v: Any, node: str = NODE, gate: str = GATE) -> Any:
    return record(repo, node, gate, v, hook=False)


# gates-run.test.ts:85
def test_fills_the_agent_run_id_from_the_run_that_called_it(repo: Path) -> None:
    call(repo, NODE, GATE, "critic")
    unhooked(repo, critic())
    assert verdict(repo, NODE)["reviewer"]["session"]["agentRunId"] == "run-7"


# gates-run.test.ts:93
def test_refuses_a_run_id_that_is_not_the_calling_runs(repo: Path) -> None:
    call(repo, NODE, GATE, "critic")
    with pytest.raises(RefusedError, match=r"c1 is not the run that called gate record \(run-7\)"):
        unhooked(repo, critic(agentRunId="c1"))


# gates-run.test.ts:101
@pytest.mark.parametrize("seconds", [-3 * 60, 60])
def test_ignores_a_stale_or_future_record_and_refuses_the_review(repo: Path, seconds: int) -> None:
    from gate_hooks import now

    call(repo, NODE, GATE, "critic", at=now(seconds))
    for v in (critic(), critic(agentRunId="c1")):
        with pytest.raises(UsageError, match="no record of the calling agent run"):
            unhooked(repo, v)


# gates-run.test.ts:168
def test_an_attestation_is_bound_to_the_calling_runs_agent_too(repo: Path) -> None:
    call(repo, "N01-clarify", "clarified", "critic")
    with pytest.raises(RefusedError, match="critic called gate record, not orchestrator"):
        unhooked(repo, tool("orchestrator"), "N01-clarify", "clarified")


# gates-run.test.ts:191
def test_refuses_when_the_record_of_this_call_names_another_agent(repo: Path) -> None:
    call(repo, NODE, GATE, "requirements-analyst")
    with pytest.raises(RefusedError, match="requirements-analyst called gate record, not critic"):
        unhooked(repo, critic(agentRunId="c1"))


# gates-run.test.ts:199
def test_refuses_two_runs_of_the_agent_recording_the_same_gate_at_once(repo: Path) -> None:
    call(repo, NODE, GATE, "critic", "run-7")
    call(repo, NODE, GATE, "critic", "run-8")
    with pytest.raises(
        RefusedError, match=r"two runs of critic \(run-7, run-8\) record N02-requirements.critic-verdict"
    ):
        unhooked(repo, critic())


# gates-run.test.ts:208
def test_uses_a_record_once(repo: Path) -> None:
    call(repo, NODE, GATE, "critic")
    unhooked(repo, critic())
    with pytest.raises(UsageError, match="no record of the calling agent run"):
        unhooked(repo, critic())


# gates-run.test.ts:216 (the record in the main checkout; the change named)
def test_reads_the_record_in_the_main_checkout_from_a_linked_worktree(repo: Path) -> None:
    branch = git(repo, "branch", "--show-current")
    wt = repo.parent / "wt"
    git(repo, "worktree", "add", "-q", "-b", f"{branch}--n2", str(wt))
    call(repo, NODE, GATE, "critic")  # the hook writes in the main checkout
    gate_record(
        wt, "CHG-0001", RecordOptions(NODE, GATE, json.dumps(critic())), catalogue=CATALOGUE, github=FakeGitHub()
    )
    assert verdict(wt, NODE)["reviewer"]["session"]["agentRunId"] == "run-7"
    assert not (repo / ".harness/tmp/sessions/gate-record/CHG-0001/run-7.json").exists()


HARNESS_DOCS = "harness docs validate"
WANT = (
    'reviewer.id is "{id}", but {agent} called gate record: set reviewer.id to "{agent}" (the recording agent, for '
    "kind: tool too)"
)


# gates-run.test.ts:248
def test_an_attestation_on_the_nodes_own_agents_node_names_reviewer_id(repo: Path) -> None:
    call(repo, "N01-clarify", "clarified", "orchestrator")
    with pytest.raises(RefusedError) as refused:
        unhooked(repo, tool(HARNESS_DOCS), "N01-clarify", "clarified")
    assert str(refused.value) == WANT.format(id=HARNESS_DOCS, agent="orchestrator")


# gates-run.test.ts:259
def test_a_hostile_reviewer_id_is_quoted_and_cut_short(repo: Path) -> None:
    call(repo, "N01-clarify", "clarified", "orchestrator")
    with pytest.raises(RefusedError) as refused:
        unhooked(repo, tool(f"x\n{'y' * 5000}"), "N01-clarify", "clarified")
    assert re.match(r'reviewer\.id is "x\\ny{10,}…", but orchestrator called', str(refused.value))
    assert len(str(refused.value)) < 1000


# gates-run.test.ts:268
def test_another_agent_than_the_nodes_keeps_the_agent_refusal(repo: Path) -> None:
    call(repo, "N01-clarify", "clarified", "critic")
    with pytest.raises(RefusedError, match=f'critic called gate record, not "{HARNESS_DOCS}"') as refused:
        unhooked(repo, tool(HARNESS_DOCS), "N01-clarify", "clarified")
    assert "set reviewer.id" not in str(refused.value)


# gates-run.test.ts:277
def test_the_owners_case_okf_documenter_on_its_docs_node_once_or_in_two_runs(repo: Path) -> None:
    docs = agent_node("N14-docs", "okf-documenter", "8", ["critic-verdict", "docs-valid"], outputs=["docs/knowledge/"])
    replan(repo, lambda p: p["nodes"].append(docs))
    for run in ("run-1", "run-2"):  # a retry within two minutes leaves the first run's record too
        call(repo, "N14-docs", "docs-valid", "okf-documenter", run)
        with pytest.raises(RefusedError) as refused:
            unhooked(repo, tool(HARNESS_DOCS), "N14-docs", "docs-valid")
        assert str(refused.value) == WANT.format(id=HARNESS_DOCS, agent="okf-documenter")


# gates-run.test.ts:336
def test_a_tool_verdict_on_a_gate_the_nodes_agent_does_not_attest_keeps_the_agent_refusal(repo: Path) -> None:
    call(repo, NODE, GATE, "requirements-analyst")
    with pytest.raises(RefusedError, match=r"requirements-analyst called gate record, not critic \(") as refused:
        unhooked(repo, tool("critic"))
    assert "set reviewer.id" not in str(refused.value)


# gates-run.test.ts:349
def test_the_agent_refusal_quotes_and_cuts_a_hostile_reviewer_id_too(repo: Path) -> None:
    call(repo, "N01-clarify", "clarified", "critic")
    with pytest.raises(RefusedError) as refused:
        unhooked(repo, tool(f"x\n{'y' * 5000}"), "N01-clarify", "clarified")
    assert re.match(r'critic called gate record, not "x\\ny{10,}…"', str(refused.value))
    assert len(str(refused.value)) < 1000


# gates-run.test.ts:358
def test_a_review_by_the_reviewed_nodes_own_agent_keeps_the_agent_refusal(repo: Path) -> None:
    call(repo, NODE, GATE, "requirements-analyst")
    with pytest.raises(RefusedError, match="requirements-analyst called gate record, not critic") as refused:
        unhooked(repo, critic(agentRunId="c1"))
    assert "set reviewer.id" not in str(refused.value)


# New (PR 4): a record whose agent is no string names it quoted, and a record that cannot be read names no run.
def test_a_record_naming_no_agent_is_quoted_and_an_unreadable_one_names_no_run(repo: Path) -> None:
    put(repo, ".harness/tmp/sessions/gate-record/CHG-0001/bad.json", "{ nope")
    put(repo, ".harness/tmp/sessions/gate-record/CHG-0001/list.json", "[1]")
    from gate_hooks import now

    odd = {"changeId": "CHG-0001", "node": NODE, "gate": GATE, "agent": 5, "agentRunId": "run-9", "at": now()}
    put(repo, ".harness/tmp/sessions/gate-record/CHG-0001/run-9.json", json.dumps(odd))
    with pytest.raises(RefusedError, match=r'^"5" called gate record, not critic'):
        unhooked(repo, critic())


# run-integrity.test.ts:401
def test_refuses_an_author_run_the_hooks_did_not_record_for_that_agent(repo: Path) -> None:
    session(repo, SQS_A, "requirements-analyst", "aa377598e2b225ad9")
    with pytest.raises(RefusedError) as refused:
        record(repo, NODE, GATE, review(authors=[{**AUTHOR, "agentRunId": "run-mw53b1i3"}]))
    assert (
        "author run-mw53b1i3 is not a run of requirements-analyst the hooks recorded in CHG-0001 (aa377598e2b225ad9)"
        in str(refused.value)
    )
    assert "leave authors out" in str(refused.value)


# run-integrity.test.ts:416
def test_refuses_an_author_whose_squad_session_is_not_the_one_the_hooks_recorded(repo: Path) -> None:
    session(repo, SQS_A, "requirements-analyst", "ra1")
    with pytest.raises(
        RefusedError, match=rf"author ra1's squad session .* is not the one the hooks recorded \({SQS_A}\)"
    ):
        record(repo, NODE, GATE, review(authors=[{**AUTHOR, "agentRunId": "ra1", "squadSessionId": SQS_B}]))


# run-integrity.test.ts:430
def test_takes_the_authors_from_the_hooks_records_of_the_nodes_agent_when_none_are_named(repo: Path) -> None:
    session(repo, SQS_A, "requirements-analyst", "ra1")
    session(repo, SQS_A, "requirements-analyst", "ra2")
    session(repo, SQS_A, "spec-author", "sa1")  # another node's agent: not an author of N02
    record(repo, NODE, GATE, {k: v for k, v in review().items() if k != "authors"})
    assert verdict(repo, NODE)["authors"] == [
        {"squadSessionId": SQS_A, "changeId": "CHG-0001", "agent": "requirements-analyst", "agentRunId": "ra1"},
        {"squadSessionId": SQS_A, "changeId": "CHG-0001", "agent": "requirements-analyst", "agentRunId": "ra2"},
    ]


# run-integrity.test.ts:453
def test_adds_the_recorded_runs_of_the_nodes_agent_to_the_authors_named(repo: Path) -> None:
    session(repo, SQS_A, "requirements-analyst", "ra1")
    session(repo, SQS_A, "requirements-analyst", "ra2")
    record(repo, NODE, GATE, review(authors=[{**AUTHOR, "agentRunId": "ra2"}]))
    assert [a["agentRunId"] for a in verdict(repo, NODE)["authors"]] == ["ra2", "ra1"]


# run-integrity.test.ts:466
def test_still_refuses_a_review_with_no_authors_when_the_hooks_recorded_none(repo: Path) -> None:
    with pytest.raises(UsageError, match="a review needs the authors' agent sessions: the hooks recorded no run of"):
        record(repo, NODE, GATE, {k: v for k, v in review().items() if k != "authors"})


# run-integrity.test.ts:473
def test_takes_the_reviewers_squad_session_from_the_hooks_record_of_its_run(repo: Path) -> None:
    session(repo, SQS_B, "critic", "c1")
    given = {
        "kind": "agent",
        "id": "critic",
        "session": {"agent": "critic", "agentRunId": "c1", "squadSessionId": SQS_A},
    }
    with pytest.raises(
        RefusedError,
        match=rf"reviewer\.session\.squadSessionId {SQS_A} is not the squad session the hooks recorded for c1 "
        rf"\({SQS_B}\)",
    ):
        record(repo, NODE, GATE, review(reviewer=given))
    record(repo, NODE, GATE, review())
    assert verdict(repo, NODE)["reviewer"]["session"]["squadSessionId"] == SQS_B


# run-integrity.test.ts:608
@pytest.mark.parametrize("authors", [{"agent": "requirements-analyst"}, [None], ["x"]])
def test_refuses_authors_that_are_not_a_list_of_sessions_as_invalid_usage(repo: Path, authors: object) -> None:
    with pytest.raises(UsageError, match="authors must be a list of agent sessions"):
        record(repo, NODE, GATE, review(authors=authors))


# run-integrity.test.ts:617
def test_takes_the_depends_on_nodes_agents_runs_as_authors_on_the_reviewers_own_node(repo: Path) -> None:
    def critic_node(p: dict[str, Any]) -> None:
        next(n for n in p["nodes"] if n["id"] == "N03-spec")["agent"] = "critic"

    replan(repo, critic_node)
    session(repo, SQS_A, "requirements-analyst", "ra1")
    record(repo, "N03-spec", GATE, {k: v for k, v in review().items() if k != "authors"})
    assert [f"{a['agent']}/{a['agentRunId']}" for a in verdict(repo, "N03-spec")["authors"]] == [
        "requirements-analyst/ra1"
    ]


# review-authors.test.ts: a build node of a committing agent, claimed (run r1), every other node done.
BUILD = "N08-build"
OUTPUTS = {"java-engineer": ["api/"], "react-engineer": ["web/"], "web-qa": ["web/"]}


def claimed(repo: Path, agent: str, outputs: list[str] | None = None) -> Path:
    replan(repo, lambda p: p["nodes"].append(agent_node(BUILD, agent, "4", [GATE], outputs=outputs or OUTPUTS[agent])))
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): claim {BUILD} (r1)")
    return repo


def branch(repo: Path, name: str) -> None:
    git(repo, "switch", "-q", "-c", name, "feature/CHG-0001-x")


def merge_back(repo: Path, name: str) -> None:
    git(repo, "switch", "-q", "feature/CHG-0001-x")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", name)


def by_critic(repo: Path, authors: Any = None) -> Any:
    v = {"verdict": "pass", "reviewer": {"kind": "agent", "id": "critic", "session": {"agentRunId": "acritic1"}}}
    return record(repo, BUILD, GATE, {**v, "findings": [], **({"authors": authors} if authors else {})})


def authors_of(repo: Path) -> list[str]:
    return sorted(f"{a['agent']}/{a['agentRunId']}" for a in verdict(repo, BUILD)["authors"])


def run_commits(repo: Path, agent: str, run: str, files: list[str], *, merge: bool = True) -> None:
    """A run on its own branch, its commits recorded, merged back unless `merge` is False."""
    started(repo, agent, run)
    branch(repo, f"wt-{run}")
    committed(repo, agent, run, files)
    if merge:
        merge_back(repo, f"wt-{run}")
    else:
        git(repo, "switch", "-q", "feature/CHG-0001-x")


# review-authors.test.ts:188
def test_of_two_runs_the_one_whose_commits_were_reviewed(repo: Path) -> None:
    claimed(repo, "web-qa")
    run_commits(repo, "web-qa", "aweb1", ["web/tests/list.test.tsx"])
    started(repo, "web-qa", "aweb2")  # it ran `ls web/tests`
    by_critic(repo)
    assert authors_of(repo) == ["web-qa/aweb1"]


# review-authors.test.ts:202
def test_two_agents_whose_commits_came_in_through_one_branch_both(repo: Path) -> None:
    claimed(repo, "java-engineer")
    started(repo, "java-engineer", "ajava1")
    branch(repo, "wt-ajava1")
    committed(repo, "java-engineer", "ajava1", ["api/src/main/java/Todo.java"])
    started(repo, "backend-qa", "aqa1")
    branch(repo, "wt-aqa1")
    committed(repo, "backend-qa", "aqa1", ["api/src/test/java/TodoTest.java"])
    named(repo, BUILD, "backend-qa", "aqa1")
    # java-engineer merges the QA's branch into its own and goes on: the QA's commits stay the QA's
    git(repo, "switch", "-q", "wt-ajava1")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", "wt-aqa1")
    committed(repo, "java-engineer", "ajava1", ["api/src/main/java/TodoStore.java"])
    # a web-qa run that names the node but changes only web/ made none of its work
    started(repo, "web-qa", "awebqa9")
    named(repo, BUILD, "web-qa", "awebqa9")
    branch(repo, "wt-awebqa9")
    committed(repo, "web-qa", "awebqa9", ["web/tests/other.test.tsx"])
    merge_back(repo, "wt-awebqa9")
    merge_back(repo, "wt-ajava1")
    by_critic(repo)
    assert authors_of(repo) == ["backend-qa/aqa1", "java-engineer/ajava1"]


# review-authors.test.ts:238
def test_a_run_of_the_nodes_agent_that_made_no_commits_is_not_an_author(repo: Path) -> None:
    claimed(repo, "react-engineer")
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    started(repo, "react-engineer", "areact2")
    started(repo, "web-qa", "awebqa1")
    named(repo, BUILD, "web-qa", "awebqa1")
    branch(repo, "wt-awebqa1")
    committed(repo, "web-qa", "awebqa1", ["web/e2e/restart.spec.ts"])
    merge_back(repo, "wt-awebqa1")
    by_critic(repo)
    assert authors_of(repo) == ["react-engineer/areact1", "web-qa/awebqa1"]


# review-authors.test.ts:263
def test_commits_outside_base_to_the_reviewed_commit_do_not_count(repo: Path) -> None:
    claimed(repo, "react-engineer")
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    run_commits(repo, "react-engineer", "areact2", ["web/src/Later.tsx"], merge=False)
    by_critic(repo)
    assert authors_of(repo) == ["react-engineer/areact1"]


# review-authors.test.ts:277
def test_a_run_with_no_commit_record_is_listed_ready_to_paste_and_taken_when_named(repo: Path) -> None:
    claimed(repo, "java-engineer")
    started(repo, "java-engineer", "ajava0", commits=False)  # as an older hook recorded it: no HEAD moves
    branch(repo, "wt-ajava0")
    committed(repo, "java-engineer", "ajava0", ["api/src/main/java/Todo.java"], record=False)
    merge_back(repo, "wt-ajava0")
    with pytest.raises(UsageError, match=f"no run the hooks recorded made a commit of {BUILD}") as refused:
        by_critic(repo)
    listed = re.search(r"ready to paste: (\[.*?\])", str(refused.value))
    assert listed
    candidates = json.loads(listed.group(1))
    assert [f"{c['agent']}/{c['agentRunId']}" for c in candidates] == ["java-engineer/ajava0"]
    by_critic(repo, candidates)  # pasted as the verdict's authors, they are taken (each backed by its record)
    assert authors_of(repo) == ["java-engineer/ajava0"]


# review-authors.test.ts:300
def test_a_reviewer_whose_own_run_changed_the_nodes_work_is_an_author_so_its_review_is_refused(repo: Path) -> None:
    claimed(repo, "react-engineer")
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    started(repo, "critic", "acritic1")
    named(repo, BUILD, "critic", "acritic1")
    committed(repo, "critic", "acritic1", ["web/src/Fix.tsx"])
    with pytest.raises(RefusedError, match="reviewer critic is also an author"):
        by_critic(repo)


# review-authors.test.ts:325
@pytest.mark.parametrize("outputs", [["web/**"], ["web"]])
def test_glob_outputs_and_a_bare_directory_are_read_as_the_harness_reads_outputs(
    repo: Path, outputs: list[str]
) -> None:
    claimed(repo, "react-engineer", outputs)
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    by_critic(repo)
    assert authors_of(repo) == ["react-engineer/areact1"]


# review-authors.test.ts:336
def test_a_commit_of_the_nodes_evidence_alone_does_not_make_an_author(repo: Path) -> None:
    ev = f"{CHG}/evidence/test-report/"
    claimed(repo, "react-engineer", ["web/", ev])
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    started(repo, "web-qa", "awebqa1")
    named(repo, BUILD, "web-qa", "awebqa1")
    branch(repo, "wt-awebqa1")
    committed(repo, "web-qa", "awebqa1", [f"{ev}{BUILD}.r.xml"])
    merge_back(repo, "wt-awebqa1")
    by_critic(repo)
    assert authors_of(repo) == ["react-engineer/areact1"]


# review-authors.test.ts:356
def test_the_orchestrator_is_never_an_author_even_when_it_commits_in_the_outputs(repo: Path) -> None:
    claimed(repo, "react-engineer")
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"])
    started(repo, "orchestrator", "aorch1")
    named(repo, BUILD, "orchestrator", "aorch1")
    committed(repo, "orchestrator", "aorch1", ["web/src/Orch.tsx"])
    by_critic(repo)
    assert authors_of(repo) == ["react-engineer/areact1"]


# review-authors.test.ts:367
def test_an_attributed_run_with_no_commit_record_beside_found_authors_is_noted(repo: Path) -> None:
    claimed(repo, "java-engineer")
    started(repo, "java-engineer", "ajava0", commits=False)
    branch(repo, "wt-ajava0")
    committed(repo, "java-engineer", "ajava0", ["api/src/main/java/Old.java"], record=False)
    merge_back(repo, "wt-ajava0")
    run_commits(repo, "java-engineer", "ajava1", ["api/src/main/java/New.java"])
    r = by_critic(repo)
    assert authors_of(repo) == ["java-engineer/ajava1"]
    assert r.note and "ajava0" in r.note and "ready to paste" in r.note


# review-authors.test.ts:385
def test_runs_that_recorded_commits_none_in_the_reviewed_range_are_told_to_merge(repo: Path) -> None:
    claimed(repo, "react-engineer")
    run_commits(repo, "react-engineer", "areact1", ["web/src/App.tsx"], merge=False)
    with pytest.raises(UsageError) as refused:
        by_critic(repo)
    out = str(refused.value)
    assert "areact1" in out
    assert re.search(r"none of them in .*\.\.[0-9a-f]{7}", out)
    assert "git merge --no-ff" in out
    assert "run the node's agent again" not in out


# review-authors.test.ts:396
def test_a_run_of_the_nodes_agent_started_before_its_first_claim_is_not_attributed(repo: Path) -> None:
    from gate_hooks import now

    started(repo, "java-engineer", "aearly1", at=now(-5))
    claimed(repo, "java-engineer")
    branch(repo, "wt-aearly1")
    committed(repo, "java-engineer", "aearly1", ["api/src/main/java/Early.java"])
    merge_back(repo, "wt-aearly1")
    run_commits(repo, "java-engineer", "ajava1", ["api/src/main/java/Todo.java"])
    by_critic(repo)
    assert authors_of(repo) == ["java-engineer/ajava1"]


# review-authors.test.ts:420
def test_recorded_runs_with_no_recorded_commit_are_listed_instead_of_asking_to_run_again(repo: Path) -> None:
    claimed(repo, "java-engineer")
    started(repo, "java-engineer", "ajava2")
    branch(repo, "wt-ajava2")
    # the commit happens in a call whose line the hook does not read as a commit (a script it runs)
    committed(repo, "java-engineer", "ajava2", ["api/src/main/java/Todo.java"], record=False)
    merge_back(repo, "wt-ajava2")
    with pytest.raises(UsageError) as refused:
        by_critic(repo)
    out = str(refused.value)
    assert "no commit of theirs" in out
    assert "ajava2" in out
    assert "run the node's agent again" not in out


# New (PR 4): a commit record's unreadable lines and moves naming no object here record nothing.
def test_a_commit_record_that_cannot_be_read_or_names_no_object_records_nothing(repo: Path) -> None:
    claimed(repo, "java-engineer")
    started(repo, "java-engineer", "ajava3")
    branch(repo, "wt-ajava3")
    committed(repo, "java-engineer", "ajava3", ["api/src/main/java/Todo.java"], record=False)
    merge_back(repo, "wt-ajava3")
    ghost = {"agentRunId": "ajava3", "from": "a" * 40, "to": "b" * 40}
    put(repo, ".harness/tmp/sessions/commits/CHG-0001/ajava3.jsonl", f"{{ nope\n{json.dumps(ghost)}\n")
    with pytest.raises(UsageError, match="but none of them in"):
        by_critic(repo)


# New (PR 4): a reviewed commit git cannot read covers no commit of the node's.
def test_a_reviewed_commit_git_cannot_read_covers_no_commit(repo: Path) -> None:
    claimed(repo, "java-engineer")
    run_commits(repo, "java-engineer", "ajava1", ["api/src/main/java/Todo.java"])
    v = {"verdict": "pass", "reviewer": {"kind": "agent", "id": "critic", "session": {"agentRunId": "acritic1"}}}
    with pytest.raises(UsageError, match=r"none of them in refs/heads/develop\.\.f{40} changes its outputs"):
        record(repo, BUILD, GATE, {**v, "findings": [], "reviewedCommit": "f" * 40})


# New (PR 4): a run whose start cannot be read is not attributed by the claim rule (fails closed).
@pytest.mark.parametrize("text", ["{ nope\n", '{"agentRunId": "ajava4"}\n'])
def test_a_run_whose_start_cannot_be_read_is_not_attributed_by_the_claim(repo: Path, text: str) -> None:
    claimed(repo, "java-engineer")
    run_commits(repo, "java-engineer", "ajava4", ["api/src/main/java/Todo.java"])
    put(repo, f".harness/tmp/sessions/{SQS_A}/CHG-0001/java-engineer/ajava4", text)
    with pytest.raises(UsageError, match="the hooks recorded no run of java-engineer in CHG-0001"):
        by_critic(repo)


# --- the worker's records on the run volume (owner 2026-12-23, M06): a sessions folder, read in place of the
# checkout's `.harness/tmp/sessions/`, with the same layout; given one, nothing else is read.


def to_volume(repo: Path, tmp_path: Path) -> Path:
    """The checkout's hook records, moved to where the worker writes them: the run volume's folder for the change."""
    volume = tmp_path / "volume" / "changes" / CHANGE / "sessions"
    volume.parent.mkdir(parents=True)
    shutil.move(repo / SESSIONS, volume)
    return volume


def record_from(repo: Path, sessions: Path, v: Any) -> Any:
    o = RecordOptions(NODE, GATE, json.dumps(v))
    return gate_record(repo, None, o, catalogue=CATALOGUE, github=FakeGitHub(), sessions=sessions)


def test_a_review_is_recorded_from_the_records_on_the_run_volume(repo: Path, tmp_path: Path) -> None:
    session(repo, SQS_A, "requirements-analyst", "ra1")
    session(repo, SQS_A, "requirements-analyst", "ra2")
    session(repo, SQS_A, "critic", "c1")
    call(repo, NODE, GATE, "critic", "c1")
    volume = to_volume(repo, tmp_path)
    record_from(repo, volume, review(authors=[{**AUTHOR, "agentRunId": "ra2"}]))
    recorded = verdict(repo, NODE)
    assert recorded["reviewer"]["session"]["agentRunId"] == "c1"
    assert [a["agentRunId"] for a in recorded["authors"]] == ["ra2", "ra1"]


def test_given_a_sessions_folder_the_checkouts_records_are_not_read(repo: Path, tmp_path: Path) -> None:
    session(repo, SQS_A, "critic", "c1")
    call(repo, NODE, GATE, "critic", "c1")
    empty = tmp_path / "volume" / "changes" / CHANGE / "sessions"
    empty.mkdir(parents=True)
    with pytest.raises(UsageError, match="no record of the calling agent run"):
        record_from(repo, empty, critic(agentRunId="c1"))
