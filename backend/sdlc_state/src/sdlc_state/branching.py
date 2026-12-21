"""Three-level branching (carried D-48, SH-ADR-0018, SDD 02 §3, §6; REQ-ORC-014, REQ-ORC-005).

Ported from sdlc-harness `21adf8c` `packages/cli/src/branching.ts` (the names, `phaseWaits`, `tipOf`, `cutOnce`,
`ensureBranch`, `cutForClaim`, `forkNotes`, `withWriteLock`) and `plan-dag.ts` (`nodeCheckout`, `notRefs`). A writer
node of a plan with `branching: three-level` works on its node branch `<change branch>--<node-id>` with a PR into its
phase branch `<change branch>--p<phase>-<name>`, which has a PR into the change branch. A plan without `branching`
keeps the earlier model for its whole life: every rule here asks first.

Owner, 2026-12-18: a claim cuts, pushes and records the branches only. The worker prepares a node's worktree in its
run's own git directory (M07, SDD §6.1 step 3), so there is no `.harness/worktrees/`; `plan complete` reads a writer
node's pushed node branch in a detached checkout of its own, which it removes afterwards (upstream's way for a cloud
agent's node). Git runs without the repository's hooks (the hardened `git()`), and the person's own config otherwise
applies, as for every state write (D-50).
"""

from __future__ import annotations

import fcntl
import os
import random
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.plan import is_writer_node

from sdlc_state.errors import RefusedError
from sdlc_state.git import RECEIVE_PACK, UPLOAD_PACK, GitError, git, git_ok, has_remote, safe_git

THREE_LEVEL = "three-level"

# Phase branch names (SDD 02 §6 "Names"): only a phase with a writer node has one (phases 0, 7 and B4 have none).
PHASE_NAMES: Mapping[str, str] = {
    "1": "requirements",
    "2": "spec",
    "3": "design",
    "4": "tests",
    "5": "build",
    "6": "verify",
    "8": "docs",
    "B1": "discover",
    "B2": "map",
    "B3": "rules",
    "B5": "as-is",
    "B6": "migration-plan",
    "B7": "characterise",
}
_REFREEZE = re.compile(r"-s[1-9][0-9]*$")
_SHA = re.compile(r"[0-9a-f]{40}")
LOCK_WAIT_SECONDS = 120.0


def is_three_level(plan: Mapping[str, Any]) -> bool:
    return plan.get("branching") == THREE_LEVEL


def branched_node(plan: Mapping[str, Any], node: Mapping[str, Any]) -> bool:
    """A writer node of a three-level plan: the nodes that get a branch and a PR."""
    return is_three_level(plan) and is_writer_node(plan, node)


def new_plan_model(plan: dict[str, Any]) -> dict[str, Any]:
    """The model plan create writes when `branching` is left out (branching.ts `newPlanModel`, carried D-48): a
    greenfield plan three-level; every other mode one change branch and PR until its rule and migration-plan reviews and
    the upgrade recipe have three-level paths. A plan written before keeps its model (carried owner decision 121)."""
    return as_three_level(plan) if plan.get("mode") == "greenfield" else plan


def as_three_level(plan: dict[str, Any]) -> dict[str, Any]:
    """The plan `plan create` writes when asked for three-level branching: `branching: three-level` and every writer
    node on `isolation: worktree` (carried owner decision 121, SDD 02 §6)."""
    nodes = [{**n, "isolation": "worktree"} if is_writer_node(plan, n) else n for n in plan["nodes"]]
    return {**plan, "branching": THREE_LEVEL, "nodes": nodes}


def phase_branch_name(plan: Mapping[str, Any], phase: str, suffix: str = "") -> str:
    name = PHASE_NAMES.get(phase)
    if name is None:
        raise RefusedError(
            f"phase {phase} has no phase branch (phases 0, 7 and B4 have none), so a writer node there cannot be "
            "claimed: move its work to a phase that has one (plan extend --replan)"
        )
    return f"{plan['branch']}--p{phase}-{name}{suffix}"


def node_branch_name(plan: Mapping[str, Any], node_id: str, suffix: str = "") -> str:
    return f"{plan['branch']}--{node_id}{suffix}"


def is_refreeze_branch(branch: str) -> bool:
    """A re-freeze's branch (`-s<n>`, SDD 02 §7) is no round of its phase."""
    return bool(_REFREEZE.search(branch))


def current_phase(plan: Mapping[str, Any], phase: str) -> dict[str, Any] | None:
    """The phase's branch now taking node PRs: its latest cut that is not merged and no re-freeze's."""
    for p in reversed(plan.get("phases") or []):
        if p["phase"] == phase and p["status"] != "merged" and not is_refreeze_branch(p["branch"]):
            found: dict[str, Any] = p
            return found
    return None


def next_phase_suffix(plan: Mapping[str, Any], phase: str) -> str:
    """The suffix of a phase's next cut: none for its first, else `-r<k>`, `<k>` the phase's run number from 2."""
    cuts = sum(1 for p in plan.get("phases") or [] if p["phase"] == phase and not is_refreeze_branch(p["branch"]))
    return "" if cuts == 0 else f"-r{cuts + 1}"


def _writer_parents(plan: Mapping[str, Any], node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The node's writer parents, a human-gate parent standing for its own writer parents (carried D-51 (5))."""
    by_id = {n["id"]: n for n in plan["nodes"]}
    out: list[Mapping[str, Any]] = []
    for d in node.get("dependsOn") or []:
        parent = by_id.get(d)
        if parent is None:
            continue
        if parent["kind"] == "human-gate":
            out += [w for g in parent.get("dependsOn") or [] if (w := by_id.get(g)) and is_writer_node(plan, w)]
        elif is_writer_node(plan, parent):
            out.append(parent)
    return out


def phase_waits(plan: Mapping[str, Any], node: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Why `node` waits, as (parent, phase) pairs (SDD 02 §3 "Execution rules", §6): each writer parent of another
    phase must have its phase merged into the change branch, every cut of it, at least one. Empty in a plan without
    branching."""
    if not is_three_level(plan):
        return []
    out: list[tuple[str, str]] = []
    for parent in _writer_parents(plan, node):
        if parent["phase"] == node["phase"] or any(p == parent["id"] for p, _ in out):
            continue
        cuts = [p for p in plan.get("phases") or [] if p["phase"] == parent["phase"]]
        if not cuts or any(p["status"] != "merged" for p in cuts):
            out.append((parent["id"], parent["phase"]))
    return out


def check_branch(root: Path | str, branch: str) -> None:
    """A name built from the plan's branch is checked before git sees it as a ref."""
    if branch.startswith("-") or not git_ok(root, ["check-ref-format", "--branch", branch]):
        raise RefusedError(f"{branch!r} is not a valid branch name")


def remote_ref(branch: str, remote: bool) -> str:
    return f"refs/remotes/origin/{branch}" if remote else f"refs/heads/{branch}"


def tip_of(root: Path | str, branch: str, remote: bool) -> str:
    """The tip of `branch` on origin, fetched into `refs/remotes/origin/`, or locally without a remote; "" when it has
    none. ls-remote matches a pattern against the tail of each ref, so only the exact ref counts."""
    if not remote:
        try:
            return git(root, ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}"])
        except GitError:
            return ""
    lines = git(root, ["ls-remote", UPLOAD_PACK, "--heads", "origin", f"refs/heads/{branch}"])
    sha = next(
        (sha for sha, _, ref in (line.partition("\t") for line in lines.splitlines()) if ref == f"refs/heads/{branch}"),
        "",
    )
    if not _SHA.fullmatch(sha):
        return ""
    git(root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"])
    # the tip fetched, which may be newer than the one ls-remote saw
    return git(root, ["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}^{{commit}}"])


def _cut_once(root: Path | str, branch: str, sha: str, remote: bool) -> str:
    """Creates `branch` at `sha` once, pushed create-only (a lease on no ref, refused when it exists), so two claims
    racing cut it once and the loser takes origin's; without a remote, locally. Returns the branch's tip."""
    check_branch(root, branch)
    if not remote:
        git(root, ["branch", "--no-track", branch, sha])
        return sha
    ref = f"refs/heads/{branch}"
    try:
        git(root, ["push", "-q", RECEIVE_PACK, f"--force-with-lease={ref}:", "origin", f"{sha}:{ref}"])
    except GitError:
        theirs = tip_of(root, branch, remote)
        if theirs:
            return theirs
        raise
    with suppress(GitError):  # pushed: a later tip_of fetches the ref this would have set
        git(root, ["update-ref", f"refs/remotes/origin/{branch}", sha])
    return sha


def _gone(branch: str, remote: bool) -> RefusedError:
    where = "on origin" if remote else "in this repository"
    return RefusedError(
        f"{branch} is recorded in the plan but not {where}: push it back from a checkout that has it (git push origin "
        f"{branch}); it is never cut again, which would lose the work merged into it"
    )


def _ensure_branch(root: Path | str, branch: str, source: str, remote: bool, *, recorded: bool) -> str:
    """The branch's tip, or `_cut_once` from `source` when it has none yet (a claim that lost its plan write reuses
    its cut). A branch the plan records is never cut again: gone, it is refused."""
    check_branch(root, branch)
    tip = tip_of(root, branch, remote)
    if tip:
        return tip
    if recorded:
        raise _gone(branch, remote)
    return _cut_once(root, branch, source, remote)


def cut_for_claim(root: Path | str, plan: dict[str, Any], node: dict[str, Any]) -> list[str]:
    """The claim of a writer node in a three-level plan (SDD 02 §6 "Claim cuts the branches"), run inside the plan
    write after its fetch: the phase branch from the change branch's head when the phase has none taking node PRs (a
    new `-r<k>` round once every cut merged), the node branch from the phase's tip, both pushed and recorded in the
    plan. Every executor's node branch is cut here: the Copilot cloud agent's own branches are not taken (the Copilot
    surfaces are withdrawn, D-01; owner, 2026-12-18). Returns the notes for the node's agent."""
    remote = has_remote(root)
    entry = current_phase(plan, node["phase"])
    phase_branch = (
        entry["branch"] if entry else phase_branch_name(plan, node["phase"], next_phase_suffix(plan, node["phase"]))
    )
    check_branch(root, phase_branch)
    # the fork is checked on the tip the node would branch from, before anything is pushed: a refused claim cuts nothing
    existing = tip_of(root, phase_branch, remote)
    if entry and not existing:
        raise _gone(phase_branch, remote)
    source = existing or git(root, ["rev-parse", "HEAD"])
    notes = _fork_notes(root, plan, node, phase_branch, source)
    tip = existing or _cut_once(root, phase_branch, source, remote)
    if tip != source:
        # another claim cut the phase first, from its own head: the node branches from that cut
        notes = _fork_notes(root, plan, node, phase_branch, tip)
    if entry is None:
        plan["phases"] = [
            *(plan.get("phases") or []),
            {"phase": node["phase"], "branch": phase_branch, "status": "open"},
        ]
    branch = node.get("branch") or node_branch_name(plan, node["id"])
    _ensure_branch(root, branch, tip, remote, recorded="branch" in node)
    node["branch"] = branch
    return [n.replace("<node branch>", branch) for n in notes]


def _fork_notes(
    root: Path | str, plan: Mapping[str, Any], node: Mapping[str, Any], phase_branch: str, tip: str
) -> list[str]:
    """Carried D-51 (4): every writer parent's merge must be on the tip the node branches from. A parent of the node's
    own phase must be merged into the phase branch, else the claim is refused. A parent of another phase whose phase
    merged into the change branch after this phase was cut is behind the phase's tip: the node is still claimed, and
    its agent first merges the change branch into its node branch, so its own PR brings the merge. A merge whose head
    is not recorded is refused."""
    by_id = {n["id"]: n for n in plan["nodes"]}
    parents: list[Mapping[str, Any]] = []
    for d in node.get("dependsOn") or []:
        p = by_id.get(d)
        if p is None:
            continue
        if p["kind"] == "human-gate":
            parents += [w for g in p.get("dependsOn") or [] if (w := by_id.get(g)) and w["phase"] != node["phase"]]
        else:
            parents.append(p)
    behind: list[str] = []
    for parent in parents:
        if not is_writer_node(plan, parent):
            continue
        own = parent["phase"] == node["phase"]
        merges = (
            [(f"{parent['id']}'s PR", (parent.get("pr") or {}).get("head"))]
            if own
            else [
                (p["branch"], (p.get("pr") or {}).get("head"))
                for p in plan.get("phases") or []
                if p["phase"] == parent["phase"]
            ]
        )
        for what, merged in merges:
            if not merged:
                raise RefusedError(
                    f"{node['id']} cannot be claimed: {what} has no merged head recorded (merge_request records it), "
                    f"so {parent['id']}'s work cannot be found"
                )
            if git_ok(root, ["merge-base", "--is-ancestor", merged, tip]):
                continue
            if own:
                raise RefusedError(
                    f"{node['id']} cannot be claimed: {what} ({parent['id']}) is not merged into {phase_branch}; merge "
                    "it first (merge_request)"
                )
            if not git_ok(root, ["merge-base", "--is-ancestor", merged, "HEAD"]):
                raise RefusedError(
                    f"{node['id']} cannot be claimed: {what} ({parent['id']}) is recorded as merged but its head is "
                    f"not on {plan['branch']}"
                )
            if what not in behind:
                behind.append(what)
    return [
        f"{phase_branch} was cut before {what} merged: {node['id']}'s agent first merges {plan['branch']} into "
        "<node branch>, so its PR brings that merge"
        for what in behind
    ]


def run_of(plan: Mapping[str, Any], node: Mapping[str, Any]) -> int:
    """The node's run number from its branch: 1 for its first (no suffix), `<k>` for `-r<k>`; a re-freeze's `-s<n>` is
    no run."""
    base = node_branch_name(plan, node["id"])
    m = re.fullmatch(rf"{re.escape(base)}-r([1-9][0-9]*)", node.get("branch") or "")
    return int(m.group(1)) if m else 1


def cut_for_reopen(root: Path | str, plan: dict[str, Any], node: dict[str, Any], mode: str, supersede: int = 1) -> None:
    """`plan reopen` of a writer node in a three-level plan (SDD 02 §6 "Changes requested, conflicts", §7; carried D-51
    (1), (3)), run inside the plan write: cuts and pushes the branches the node now works on and records them.
    - `after-merge`: its PR merged and every cut of its phase merged; `<node branch>-r<k>` from a new round `<phase
      branch>-r<j>` cut from the change branch's head. While a cut of its phase is not merged it is refused, naming
      `--conflict`;
    - `conflict`: `<node branch>-r<k>` from its phase's open cut, which holds the node's merged PR (with no PR yet too,
      D-57);
    - `refreeze`: the spec node's `<change branch>--p2-spec-s<n>` from the change branch's head and `<change
      branch>--<spec node>-s<n>` from it; a re-freeze not yet merged is joined (a draft run taken again).
    Every refusal comes before anything is pushed."""
    remote = has_remote(root)
    if mode == "conflict":
        cut = current_phase(plan, node["phase"])
        if cut is None:
            raise RefusedError(
                f"--conflict reopens a node on its phase branch while that phase's PR is open (or its cut is open with "
                f"no PR yet); phase {node['phase']} has no cut open: reopen {node['id']} without --conflict (its fix "
                "goes up through a new round of the phase)"
            )
        check_branch(root, cut["branch"])
        tip = tip_of(root, cut["branch"], remote)
        if not tip:
            raise _gone(cut["branch"], remote)
        merged = (node.get("pr") or {}).get("head")
        if not merged or not git_ok(root, ["merge-base", "--is-ancestor", merged, tip]):
            raise RefusedError(
                f"{node['id']}'s merged PR head is not on {cut['branch']}: --conflict fixes a node on the open phase "
                "branch its PR merged into; reopen it without --conflict once that phase merges"
            )
        branch = node_branch_name(plan, node["id"], f"-r{run_of(plan, node) + 1}")
        _ensure_branch(root, branch, tip, remote, recorded=False)
        node["branch"] = branch
        return
    if mode == "after-merge":
        cut = current_phase(plan, node["phase"])
        if cut is not None:
            raise RefusedError(
                f"{node['id']}'s phase has a cut not merged yet ({cut['branch']}): reopen {node['id']} with --conflict "
                "(its fix goes on a -r<k> branch from that phase branch and reaches the phase's PR)"
            )
    refreeze = mode == "refreeze"
    joined = (
        next(
            (p for p in plan.get("phases") or [] if p["branch"] == phase_branch_name(plan, "2", f"-s{supersede}")), None
        )
        if refreeze
        else None
    )
    if joined is not None and joined["status"] == "merged":
        raise RefusedError(
            f"{joined['branch']} has merged: run freeze with supersede to apply that re-freeze before drafting the next"
        )
    phase_branch = (
        joined["branch"]
        if joined is not None
        else phase_branch_name(plan, "2", f"-s{supersede}")
        if refreeze
        else phase_branch_name(plan, node["phase"], next_phase_suffix(plan, node["phase"]))
    )
    branch = (
        node_branch_name(plan, node["id"], f"-s{supersede}")
        if refreeze
        else node_branch_name(plan, node["id"], f"-r{run_of(plan, node) + 1}")
    )
    check_branch(root, phase_branch)
    check_branch(root, branch)
    tip = _ensure_branch(root, phase_branch, git(root, ["rev-parse", "HEAD"]), remote, recorded=joined is not None)
    if joined is None:
        plan["phases"] = [
            *(plan.get("phases") or []),
            {"phase": "2" if refreeze else node["phase"], "branch": phase_branch, "status": "open"},
        ]
    _ensure_branch(root, branch, tip, remote, recorded=node.get("branch") == branch)
    node["branch"] = branch


@dataclass(frozen=True)
class NodeCheckout:
    """A writer node's pushed node branch, checked out detached where `plan complete` reads it: `path`, its `head`,
    and `not_`, the refs its own commits are not on (its open phase branch, the change branch, the base)."""

    path: Path
    head: str
    not_: tuple[str, ...]


def _not_refs(root: Path, plan: Mapping[str, Any], node: Mapping[str, Any], remote: bool) -> tuple[str, ...]:
    cut = next(
        (p for p in reversed(plan.get("phases") or []) if p["phase"] == node["phase"] and p["status"] != "merged"),
        None,
    )
    refs = []
    for b in (cut["branch"] if cut else None, plan["branch"], plan["baseBranch"]):
        if b and tip_of(root, b, remote):
            refs.append(remote_ref(b, remote))
    return tuple(refs)


@contextmanager
def node_checkout(root: Path, plan: Mapping[str, Any], node: Mapping[str, Any]) -> Iterator[NodeCheckout | None]:
    """The node branch of a three-level writer node, as its run pushed it, checked out detached outside the
    repository for the length of the `with`; None for any other node. Its outputs are committed there by its run
    (the worker, M07), never in this checkout."""
    if not branched_node(plan, node):
        yield None
        return
    branch = node.get("branch")
    if not branch:
        raise RefusedError(f"{node['id']} has no node branch recorded: its claim records it")
    check_branch(root, branch)
    remote = has_remote(root)
    tip = tip_of(root, branch, remote)
    if not tip:
        where = "on origin" if remote else "in this repository"
        raise RefusedError(
            f"{node['id']}'s node branch {branch} is not {where}: its run commits and pushes its outputs there, then "
            "complete it"
        )
    not_ = _not_refs(root, plan, node, remote)
    folder = Path(tempfile.mkdtemp(prefix="sdlc-node-"))
    path = folder / node["id"]
    try:
        # agent-pushed content: checked out with the safe options, as upstream's safeRun
        safe_git(root, ["worktree", "add", "-q", "--detach", str(path), tip])
        yield NodeCheckout(path, tip, not_)
    finally:
        try:
            git(root, ["worktree", "remove", "--force", str(path)])
        except GitError:
            # only when it could not be removed: prune forgets it once its folder is gone (never other worktrees'
            # registrations while they are there)
            shutil.rmtree(folder, ignore_errors=True)
            with suppress(GitError):
                git(root, ["worktree", "prune"])
        shutil.rmtree(folder, ignore_errors=True)


# One state writer at a time per checkout (SDD 02 §6): a lock folder in the repository's git directory holding the
# writer's pid; a lock whose pid is gone is stale and taken over. Writes inside a held lock (this thread) go on.
_held: ContextVar[str | None] = ContextVar("sdlc_state_write_lock", default=None)


def _pid(owner: Path) -> int | None:
    try:
        text = owner.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    # a pid the system could not have (out of range) is no pid
    return int(text) if text.isdigit() and 0 < int(text) < 2**31 else None


def _stale(owner: Path) -> bool:
    """A lock whose owner pid is not alive is stale; one with no pid yet (a writer between its mkdir and its write)
    after 5 s."""
    pid = _pid(owner)
    if pid is None:
        try:
            return time.time() - owner.parent.stat().st_mtime > 5
        except OSError:
            return False  # gone: nothing to take over
    if pid == os.getpid():
        return False  # another thread of this process holds it
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False  # alive, another user's (PermissionError), or not known: waited for (fails closed)
    return False


def _take_over(lock: Path, owner: Path) -> None:
    """Moves a stale lock away, one waiter at a time: under the takeover guard it is judged stale again, so a waiter
    that judged it before another took it over never moves the new writer's lock (nothing makes the lock while the
    stale one is there)."""
    guard = os.open(lock.with_name(f"{lock.name}.takeover"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(guard, fcntl.LOCK_EX)
        if _stale(owner):
            gone = lock.with_name(f"{lock.name}.stale-{os.getpid()}-{secrets.token_hex(4)}")
            with suppress(OSError):
                lock.rename(gone)
                shutil.rmtree(gone, ignore_errors=True)
    finally:
        os.close(guard)  # releases the guard


def with_write_lock[T](root: Path | str, fn: Callable[[], T], *, wait_seconds: float = LOCK_WAIT_SECONDS) -> T:
    """Runs `fn` holding the checkout's state-write lock, waiting up to `wait_seconds` for another writer."""
    common = git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"])
    lock = Path(common) / "harness-state-write.lock"
    if _held.get() == str(lock):
        return fn()
    owner = lock / "owner"
    start = time.monotonic()
    wait = 0.01
    while True:
        try:
            lock.mkdir()
        except FileExistsError:
            if _stale(owner):
                _take_over(lock, owner)
                if not lock.exists():
                    continue
            if time.monotonic() - start > wait_seconds:
                raise RefusedError(
                    f"another sdlc command is writing this change's state ({lock}, pid {_pid(owner) or 'unknown'}): "
                    "wait for it, or remove the lock when no sdlc command runs"
                ) from None
            time.sleep(wait + random.random() / 100)  # noqa: S311 - jitter, not a secret
            wait = min(wait * 2, 0.2)
            continue
        owner.write_text(f"{os.getpid()}\n", encoding="utf-8")
        break
    token = _held.set(str(lock))
    try:
        return fn()
    finally:
        _held.reset(token)
        shutil.rmtree(lock, ignore_errors=True)
