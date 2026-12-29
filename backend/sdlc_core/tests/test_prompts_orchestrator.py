"""Batch 2 of the prompt rewrite (REQ-RUN-014, D-73): the orchestrator and its coordination skills name no `harness`,
`gh` or `sdlc` command. The carried prompt-text cases that read them are ported here in the rewritten wording
(`plan/port-ledger-m06.md` lists each case and where it went).

This runtime gives the orchestrator `plan_status`, `commit`, `push`, the file tools, `grep`, `find`, `ls` and read-only
git. Dispatching, recording a gate or a person's approval, stamping, rendering, the freeze, extending, validating and
completing the plan, evidence, the gate check, PRs, merges and the Jira sync are not built yet: each step is described
by what it does, and the orchestrator does its own part, reports the rest and stops (contract item 10). Claiming,
leases and worktrees are the worker's (the command map withdraws them). Rulings followed: no `--auto` and an approving
review of the head in every profile (REQ-GOV-005, owner 2026-12-21); only an approving review counts, never the lite
PR author's "Approved" comment (ADR-0004); the Copilot executors are withdrawn (D-01); `.harness/` is written by no
agent (D-39), so `clarifications.md` is reported, never written."""

import pytest
from test_prompts import DEFINITIONS, body, text

ORCHESTRATOR = "agents/sdlc-core/orchestrator.md"
SKILLS = [
    "spec-freeze",
    "task-dag",
    "git-pr-lifecycle",
    "squad-coordination",
    "clarify-requirements",
    "jira-feature-sync",
    "intent-capture",
    "audit-log",
    "attestation",
    "evidence-pack",
    "conformance-register",
    "implementation-plan",
    "acceptance-criteria",
]


def skill(name: str) -> str:
    return text(f"skills/{name}/SKILL.md")


def orc() -> str:
    return text(ORCHESTRATOR)


# --- what this runtime gives the orchestrator (D-73, contract item 10) ------------------------------------------------


def test_the_orchestrator_names_what_this_runtime_gives_it_and_reports_the_rest() -> None:
    words = orc()
    assert "**What this runtime gives you.**" in words
    assert "`plan_status` shows the change's nodes and their status" in words
    assert "The worker claims your node, renews and releases its lease and prepares its worktree" in words
    assert "do your own part first" in words and "in your final report and stop (contract item 10)" in words
    assert "Never do such a step's job by hand" in words


@pytest.mark.parametrize("path", [ORCHESTRATOR, *(f"skills/{s}/SKILL.md" for s in SKILLS)], ids=str)
def test_no_batch_2_prompt_names_the_claude_code_tools_or_a_shell_record(path: str) -> None:
    words = text(path)
    for gone in ("Write tool", "Read, Grep and Glob", "record-input", "stdin", "heredoc", "<<'", "printf", "the CLI"):
        assert gone not in words, gone


def test_the_orchestrator_lists_files_with_the_granted_commands() -> None:  # post-merge-defs.test.ts:19, replaced
    # The carried `harness doctor` is withdrawn (the worker checks its own health); `grep`, `find` and `ls` are granted
    # to every agent now (owner 2026-12-22), so the Read/Grep/Glob tools give way to them.
    words = orc()
    assert "List and search files with the `read` tool and `grep`, `find` and `ls`, one plain command each" in words
    assert "doctor" not in words


# --- agent-grants-defs.test.ts ----------------------------------------------------------------------------------------


def test_the_validators_files_are_the_builds_and_never_committed_by_the_orchestrator() -> None:
    # agent-grants-defs.test.ts:53: the carried orchestrator committed the validator's files and ran the register check;
    # here every writer commits its own files (contract item 11), the trace and register builds are not built, and
    # the register check is reported
    words = orc()
    assert "its `traceability.json` and its register (`conformance.json`, `conformance.md`) are the trace and" in words
    assert "the register check before you complete its node, are not in this runtime yet (contract item 10)" in words
    assert (
        "in a change with phase and node branches the steps that wrote them committed them already, so there is "
        "nothing to commit" in words
    )
    assert "You never commit another agent's files" in words


def test_a_path_an_agent_returns_as_to_remove_is_reported_never_deleted() -> None:  # agent-grants-defs.test.ts:63
    # `git rm` and `git clean` are not granted (read-only git): the removal is reported (contract item 10)
    words = orc()
    assert "removing it is not in this runtime yet (you have no `git rm` or `git clean`)" in words
    assert "the exact file, never a directory or glob; a file git ignores needs nothing" in words


def test_the_prs_number_is_the_open_pr_of_the_change_branch() -> None:  # agent-grants-defs.test.ts:71, replaced
    # `gh pr list --head` maps to `pr_status`, not built: the step names what it finds
    assert "its number: the open PR whose head is the change branch" in orc()


def test_spec_freeze_authors_commit_their_own_files_and_the_orchestrator_stamps() -> None:
    # agent-grants-defs.test.ts:100: the carried authors had no `git commit`; every writer is offered `commit` here
    # (contract item 11), so each commits its own file and the orchestrator stamps it (reported: not built)
    words = skill("spec-freeze")
    assert "The author finishes `requirements.md` and `sdd.md` and commits them." not in words
    assert "each commits its own file with `commit` (contract item 11); the orchestrator stamps each" in words
    assert (
        "The authors write; every step below is the orchestrator's unless a step names another actor (the critic "
        "reports its own verdict; the approvers review on GitHub)" in words
    )


def test_evidence_pack_building_is_the_orchestrators() -> None:  # agent-grants-defs.test.ts:117 (arrives green)
    words = skill("evidence-pack")
    assert "## Build it Building the pack is the orchestrator's" in words
    assert "The evidence build is not in this runtime yet (contract item 10)" in words


def test_clarify_requirements_closing_the_phase_is_the_orchestrators() -> None:  # agent-grants-defs.test.ts:142
    assert "## 3. Close the phase These steps are the orchestrator's" in skill("clarify-requirements")  # arrives green


# --- approved-wording.test.ts:118 (inverted: ADR-0004) ----------------------------------------------------------------


@pytest.mark.parametrize("path", [ORCHESTRATOR, "skills/spec-freeze/SKILL.md"])
def test_only_an_approving_review_counts_never_the_lite_approved_comment(path: str) -> None:
    # approved-wording.test.ts:118 pinned the lite PR author's Comment review whose first line is just "Approved";
    # ADR-0004 and REQ-GOV-005 withdraw it (port-ledger-m04 row 731 left these texts to this rewrite)
    words = text(path)
    assert "Only an approving review counts, in every profile (ADR-0004)" in words
    assert '"Approved"' not in words and "--comment" not in words


# --- change-request-defs.test.ts and stop-wording-defs.test.ts --------------------------------------------------------


def test_the_orchestrator_reads_each_waiting_prs_reviews_first() -> None:  # change-request-defs.test.ts:19
    words = orc()
    assert "Before you stop, and first on every run, read the reviews of each PR waiting for a person" in words
    assert "reading reviews is not in this runtime yet: say so in your report" in words


def test_an_approvers_change_request_on_the_head_reopens_the_node() -> None:  # change-request-defs.test.ts:24
    assert (
        "when a listed approver's latest decisive review of the PR's current head asks for changes (the review's "
        "commit is the PR's head commit; a request on an earlier head was answered by the round that made the new "
        "head) — a `CHANGES_REQUESTED` review, or in lite the PR author's Comment review whose first line starts "
        'with "Changes requested" — the node is reopened (as a conflict reopen for a merged node whose phase PR got '
        "it); give its author the review's URL, then (2)–(7)" in orc()  # noqa: RUF001 - the prompt's own dash
    )


def test_an_approved_pr_merges_only_after_its_reviews_are_read() -> None:  # change-request-defs.test.ts:29
    assert (
        "On the next run, after reading the reviews, merge each approved PR that has no change request on its head"
        in orc()
    )


def test_the_change_pr_opens_right_after_a_phase_prs_merge() -> None:  # change-request-defs.test.ts:34
    assert "Right after the merge of a phase PR, when the change has no change PR yet, the change PR is opened" in orc()


def test_the_stop_asks_only_for_the_approval_never_a_merge() -> None:  # stop-wording-defs.test.ts:15
    words = orc()
    start = words.index("**Stop once with every PR to approve.**")
    assert (
        words.index("Ask only for the approval: never ask the person to merge a PR (you merge it", start) < start + 900
    )


# --- m22b-orchestrator-defs.test.ts -----------------------------------------------------------------------------------


def test_the_delivery_node_is_one_more_node_pr_on_p5_build() -> None:  # m22b-orchestrator-defs.test.ts:17
    assert (
        "**The delivery node** (`N<k>-delivery`, the release-manager's, phase 5, after every build node; in a "
        "three-level change one more node PR on `p5-build`, run as **Three-level changes** says; its plan file first, "
        "as a build node's)" in orc()
    )


def test_the_delivery_node_runs_in_host_mode() -> None:  # m22b-orchestrator-defs.test.ts:22
    # its copilot-cloud half has no counterpart: the Copilot surfaces are withdrawn (D-01)
    words = orc()
    assert (
        "**Host mode.** It, and the security node of a plan that has it, run only in Host mode: on the person's "
        "machine, where a Docker daemon answers; never in the runner image or GitHub Actions." in words
    )
    assert "When the claim of one is refused, naming Host mode, leave that node and go on with the other ready" in words
    assert "at your stop, tell the person to run the change on their own machine with Docker running" in words


def test_the_workflow_scope_is_not_checked_from_the_sandbox() -> None:  # m22b-orchestrator-defs.test.ts:27, replaced
    # `gh auth status` and `gh auth refresh` are withdrawn (no credential in the sandbox): a refusal is reported
    words = orc()
    assert "**The `workflow` scope.** Pushing and merging a workflow file needs the `workflow` scope on GitHub" in words
    assert "no credential is in your sandbox" in words
    assert "report the refusal as it is and stop, so the person grants it" in words


def test_the_delivery_nodes_missing_tool_question() -> None:  # m22b-orchestrator-defs.test.ts:38
    words = orc()
    assert (
        "ask the person, numbered, the first the default, and record the question and their answer in "
        "`clarifications.md` as **Questions in later phases** says" in words
    )
    assert '`"ACTIONLINT": "/path/to/actionlint"` under `"env"` in `.claude/settings.local.json`' in words
    assert "for `trivy`: 1. install it so `trivy` is on the `PATH` of the session that runs the security node" in words
    assert "(it has no path to record)" in words
    assert (
        "No other linter, scanner or container tool stands in for one, and there is no skip: the check is never "
        "skipped or waived (the node waiting open is not a skip)" in words
    )
    assert "`actionlint is not found (tried …)`" in words
    assert (
        "The delivery node's `actionlint`, `trivy` and Docker are not this: **The delivery node** below (no skip, "
        "never the runner image)" in words
    )


def test_a_failing_component_is_the_persons_reopen_of_the_build_node() -> None:  # m22b-orchestrator-defs.test.ts:58
    words = orc()
    assert (
        "stop and ask the person to reopen the build node, with the report's cause on one line as its reason — in a "
        "three-level change, where the build node's PR merged into `p5-build` and that phase has no PR yet, as a "
        "conflict reopen. Never reopen it yourself." in words
    )
    assert "does not leave out `.env*` and `.harness/` (a root component's also `docs/`)" in words
    assert (
        "then it is claimed again (in a three-level change it resumes on its own node branch, its agent merging the "
        "phase branch in)" in words
    )


def test_the_orchestrator_stops_when_github_actions_does_not_run() -> None:  # m22b-orchestrator-defs.test.ts:70
    # its `--auto` half has no counterpart: nothing is auto-merged (REQ-GOV-005, owner 2026-12-21)
    words = orc()
    assert "**When GitHub Actions does not run.**" in words
    assert "stop and tell the person to enable GitHub Actions" in words
    assert "Never set `github.checks: none` or post a status or check to get past it" in words
    assert "--auto" not in words


def test_a_stale_delivery_report_is_the_persons_reopen() -> None:  # m22b-orchestrator-defs.test.ts:78
    words = orc()
    assert "**A stale delivery report.**" in words
    assert "stop and ask the person to reopen the delivery node with the cause as its reason" in words
    assert "Never reopen it yourself, and never run the delivery check yourself" in words


def test_the_three_level_writer_nodes_include_the_delivery_node() -> None:  # m22b-orchestrator-defs.test.ts:83
    assert "spec, design, tests, build, delivery and docs nodes" in orc()  # arrives green


def test_the_earlier_models_worktree_is_never_a_three_level_nodes() -> None:  # m22b-orchestrator-defs.test.ts:89
    words = orc()
    start = words.index("**Which branching model.**")
    assert words.index("A plan without it", start) < words.index(
        "Claude Code's own `worktree-agent-*` worktree and branch, never `.harness/worktrees/<node>` (a three-level "
        "node's)",
        start,
    )


def test_a_merged_node_is_reviewed_again_as_round_1() -> None:  # m22b-orchestrator-defs.test.ts:97 (arrives green)
    assert (
        "its gates are reviewed again (round `<r>`, delta; round 1 for a node whose PR had merged: the reopen "
        "superseded its verdicts)" in orc()
    )


def test_task_dag_names_the_delivery_nodes_place_and_gates() -> None:  # m22b-orchestrator-defs.test.ts:107
    words = skill("task-dag")
    assert (
        "The delivery node (`N<k>-delivery`, release-manager, phase 5) comes after every build node when the frozen "
        "spec's `delivery:` line names a component; its gates are `delivery-valid` (from the delivery check's report) "
        "and `critic-verdict`, and the docs-diagrams node (or the docs node without one) and the phase-6 nodes depend "
        "on it" in words
    )
    assert "In a three-level plan it is one more node PR on `p5-build`" in words
    assert "runs only in Host mode" in words


def test_git_pr_lifecycle_names_the_workflow_scope_and_actions() -> None:  # m22b-orchestrator-defs.test.ts:114
    # `gh auth refresh -s workflow` is withdrawn (no credential in the sandbox): a refusal is reported
    words = skill("git-pr-lifecycle")
    assert "## A workflow file" in body(DEFINITIONS / "skills/git-pr-lifecycle/SKILL.md")
    assert "needs the `workflow` scope on GitHub to push and merge it" in words
    assert "report the refusal as it is and stop, so a person grants it" in words
    assert "GitHub Actions must run in the repository" in words


@pytest.mark.parametrize("path", [ORCHESTRATOR, "skills/clarify-requirements/SKILL.md"])
def test_the_clarified_attestation_is_reported_never_a_file(path: str) -> None:
    # m22b-orchestrator-defs.test.ts:125 (orchestrator, clarify-requirements): the record-input file on stdin has no
    # counterpart (nothing passes through a shell); the attestation is reported once, the real one
    words = text(path)
    assert ".harness/tmp" not in words and "record-input" not in words
    assert "report once, the real attestation, never one to test the form" in words
    assert "as the last block of your final report (contract item 10)" in words


def test_clarifications_md_is_reported_because_no_agent_writes_harness() -> None:  # D-39, contract item 1
    for words in (orc(), skill("clarify-requirements")):
        assert "is under `.harness/`, which" in words
        assert "in your final report" in words


# --- orchestrator-forms.test.ts ---------------------------------------------------------------------------------------


def test_the_worker_claims_and_the_gate_check_takes_no_node() -> None:  # orchestrator-forms.test.ts:18, replaced
    # `harness plan claim` is withdrawn (the worker claims) and `harness plan complete` is `node_complete`, not built;
    # the rule that the gate check takes no node is kept. orchestrator-forms.test.ts:26 (every harness option exists)
    # has no counterpart: the prompt names no harness command (test_prompts.py checks it).
    words = orc()
    assert "the worker claims each" in words
    assert "The gate check takes no node" in words


def test_a_refused_reviewer_is_dispatched_once_more_then_escalated() -> None:  # orchestrator-forms.test.ts:57
    words = orc()
    assert "record is refused, dispatch that reviewer again once with the refusal text" in words
    assert "escalate to a person with the reviewer's verdict text" in words
    assert "the node stays claimed: no release, no new claim" in words
    assert "never a verdict or command of your own: the reviewer writes its verdict" in words
    assert "Never record another agent's gate" in words


def test_on_resume_the_orchestrator_looks_for_a_nodes_work_first() -> None:  # orchestrator-forms.test.ts:69
    words = orc()
    assert "`Harness-Node: <id>`" in words and "worktree-agent-*" in words
    assert "finished: it holds the node's own attestation commit when the node has one" in words
    assert "do the node's next missing step instead of dispatching its agent again" in words
    # a granted read that names the branches; `git branch` is not granted
    assert "`git log --oneline --no-walk --decorate=short --branches='worktree-agent-*'` names them" in words


# --- post-merge-defs.test.ts ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [ORCHESTRATOR, "skills/git-pr-lifecycle/SKILL.md"])
def test_every_merge_needs_an_approving_review_and_nothing_auto_merges(path: str) -> None:
    # post-merge-defs.test.ts:27 and :58's merge half, replaced: upstream's D-54 rule (lite merges at once under
    # `github.checks: none`, `--auto` under protection) gives way to REQ-GOV-005 (owner 2026-12-21)
    words = text(path)
    assert "nothing is auto-merged (REQ-GOV-005)" in words
    assert "approving review of the" in words and "in every profile" in words
    assert "--auto" not in words and "merges at once" not in words


def test_the_docs_run_before_verify_and_the_nodes_after_the_merge_on_docs() -> None:  # post-merge-defs.test.ts:38
    words = orc()
    assert "The docs nodes run after the build and before verify" in words
    assert "the merge is recorded on the base: it checks the merge on GitHub, records it" in words
    assert "records it (no Jira sync is needed for it)" in words
    assert "the plan's next ready nodes there (the move can reorder them" in words
    assert "claim, dispatch, the critic's review of each, completing the node" in words
    assert "for a change with nodes after the merge, recording the merge on the base does it instead" in words
    assert "after an auto-merge" not in words.lower()


def test_git_pr_lifecycle_has_the_nodes_after_the_merge() -> None:  # post-merge-defs.test.ts:58
    words = skill("git-pr-lifecycle")
    assert "## Nodes after the merge" in words
    assert "for a change merged earlier, the merge is recorded on the base" in words


def test_task_dag_runs_diagrams_then_docs_before_verify() -> None:  # post-merge-defs.test.ts:65 (arrives green)
    words = skill("task-dag")
    start = words.index("build (one coder per stack), diagrams")
    assert start < words.index("then docs, verify", start)


# --- resume-round-defs.test.ts ----------------------------------------------------------------------------------------


def test_on_resume_an_unchanged_head_after_changes_required_goes_to_its_author() -> None:  # resume-round-defs 17
    words = orc()
    start = words.index("**On resume.**")
    rule = (
        "when the node's latest verdict in `verdicts/history/` asked for changes and its node branch has no commit "
        "since that verdict's `reviewedCommit`, the next step is (2): its author, with that file (and any answer given "
        "since); never review an unchanged head again"
    )
    assert words.index(rule, start) < start + 400 + len("**On resume.**")


def test_a_head_a_failing_verdict_reviewed_is_never_reviewed_again() -> None:  # resume-round-defs.test.ts:22
    words = orc()
    assert (
        "A head a `changes-required` or `fail` verdict reviewed is never reviewed again: the author's round, with that "
        "verdict's file, comes first, on resume too" in words
    )
    assert (
        "`<r>` counts the gate's verdicts of this freeze before this review — its archived attempts, and a current one "
        "that is out of date; superseded ones are not counted — plus one: after two archived attempts the next review "
        "is round 3" in words
    )


# --- tooling-friction-defs.test.ts:36 (no counterpart for `--lease`: the worker renews the lease) --------------------


def test_the_worker_holds_the_lease_and_the_orchestrator_never_waits_in_a_run() -> None:
    # `harness plan heartbeat --lease` is withdrawn (the worker renews the lease while the run goes on); a run never
    # waits on a person, it stops and reports, so a longer lease before such a wait has no counterpart
    words = orc()
    assert "The worker claims each node, renews its lease while the node's run goes on and releases it" in words
    assert "You never wait on a person inside a run: you stop and report" in words
    assert "heartbeat" not in words


# --- the Copilot executors (D-01) -------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [ORCHESTRATOR, "skills/task-dag/SKILL.md"])
def test_the_copilot_executors_are_withdrawn(path: str) -> None:
    words = text(path)
    assert "The Copilot executors are withdrawn (D-01)" in words
    assert "copilot-cloud" not in words and "copilot-cli" not in words


# --- governance-plugin.test.ts:28 (attestation, audit-log; model-risk is another batch's) -----------------------------


def test_the_governance_skills_keep_their_regulated_rules() -> None:
    # the attestation half arrives green; audit-log's `harness audit ship` and `harness audit verify --shipped` become
    # the audit shipping (M13) and a person's verification of the store
    attestation = skill("attestation")
    assert "pulls/{n}/reviews/{id}" in attestation and "the requester" in attestation
    audit = skill("audit-log")
    assert "Audit shipping (M13)" in audit
    assert "Verifying the store" in audit
    assert "Object Lock" in audit


# --- the commit trailer (the worker writes it) ------------------------------------------------------------------------


def test_implementation_plan_leaves_the_trailer_to_the_worker() -> None:  # sdlc_worker workspace: the worker adds it
    words = skill("implementation-plan")
    assert "The worker writes that trailer: commit with the `commit` tool, naming each path" in words
    assert "git commit -m" not in words


def test_conformance_register_is_reported_and_never_written() -> None:  # batch 1's validator: no register build yet
    words = skill("conformance-register")
    assert "None of them is in this runtime yet (contract item 10)" in words
    assert "you write no file" in words
