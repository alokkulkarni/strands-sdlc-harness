"""A person's approval, read from GitHub rather than from the verdict (REQ-GOV-002; carried SDD 10 §5, owner decision
23, DEV-099).

Ported from sdlc-harness `21adf8c` `packages/cli/src/pr-approval.ts` (`prApproval`), `lite-approval.ts` (owner decision
23's "Approved" Comment review on lite), `attest.ts` (`approvalProblems`, `reviewProblems`, `runProblems`) and
`withdrawal.ts` (`withdrawnBy`). GitHub is reached only through `GitHub` (D-50); anything it does not confirm, or that
cannot be read, is a problem (CLAUDE.md rule 21). Identity comes from GitHub's user objects, never from review text;
the body is read only for the lite "Approved" line. A Jira approval (`jiraApprovalProblems`) comes with Jira (M13).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_state.errors import RefusedError
from sdlc_state.github import GitHub, Review, origin_repo
from sdlc_state.plan_create import same_login
from sdlc_state.verdicts import APPROVAL_REF

_REVIEW = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/pull/(\d+)#pullrequestreview-(\d+)", re.ASCII)
_RUN = re.compile(r"https://github\.com/([^/\s]+)/([^/\s]+)/actions/runs/(\d+)", re.ASCII)
_SHA = re.compile(r"[0-9a-f]{40}")
_APPROVED = re.compile(r"\s*approved[.!]?[ \t]*(\r?\n|$)", re.IGNORECASE)
# what starts_approved counts, said to a person: the one text every message that asks for it uses
LITE_APPROVAL_RULE = (
    'a Comment review whose first line is just "Approved" (or "Approved." or "Approved!"; anything more goes on the '
    "next line)"
)


def lite_approval_how_to(pr: int | str = "<n>") -> str:
    """How the PR's author approves PR `pr` on lite: the rule, then the command."""
    return f'{LITE_APPROVAL_RULE}: gh pr review {pr} --comment --body "Approved"'


def starts_approved(body: str) -> bool:
    """ "Approved", "approved." or "Approved!", alone on the first line: not "Approved, once…" or "Approved?"."""
    return _APPROVED.match(body) is not None


def _norm(s: str) -> str:
    return s.removeprefix("@").lower()


def uncounted_approval_note(r: Review, author: str, lite: bool, pr: int) -> str | None:
    """On lite, the PR author's Comment review that says "approved" but that starts_approved refuses (such as
    "Approved: …"): why it did not count and the command that does. None for any other review."""
    if (
        not lite
        or r.state != "COMMENTED"
        or not re.search("approved", r.body, re.IGNORECASE)
        or starts_approved(r.body)
        or not author
        or not r.login
        or _norm(author) != _norm(r.login)
    ):
        return None
    return (
        f"@{_norm(r.login)}'s Comment review on PR #{pr} was not counted as an approval: the first line must be just "
        f"\"Approved\"; put notes on the next line: gh pr review {pr} --comment --body $'Approved\\n\\n<notes>'"
    )


def author_approves(r: Review, author: str, lite: bool) -> bool:
    """Owner decision 23 (lite only): the PR author's Comment review whose first line is "Approved"."""
    return (
        lite
        and r.state == "COMMENTED"
        and starts_approved(r.body)
        and bool(author and r.login)
        and (_norm(author) == _norm(r.login))
    )


def _read[T](what: Callable[[], T], refusal: str) -> T:
    """GitHub, failing closed: anything it cannot read refuses."""
    try:
        return what()
    except Exception as err:  # whatever the GitHub client raises, the read refuses
        raise RefusedError(f"{refusal}: {err}") from None


@dataclass(frozen=True)
class PrApproval:
    ref: str
    approver: str
    commit: str


def pr_approval(
    root: Path, github: GitHub, pr: int, approvers: Sequence[str], lite: bool, *, branch: str, base_branch: str
) -> PrApproval:
    """The approval on a pull request of this repository's GitHub origin (`--human --pr`), read from its reviews so the
    orchestrator never handles review IDs. Among the listed approvers, each one's latest decisive review counts (an
    approval; on lite, the PR author's "Approved" Comment review; a later "changes requested" or dismissal withdraws
    it); the most recent approval wins, unless a listed approver's latest decisive review requests changes (then
    nothing counts). The PR must be the change's (head the change's branch in this repository, base the plan's). 100
    reviews or more refuse, as upstream's one page did."""
    origin = origin_repo(root)
    if not origin:
        raise RefusedError("--pr needs this repository's origin on GitHub")
    refusal = f"cannot read PR #{pr}'s reviews"
    info = _read(lambda: github.pull_request(root, str(pr)), refusal)
    reviews = list(_read(lambda: github.reviews(root, pr), refusal))
    if info.head != branch or info.base != base_branch or info.head_repo.lower() != origin.lower():
        raise RefusedError(
            f"PR #{pr} is not this change's pull request: its head is {info.head_repo or 'unknown'}:"
            f"{info.head or 'unknown'} and its base {info.base or 'unknown'}, not {branch} into {base_branch}"
        )
    if len(reviews) >= 100:
        raise RefusedError(
            f"PR #{pr} has 100 reviews or more, beyond the one page read: record the approval with --ref and the "
            "review's URL"
        )
    listed = {_norm(a) for a in approvers}
    ordered = [r for _, r in sorted(enumerate(reviews), key=lambda x: (x[1].submitted_at, x[0]))]
    latest: dict[str, tuple[int, Review, bool]] = {}
    uncounted: str | None = None
    for i, r in enumerate(ordered):
        if not r.login or _norm(r.login) not in listed:
            continue
        uncounted = uncounted_approval_note(r, info.author, lite, pr) or uncounted
        approves = r.state == "APPROVED" or author_approves(r, info.author, lite)
        if approves or r.state in ("CHANGES_REQUESTED", "DISMISSED"):
            latest[_norm(r.login)] = (i, r, approves)
    objecting = [r for _, r, _ in latest.values() if r.state == "CHANGES_REQUESTED"]
    if objecting:
        who = ", ".join(f"@{r.login}" for r in objecting)
        raise RefusedError(
            f"PR #{pr}: {who} requested changes and has not approved since; record nothing until they do"
        )
    approvals = sorted((x for x in latest.values() if x[2]), key=lambda x: -x[0])
    best = next(
        (r for _, r, _ in approvals if APPROVAL_REF.fullmatch(r.url) and _SHA.fullmatch(r.commit)),
        None,
    )
    if best is None:
        raise RefusedError(
            f"no approving review by {', '.join(approvers) or 'a listed approver'} on PR #{pr}"
            f"{f' (on lite, the PR author may approve with {lite_approval_how_to(pr)})' if lite else ''}"
            f"{f'; {uncounted}' if uncounted else ''}"
        )
    return PrApproval(best.url, f"@{best.login}", best.commit)


def _withdrawn_by(root: Path, github: GitHub, commit: str, later: Sequence[Review]) -> tuple[Review, str | None] | None:
    """The review that withdrew an approval of `commit`, and why, or None when it still stands (carried M13, DEV-099
    W). The approver's latest decisive review after it decides: an approval of `commit` or of a commit that contains it
    keeps it; a "changes requested", a dismissal, or an approval of an ancestor or unrelated commit withdraws it.
    Whether a commit contains `commit` is GitHub's answer (compare: ahead or identical); GitHub not answering
    withdraws (fails closed)."""
    if not later:
        return None
    last = max(later, key=lambda r: r.id)
    if last.state != "APPROVED":
        return last, None
    if last.commit == commit:
        return None
    if not _SHA.fullmatch(last.commit) or not _SHA.fullmatch(commit):
        return last, f"review {last.id} names no commit"
    try:
        status = github.compare(root, commit, last.commit)
    except Exception as err:  # whatever the GitHub client raises, the approval is withdrawn
        return last, f"GitHub's compare of review {last.id}'s commit could not be read: {err}"
    if status in ("ahead", "identical"):
        return None
    return last, f"review {last.id} is of {last.commit[:7]}, which does not contain {commit[:7]}"


def _review_problems(
    root: Path,
    github: GitHub,
    slug: str,
    reference: str,
    n: str,
    review_id: str,
    who: str,
    commit: str,
    change: tuple[str, str],
) -> list[str]:
    """A review on the change's own PR (`change`: its branch into its base), still standing: the approver's latest
    decisive review there is this approval, or an approval of a commit that contains it (carried DEV-099)."""
    branch, base_branch = change
    try:
        pr = github.pull_request(root, n)
    except Exception as err:  # whatever the GitHub client raises, the approval does not count
        return [f"cannot read PR #{n} on GitHub: {err}"]
    problems: list[str] = []
    if pr.head_repo.lower() != slug.lower():
        problems.append(f"PR #{n} is from {pr.head_repo or 'a deleted repository'}, not this repository ({slug})")
    elif pr.head != branch:
        problems.append(
            f"PR #{n} is from {pr.head or 'nowhere'}, not the change's branch {branch}: an approval counts on the "
            "change's own PR"
        )
    # stricter than upstream's attest.ts: into the change's base too, as --pr's pr_approval requires
    if pr.base != base_branch:
        problems.append(f"PR #{n} is into {pr.base or 'nothing'}, not the change's base {base_branch}")
    if same_login(pr.author, who):
        problems.append(f"{who} authored PR #{n}: the PR's author never approves it")
    try:
        reviews = list(github.reviews(root, int(n)))
    except Exception as err:  # whatever the GitHub client raises, the approval does not count
        return [*problems, f"cannot read the reviews of PR #{n} on GitHub: {err}"]
    r = next((x for x in reviews if str(x.id) == review_id), None)
    if r is None:
        return [*problems, f"{reference} is not a review of PR #{n} on GitHub"]
    if not same_login(r.login, who):
        problems.append(f"the review {reference} is by @{r.login or 'nobody'}, not {who}")
    if r.state != "APPROVED":
        problems.append(f"the review {reference} is {r.state or 'unknown'}, not an approval")
    if r.commit != commit:
        problems.append(
            f"the review {reference} covers {(r.commit or 'nothing')[:7]}, not the recorded reviewed commit "
            f"{commit[:7]}"
        )
    # withdrawn (carried M13, DEV-099 W): ordered by ID, so a reordered list cannot hide a later review
    after = [x for x in reviews if x.id > r.id and same_login(x.login, who) and x.state not in ("COMMENTED", "PENDING")]
    w = _withdrawn_by(root, github, commit, after) if r.state == "APPROVED" else None
    if w:
        last, reason = w
        problems.append(
            f"{who}'s latest review on PR #{n} is {last.state} (review {last.id}): the approval {reference} was "
            f"withdrawn{f' ({reason})' if reason else ''}"
        )
    return problems


def _run_problems(
    root: Path, github: GitHub, slug: str, reference: str, run_id: str, who: str, commit: str, branch: str
) -> list[str]:
    """An environment approval on a run of the harness's own workflow, on the change's branch and commit, in this
    repository."""
    try:
        run = github.workflow_run(root, run_id)
    except Exception as err:  # whatever the GitHub client raises, the approval does not count
        return [f"cannot read the run {reference} on GitHub: {err}"]
    problems: list[str] = []
    if not any(same_login(x, who) for x in run.approved_by):
        problems.append(f"no approval by {who} on {reference}")
    # stricter than upstream's attest.ts: as a PR's author never approves it, the run's actor never approves it
    if same_login(run.actor, who):
        problems.append(f"{who} triggered the run {reference}: the run's actor never approves it")
    if run.head_repo.lower() != slug.lower():
        whose = f"{run.head_repo}'s" if run.head_repo else "a deleted repository's"
        problems.append(f"the run {reference} ran {whose} code, not this repository's")
    if not run.path.startswith(".github/workflows/harness-"):
        problems.append(
            f"the run {reference} is a run of {run.path or 'an unknown workflow'}, not a harness workflow "
            "(.github/workflows/harness-*.yml)"
        )
    if run.head_branch != branch:
        problems.append(f"the run {reference} is of {run.head_branch or 'no branch'}, not the change's branch {branch}")
    if run.head_sha != commit:
        problems.append(
            f"the run {reference} is of {(run.head_sha or 'nothing')[:7]}, not the recorded reviewed commit "
            f"{commit[:7]}"
        )
    return problems


def approval_problems(root: Path, github: GitHub, v: dict[str, Any], branch: str, base_branch: str) -> list[str]:
    """A person's approval as GitHub has it (REQ-GOV-002): a review on the change's own PR (its head the change's
    branch in this repository, its base the change's base), not authored by the approver, by the verdict's approver,
    APPROVED, at the recorded commit and still standing; or an environment approval by the approver, not the run's
    actor, on a run of a harness workflow on this repository's code, of the change's branch and commit. Used in the
    regulated profile (any profile not known to be lite); the lite profile trusts the recorded reference (a
    residual)."""
    reference = v["reviewer"].get("reference") or ""
    slug = origin_repo(root)
    if not slug:
        return ["the regulated profile reads approvals from GitHub, and origin is not a GitHub repository"]
    m = _REVIEW.fullmatch(reference) or _RUN.fullmatch(reference)
    if not m:
        return [f"{reference} is neither a pull-request review nor an Actions run on GitHub"]
    if f"{m[1]}/{m[2]}".lower() != slug.lower():
        return [f"the approval is on {m[1]}/{m[2]}, not this repository ({slug})"]
    who, commit = v["reviewer"]["id"], v.get("reviewedCommit") or ""
    if m.re is _REVIEW:
        return _review_problems(root, github, slug, reference, m[3], m[4], who, commit, (branch, base_branch))
    return _run_problems(root, github, slug, reference, m[3], who, commit, branch)
