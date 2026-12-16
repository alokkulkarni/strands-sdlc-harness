"""plan abandon (carried SH-02 §6, sdlc-harness D-58; ADR-0012; D-51, D-52; REQ-STA-001, REQ-STA-004): a change that
never merged ends here.

sdlc-harness `21adf8c` has no code for it, so this follows the carried design (D-52). On the state branch the change's
index entry gets `status: abandoned` and `abandonment: {by, reason, at}`, then the plan on the change branch gets
`status: abandoned`; nothing is deleted. GitHub is reached only through `GitHub` (D-50): the person's own `gh` login in
the CLI, a fake in the tests. Later milestones add the rest of §6: the person-only check is the `sdlc plan abandon`
command's (PR 8); intents and overlap holds come with squads (M13); other repositories' pull requests and branches with
multi-repo changes (M16); phase and node branches and worktrees with three-level branching (PR 7).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal, Protocol

from sdlc_core.load import DataError, parse_json

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError, git, has_remote
from sdlc_state.governance import governance
from sdlc_state.plan_create import same_login
from sdlc_state.plan_dag import ActivePlan, active_plan, change_record, instant, iso, live_until
from sdlc_state.plan_reopen import reason_line
from sdlc_state.plan_write import Change, write_plan
from sdlc_state.platform import is_login
from sdlc_state.state import Write, fetch_branch, on_origin, state_file, write_state

ABANDON_REASON_MAX = 200
# an entry whose work reached its base (or is reaching it)
MERGED_WORK = ("merged", "ready-for-release", "released", "merging")
# the entry's links that name a pull request of the change
PR_LINKS = ("merged-pr", "auto-merge")


@dataclass(frozen=True)
class PullRequest:
    number: int
    head: str
    base: str
    state: Literal["open", "closed", "merged"]
    auto_merge: bool


class GitHub(Protocol):
    """GitHub as the person's own `gh` login reads it (D-50). Each call raises when GitHub cannot be read."""

    def login(self) -> str:
        """The authenticated user's login (`gh api user`)."""
        ...

    def pull_requests(self, root: Path) -> Sequence[PullRequest]:
        """Every pull request of the repository's GitHub remote, in every state; none for a repository without one. A
        listing cut short raises."""
        ...

    def pull_request(self, root: Path, ref: str) -> PullRequest:
        """The pull request a link of the entry names (its URL or number)."""
        ...


@dataclass(frozen=True)
class Abandoned:
    change_id: str
    by: str
    reason: str
    at: str
    entry_written: bool
    plan_written: bool
    # what the person ends, each with the command that ends it: the CLI closes and deletes nothing
    left: list[str] = field(default_factory=list)


def _read(what: str, call: Callable[[], Any]) -> Any:
    """GitHub, failing closed: anything it cannot read refuses (CLAUDE.md 21)."""
    try:
        return call()
    except Exception as err:  # whatever the client raised, the answer is a refusal
        raise RefusedError(f"cannot read {what} on GitHub: {err}") from None


def _branches(root: Path, change_id: str, jira: str | None) -> tuple[list[str], list[str]]:
    """The change's branches here and on origin (`feature/` or `bugfix/`, then its ID or Jira key and `-`)."""
    keys = [change_id, *([jira] if jira else [])]
    patterns = [f"{kind}/{k}-*" for kind in ("feature", "bugfix") for k in keys]
    here = git(root, ["for-each-ref", "--format=%(refname:short)", *(f"refs/heads/{p}" for p in patterns)]).split()
    if not has_remote(root):
        return here, []
    listed = git(root, ["ls-remote", "--heads", "origin", *patterns])
    return here, [line.split("\trefs/heads/", 1)[1] for line in listed.splitlines() if "\trefs/heads/" in line]


def _ours(head: str, change_id: str, jira: str | None) -> bool:
    return any(head.startswith(f"{kind}/{k}-") for kind in ("feature", "bugfix") for k in (change_id, jira) if k)


def _merged_work(
    root: Path, entry: Mapping[str, Any], change_id: str, base: str, prs: Sequence[PullRequest], github: GitHub
) -> str | None:
    """Carried SH-02 §6: work of the change that reached its base (or will, with auto-merge on). Node and phase pull
    requests into the change's own branches are not merged work."""
    status = entry.get("status")
    if status in MERGED_WORK:
        return f"{change_id} is {status}: its work reached {base}, and a change with merged work is never abandoned"
    found = entry.get("links")
    links: Mapping[str, Any] = found if isinstance(found, Mapping) else {}
    for name in PR_LINKS:
        ref = links.get(name)
        if isinstance(ref, str):
            linked: PullRequest = _read(f"the {name} pull request {ref}", partial(github.pull_request, root, ref))
            if linked.state == "merged":
                return f"{change_id}'s {name} #{linked.number} is merged: a change with merged work is never abandoned"
            if linked.auto_merge:
                return (
                    f"{change_id}'s {name} #{linked.number} has auto-merge on: turn it off first "
                    f"(gh pr merge --disable-auto {linked.number})"
                )
    jira = entry.get("jiraKey") if isinstance(entry.get("jiraKey"), str) else None
    for p in prs:
        if p.base != base or not _ours(p.head, change_id, jira):
            continue
        if p.state == "merged":
            return f"#{p.number} from {p.head} into {base} is merged: a change with merged work is never abandoned"
        if p.state == "open" and p.auto_merge:
            return (
                f"#{p.number} from {p.head} into {base} has auto-merge on: turn it off first "
                f"(gh pr merge --disable-auto {p.number})"
            )
    return None


def _live_lease(entry: Mapping[str, Any], plan: Mapping[str, Any] | None, now: datetime) -> str | None:
    """A node running under a live lease, in the entry's `running` or the plan's claims."""
    wait = "until its run gives it back or the lease ends"
    for r in entry.get("running") or []:
        until = instant(r.get("leaseUntil")) if isinstance(r, Mapping) else None
        if until is not None and until > now:
            return f"{r.get('node')} is running under {r.get('runId')} until {r.get('leaseUntil')}: wait {wait}"
    for n in (plan or {}).get("nodes") or []:
        if n.get("status") == "running" and live_until(n, now):
            c = n["claim"]
            return f"{n['id']} is running under {c.get('runId')} until {c.get('leaseUntil')}: wait {wait}"
    return None


def _fetched_plan(a: ActivePlan) -> Any:
    """The plan as the plan writer's fetch has it (carried SH-02 §6): origin's copy when origin has the change branch,
    else None. One that cannot be fetched or read refuses (fails closed)."""
    branch = a.plan["branch"]
    try:
        if not has_remote(a.root) or not on_origin(a.root, branch):
            return None
        fetch_branch(a.root, branch)
        return parse_json(git(a.root, ["show", f"refs/remotes/origin/{branch}:{a.path}"]))
    except (GitError, DataError) as err:
        raise RefusedError(f"origin's {a.path} on {branch} cannot be read: abandon checks its leases ({err})") from None


def _may(caller: str, profile: str, owners: Any, requester: str, change_id: str, catalogue: Catalogue) -> None:
    """Carried SH-02 §6: lite records the login without checking it; regulated takes the squad's tech leads and
    product owners (GitHub logins only) and the requester."""
    if not catalogue.is_regulated(profile):
        return
    leads = list(dict.fromkeys(p for p in (*owners.tech_leads, *owners.product_owners) if is_login(p)))
    if any(same_login(caller, p) for p in [*leads, requester]):
        return
    who = ", ".join(p if p.startswith("@") else f"@{p}" for p in leads)
    raise RefusedError(
        f"in the regulated profile only the squad's tech leads or product owners ({who}) or the requester "
        f"(@{requester.removeprefix('@')}) abandon {change_id}; {caller} is none of them"
    )


def _left(
    change_id: str, branch: str | None, here: list[str], there: list[str], prs: Sequence[PullRequest], jira: str | None
) -> list[str]:
    """What the person ends, each with its command, so they can first keep any work for another change."""
    out = [f"the branch {b} here: git branch -D {b} (after switching off it)" for b in here]
    out += [f"the branch {b} on origin: git push origin --delete {b}" for b in there]
    out += [
        f"the open pull request #{p.number} from {p.head}: gh pr close {p.number}" for p in prs if p.state == "open"
    ]
    if jira and branch:
        out.append(
            f"a new change for {jira} is refused while {branch} is on origin or in this checkout: rename it first "
            f"(git push origin {branch}:refs/heads/abandoned/{change_id}, then git push origin --delete {branch}, and "
            f"git branch -m {branch} abandoned/{change_id} here)"
        )
    return out


def abandon(
    root: Path | str,
    reason: str,
    *,
    github: GitHub,
    catalogue: Catalogue,
    change: str | None = None,
    now: Callable[[], datetime] | None = None,
) -> Abandoned:
    """`sdlc plan abandon --reason <text>` (carried SH-02 §6): the change of the checkout's branch, or with `change`
    one whose branch exists neither here nor on origin (then no plan is read and only the state branch is written).
    The entry goes first, since other changes and every claim read it; a re-run writes only a missing plan half, with
    the first reason. Refused, writing nothing: merged work, a node under a live lease, a caller who may not, or a
    state branch, plan, squad file or GitHub it cannot read."""
    root = Path(root)
    line = reason_line(reason)
    if not line:
        raise UsageError("--reason says why the change is abandoned, in one line")
    if len(line) > ABANDON_REASON_MAX:
        raise UsageError(f"--reason is {len(line)} characters; keep it to {ABANDON_REASON_MAX}, one line")
    clock = now or (lambda: datetime.now(UTC))
    a: ActivePlan | None = None
    if change is None:
        a = active_plan(root)
        change_id = a.change_id
    else:
        change_id = change
    try:
        state_branch, entry = change_record(root, change_id)
        jira = entry.get("jiraKey") if entry and isinstance(entry.get("jiraKey"), str) else None
        here, there = _branches(root, change_id, jira)
    except GitError as err:
        raise RefusedError(
            f"origin cannot be read: abandon reads {change_id}'s record and branches there ({err})"
        ) from None
    if entry is None:
        raise RefusedError(f"cannot read {change_id}'s record on {state_branch}: abandon reads the change there")
    if a is None:
        if here:
            raise RefusedError(f"{here[0]} exists here: abandon {change_id} on it, without --change")
        if there:
            raise RefusedError(f"{there[0]} is on origin: abandon {change_id} on it, without --change")
    gov = governance(root, change_id, a.plan if a else None, catalogue=catalogue)
    caller: str = _read("your GitHub login (gh auth status)", github.login)
    _may(caller, gov.profile, gov.owners, gov.requester, change_id, catalogue)
    branch = a.plan["branch"] if a else None

    prs: Sequence[PullRequest] = _read("the pull requests", lambda: github.pull_requests(root))
    entry_written = False
    record = entry.get("abandonment") if isinstance(entry.get("abandonment"), Mapping) else None
    if entry.get("status") != "abandoned":
        at = iso(clock())
        path = f"features/{change_id}.json"
        fetched = _fetched_plan(a) if a else None

        def build(tip: str) -> Write[dict[str, Any]]:
            text = state_file(root, tip, path)
            if text is None:
                raise RefusedError(
                    f"cannot read {change_id}'s record on {state_branch}: abandon reads the change there"
                )
            current = json.loads(text)
            if current.get("status") == "abandoned":
                raise RefusedError(
                    f"{change_id} was abandoned while this ran: run plan abandon again for its plan half"
                )
            why = (
                _merged_work(root, current, change_id, gov.base, prs, github)
                or _live_lease(current, a.plan if a else None, clock())
                or _live_lease({}, fetched, clock())
            )
            if why:
                raise RefusedError(why)
            done = {"by": caller, "reason": line, "at": at}
            current["status"] = "abandoned"
            current["abandonment"] = done
            current.pop("running", None)  # every lease left is expired: a live one refused above
            return Write(
                {path: f"{json.dumps(current, indent=2, ensure_ascii=False)}\n"},
                f"chore(harness): abandon {change_id}: {line}",
                done,
            )

        record = write_state(root, state_branch, build)
        entry_written = True

    first = dict(record) if record else {"by": caller, "reason": line, "at": iso(clock())}
    plan_written = False
    if a is not None and a.plan.get("status") != "abandoned":

        def mutate(p: ActivePlan) -> Change[None]:
            p.plan["status"] = "abandoned"
            return Change(f"chore(harness): abandon {change_id}: {first['reason']}", None)

        write_plan(root, change_id, mutate, catalogue=catalogue, abandoning=True, publish=False)
        plan_written = True
    mine = [p for p in prs if _ours(p.head, change_id, jira) or (branch and p.base.startswith(branch))]
    return Abandoned(
        change_id,
        str(first["by"]),
        str(first["reason"]),
        str(first["at"]),
        entry_written,
        plan_written,
        _left(change_id, branch, here, there, mine, jira),
    )
