"""The plan write (carried SDD 02 §3; REQ-ORC-003, REQ-STA-001): how claim, heartbeat, release, complete, reopen and
extend change plan.json.

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`writePlan`, `writeLocked`). A write happens only on
the change's own branch, never a protected one: fetch and fast-forward to origin, reload the plan, change it, check it,
commit only the plan and the paths the change names, push. A rejected push drops the local commit, restores the files
and starts again from the fetch, so concurrent writers resolve through git; in one checkout, one writer at a time
(`branching.with_write_lock`, carried SDD 02 §6). Git runs without the repository's hooks (the hardened `git()`), as
plan create's does, in both branching models; the person's own config otherwise applies (D-50), so the CLI's commits
are signed when theirs are (upstream's three-level writes turned signing off).
"""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_state.branching import with_write_lock
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import RECEIVE_PACK, GitError, git, git_ok, has_remote
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import ActivePlan, abandoned_problem, active_plan, check_plan, load_plan
from sdlc_state.platform import mapping
from sdlc_state.repo_files import no_link
from sdlc_state.state import fetch_branch, on_origin

MAX_ATTEMPTS = 5
_REJECTED = re.compile(r"rejected|non-fast-forward|fetch first")


@dataclass
class Change[T]:
    """What a mutation of the plan did: the commit's message, what the write returns, the other paths it commits, how
    to undo its own file moves when the commit or push fails, and a refusal raised once the write has landed (a failed
    review still counts its attempt)."""

    message: str
    result: T
    paths: Sequence[str] = ()
    undo: Callable[[], None] | None = None
    refusal: Exception | None = None


def by_id(plan: dict[str, Any], node_id: str) -> dict[str, Any]:
    """The plan's node `node_id`; a node the plan does not have is invalid usage."""
    for n in plan["nodes"]:
        if n["id"] == node_id:
            node: dict[str, Any] = n
            return node
    raise UsageError(f"no node {node_id} in {plan['changeId']}")


def _matches(branch: str, pattern: str) -> bool:
    return branch.startswith(pattern[:-1]) if pattern.endswith("*") else branch == pattern


def _plan_text(plan: dict[str, Any]) -> str:
    return f"{json.dumps(plan, indent=2, ensure_ascii=False)}\n"


def _restore(plan_file: Path, text: bytes, c: Change[Any]) -> None:
    """Puts the plan back as it was before the write, and undoes the change's own file moves."""
    plan_file.write_bytes(text)
    if c.undo:
        c.undo()


def write_plan[T](
    root: Path | str,
    change: str | None,
    mutate: Callable[[ActivePlan], Change[T]],
    *,
    catalogue: Catalogue,
    abandoning: bool = False,
    publish: bool = True,
) -> T:
    """One plan write. `mutate` changes the plan it is given, or raises without writing anything. An abandoned change is
    refused (carried SH-02 §6) unless `abandoning`, plan abandon's own write; without `publish` the write is pushed
    only to a branch origin already has. One writer at a time per checkout."""
    found = active_plan(root, change)
    return with_write_lock(
        found.root, lambda: _write_locked(found, mutate, catalogue=catalogue, abandoning=abandoning, publish=publish)
    )


def _write_locked[T](
    found: ActivePlan,
    mutate: Callable[[ActivePlan], Change[T]],
    *,
    catalogue: Catalogue,
    abandoning: bool,
    publish: bool,
) -> T:
    at = found.root
    first = load_plan(at, found.change_id)
    branch: str = first.plan["branch"]
    current = git(at, ["branch", "--show-current"])
    if current != branch:
        raise RefusedError(
            f"plan writes for {first.change_id} happen only on {branch} (you are on {current or 'a detached HEAD'})"
        )
    protected = mapping(load_config(at).get("git")).get("protectedBranches") or ["main"]
    if any(_matches(branch, p) for p in protected):
        raise RefusedError(f"{branch} is protected (carried D-26)")
    remote = has_remote(at)
    pushes = remote and (publish or on_origin(at, branch))

    for attempt in range(1, MAX_ATTEMPTS + 1):
        if remote and on_origin(at, branch):
            fetch_branch(at, branch)
            theirs = f"refs/remotes/origin/{branch}"
            if git_ok(at, ["merge-base", "--is-ancestor", "HEAD", theirs]):
                git(at, ["merge", "-q", "--ff-only", theirs])
            elif not git_ok(at, ["merge-base", "--is-ancestor", theirs, "HEAD"]):
                raise RefusedError(f"{branch} has diverged from origin; reconcile it first")
        a = load_plan(at, first.change_id)
        problem = None if abandoning else abandoned_problem(at, a.change_id, a.plan)
        if problem:
            raise RefusedError(problem)
        before = git(at, ["rev-parse", "HEAD"])
        no_link(at, a.path, "the plan write")  # never read or written through a link
        plan_file = at / a.path
        plan_before = plan_file.read_bytes()
        c = mutate(a)  # raises without writing anything
        try:
            for p in c.paths:
                no_link(at, p, "the plan write")
        except RefusedError:
            if c.undo:
                c.undo()  # the change's own file moves go back: nothing was written
            raise
        issues = check_plan(a.plan, catalogue)  # a hand-edited plan that breaks a rule is refused here
        if issues:
            if c.undo:
                c.undo()  # the change's own file moves go back: nothing was written
            raise RefusedError(
                f"refusing to write an invalid plan: {'; '.join(f'{i.path} {i.message}' for i in issues)}"
            )

        plan_file.write_text(_plan_text(a.plan), encoding="utf-8")
        known = [a.path]
        try:
            # only this change's paths: what exists now, plus tracked files the change removed
            known = [
                p
                for p in (a.path, *c.paths)
                if (at / p).exists() or git_ok(at, ["ls-files", "--error-unmatch", "--", p])
            ]
            git(at, ["add", "-A", "--", *known])
            git(at, ["commit", "-q", "-m", c.message, "--", *known])
        except BaseException:
            try:
                git(at, ["reset", "-q", "--", *known])  # every path the commit took, never left staged
            except GitError:
                pass  # the index may be what failed; the files are restored either way
            _restore(plan_file, plan_before, c)
            raise
        if pushes:
            try:
                git(at, ["push", "-q", RECEIVE_PACK, "origin", f"HEAD:refs/heads/{branch}"])
            except GitError as err:
                git(at, ["reset", "-q", "--mixed", before])
                _restore(plan_file, plan_before, c)
                if not _REJECTED.search(err.stderr) or attempt == MAX_ATTEMPTS:
                    raise
                time.sleep((20 * attempt + random.randrange(30)) / 1000)  # noqa: S311 - jitter, not a secret
                continue
        if c.refusal:
            raise c.refusal
        return c.result
    raise AssertionError("unreachable: the last attempt returns or raises")  # pragma: no cover
