"""The solution architecture's checks at `plan complete` (carried SDD 02 §13, SDD 07 §6, D-44 (5), (12); REQ-AGT-010,
REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/src/solution-arch.ts` (`solutionArchNode`, `missingBase`,
`firstChangeConflict`, `drawioNodeProblems`, `safeGitEnv`, and the freeze's `architectureCovered` and
`freezeArchitectureProblems`) and `diff-hash.ts` (`baseRefOf`, `forkPoint`, `rawGit`); `lintLine` is
`diagram_lint.lint_line`. `plan complete` refuses a drawio-architect node with `<node id> cannot complete: ` and the
problems joined by `; `, without spending an attempt. Not ported here: gate verify's checks, the render (carried D-44
(13)) and `harness docs render`, which come with their commands.
`plan_complete` calls this module, so its helpers are imported where they are used, never at the top (a cycle).
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sdlc_state.diagram_lint import lint_drawio_file, lint_line
from sdlc_state.git import _GIT, SAFE_GIT, GitError, safe_env, safe_git
from sdlc_state.plan_dag import ActivePlan
from sdlc_state.templates import ARCHITECTURE_DIR

__all__ = [
    "ARCHITECTURE_DIR",
    "SOLUTION_DOC",
    "base_ref_of",
    "drawio_node_problems",
    "first_change_conflict",
    "fork_point",
    "freeze_architecture_problems",
    "lint_line",
    "missing_base",
    "solution_arch_node",
]

SOLUTION_DOC = f"{ARCHITECTURE_DIR}/solution.md"
_COMMIT = re.compile(r"[0-9a-f]{7,40}")


def solution_arch_node(plan: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The plan's solution-arch node: drawio-architect in phase 2 (SDD 02 §13)."""
    return next(
        (
            n
            for n in plan["nodes"]
            if n.get("kind") != "human-gate" and n.get("agent") == "drawio-architect" and n["phase"] == "2"
        ),
        None,
    )


def _raw(root: Path, args: Sequence[str], input: str | None = None) -> str:
    """git with SAFE_GIT and the safe environment, pathspec magic on whatever the environment says (the pathspec
    settings `output_pathspecs` relies on); `input` on stdin when given; raw stdout, read leniently as Node reads it.
    Raises GitError."""
    from sdlc_state.plan_complete import PATHSPEC_ENV

    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *SAFE_GIT, *args],
        cwd=root,
        input=input.encode("utf-8") if input is not None else None,
        env={**safe_env(), **PATHSPEC_ENV},
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise GitError(args, done.stderr.decode("utf-8", "replace"))
    return done.stdout.decode("utf-8", "replace")


def _ok(root: Path, args: Sequence[str]) -> bool:
    try:
        _raw(root, args)
    except GitError:
        return False
    return True


def base_ref_of(root: Path | str, base: str) -> str | None:
    """The base branch as fetched (`refs/remotes/origin/<base>`), else the local branch; None when neither is here."""
    root = Path(root)
    if base.startswith("-") or not _ok(root, ["check-ref-format", "--branch", base]):
        return None
    return next(
        (
            ref
            for ref in (f"refs/remotes/origin/{base}", f"refs/heads/{base}")
            if _ok(root, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
        ),
        None,
    )


def fork_point(root: Path | str, ref: str, commit: str) -> str | None:
    """The merge-base of `ref` and `commit`, or None (no common history, or not a commit here)."""
    if not (_COMMIT.fullmatch(commit) or commit == "HEAD"):
        return None
    try:
        return _raw(Path(root), ["merge-base", ref, commit]).strip() or None
    except GitError:
        return None


def missing_base(branch: str) -> str:
    """The refusal for a base branch that is not in this repository: nothing that compares with it can be judged."""
    return (
        f"{branch} is not here: fetch it (git fetch origin {branch}) so the solution architecture's checks can compare "
        "this change with it"
    )


def first_change_conflict(root: Path | str, plan: Mapping[str, Any]) -> str | None:
    """Two first changes (SDD 02 §13): this change created docs/architecture/solution.md (its merge-base with the base
    has none) while the base has a commit touching docs/architecture/ that the head does not contain."""
    root = Path(root)
    if not solution_arch_node(plan):
        return None
    base_branch = plan["baseBranch"]
    base = base_ref_of(root, base_branch)
    if not base:
        return missing_base(base_branch)
    fork = fork_point(root, base, "HEAD")
    if not fork:
        return f"HEAD has no merge-base with {base_branch}: fetch its history"
    if _has(root, fork) or not _has(root, "HEAD"):
        return None
    ahead = safe_git(root, ["rev-list", "-1", f"HEAD..{base}", "--", f"{ARCHITECTURE_DIR}/"])
    if not ahead:
        return None
    return (
        f"{base_branch} has a commit touching {ARCHITECTURE_DIR}/ ({ahead[:12]}) that this change does not contain, "
        f"and this change created {SOLUTION_DOC}: merge the up-to-date {base_branch} and amend the document instead"
    )


def _has(root: Path, rev: str) -> bool:
    try:
        safe_git(root, ["cat-file", "-e", f"{rev}:{SOLUTION_DOC}"])
    except GitError:
        return False
    return True


def _architecture_covered(root: Path, commit: str | None) -> bool:
    """Whether `commit` is in HEAD's history and nothing under docs/architecture/ changed after it."""
    if not commit or not _COMMIT.fullmatch(commit) or not _ok(root, ["merge-base", "--is-ancestor", commit, "HEAD"]):
        return False
    return safe_git(root, ["rev-list", f"{commit}..HEAD", "--", f"{ARCHITECTURE_DIR}/"]) == ""


def freeze_architecture_problems(
    root: Path | str,
    plan: Mapping[str, Any],
    *,
    approval: str | None,
    spec: str | None,
    arch: str | None,
    arch_passes: bool,
) -> list[str]:
    """The freeze's refusals in a plan with a solution-arch node (SDD 02 §7, D-44 (5)): docs/architecture/ uncommitted,
    or changed after the approval's reviewed commit (`approval`), the solution-arch node's passing review (`arch`) or
    the spec node's passing review (`spec`, None when it has none). The architecture is bound, never frozen."""
    root = Path(root)
    node = solution_arch_node(plan)
    if not node:
        return []
    if safe_git(root, ["status", "--porcelain", "--", f"{ARCHITECTURE_DIR}/"]):
        return [
            f"commit {ARCHITECTURE_DIR}/ before freezing: the approval covers the solution architecture as committed"
        ]
    out: list[str] = []
    if not _architecture_covered(root, approval):
        out.append(f"{ARCHITECTURE_DIR}/ changed after the approval; record a new spec-freeze-approval")
    if not arch_passes:
        out.append(f"{node['id']}'s passing critic review is missing")
    elif not _architecture_covered(root, arch):
        out.append(f"{ARCHITECTURE_DIR}/ changed after {node['id']}'s critic review; record a new review")
    if spec is not None and not _architecture_covered(root, spec):
        out.append(f"{ARCHITECTURE_DIR}/ changed after the spec's critic review; record a new review of the spec")
    return out


def drawio_node_problems(root: Path | str, a: ActivePlan, node: Mapping[str, Any]) -> list[str]:
    """The `.drawio` files under a drawio-architect node's outputs that are uncommitted or differ from the merge-base
    with the base branch, linted; a finding refuses the node's completion. A solution-arch node that created the
    document while the base moved under docs/architecture/ refuses too (SDD 02 §13)."""
    from sdlc_state.plan_complete import output_pathspecs

    root = Path(root)
    if node.get("kind") == "human-gate" or node.get("agent") != "drawio-architect":
        return []
    base_branch = a.plan["baseBranch"]
    base = base_ref_of(root, base_branch)
    if not base:
        return [missing_base(base_branch)]
    out: list[str] = []
    arch = solution_arch_node(a.plan)
    if arch is not None and arch["id"] == node["id"]:
        conflict = first_change_conflict(root, a.plan)
        if conflict:
            out.append(conflict)
    outputs = [o for o in node.get("outputs") or [] if o != ""]
    if not outputs:
        return out
    specs = output_pathspecs(outputs)
    local = _raw(root, ["ls-files", "-z", "--others", "--modified", "--exclude-standard", "--", *specs])
    fork = fork_point(root, base, "HEAD")
    if not fork:
        return [*out, f"HEAD has no merge-base with {base_branch}: fetch its history"]
    committed = _raw(root, ["diff", "--name-only", "-z", "--no-renames", "--diff-filter=d", fork, "HEAD", "--", *specs])
    named = sorted({f for f in [*local.split("\0"), *committed.split("\0")] if f.endswith(".drawio")})
    files: list[str] = []
    for f in named:
        try:
            st = os.lstat(root / f)
        except FileNotFoundError:
            continue  # deleted in the working tree
        if not stat.S_ISREG(st.st_mode):
            out.append(f"{f}: symlink: not linted (commit the diagram itself, not a link)")
        else:
            files.append(f)
    for f in files:
        out += [f"{f}: {lint_line(x)}" for x in lint_drawio_file(root / f)]
    if named and out:
        out.append("fix each finding, export again, commit, then complete the node")
    return out
