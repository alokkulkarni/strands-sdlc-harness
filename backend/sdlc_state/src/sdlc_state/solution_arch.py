"""The solution architecture's checks at `plan complete` (carried SDD 02 §13, SDD 07 §6, D-44 (5), (12); REQ-AGT-010,
REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/src/solution-arch.ts` (`solutionArchNode`, `missingBase`,
`firstChangeConflict`, `drawioNodeProblems`, `safeGitEnv`, and the freeze's `architectureCovered` and
`freezeArchitectureProblems`) and `diff-hash.ts` (`baseRefOf`, `forkPoint`, `rawGit`); `lintLine` is
`diagram_lint.lint_line`. `plan complete` refuses a drawio-architect node with `<node id> cannot complete: ` and the
problems joined by `; `, without spending an attempt. gate verify's checks are `postFreezeArchitecture`,
`firstChangeConflict` and `renderProblems` (`post_freeze_architecture`, `render_problems`), with the render hash
(`embeddedPngs`, `renderHash`: `embedded_pngs`, `render_hash`); the render's record is
`evidence.record_solution_render`. The render's run (carried D-44 (13), `docs render` with pandoc and the Playwright
CLI) waits with the draw.io export. `plan_complete` calls this module, so its helpers are imported where they are used,
never at the top (a cycle).
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import stat
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sdlc_state.diagram_lint import lint_drawio_file, lint_line
from sdlc_state.errors import UsageError
from sdlc_state.git import _GIT, SAFE_GIT, GitError, safe_env, safe_git, safe_git_bytes
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.templates import ARCHITECTURE_DIR

__all__ = [
    "ARCHITECTURE_DIR",
    "SOLUTION_DOC",
    "base_ref_of",
    "drawio_node_problems",
    "embedded_pngs",
    "first_change_conflict",
    "fork_point",
    "freeze_architecture_problems",
    "lint_line",
    "missing_base",
    "post_freeze_architecture",
    "render_hash",
    "render_problems",
    "solution_arch_node",
]

SOLUTION_DOC = f"{ARCHITECTURE_DIR}/solution.md"
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_FULL = re.compile(r"[0-9a-f]{40,64}")
# upstream's maxBuffer for the commits after the freeze
_REV_LIST_LIMIT = 64 * 1024 * 1024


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


def _merge_tree(root: Path, parents: Sequence[str]) -> str | None:
    """The tree git makes on its own from a two-parent merge (`merge-tree --write-tree`, which exits 1 on a conflict
    and still prints it), or None when git cannot recompute the merge (a shallow history, an old git). Beyond upstream
    (CLAUDE.md rule 19): attributes come from the empty tree, so a merge driver the change's .gitattributes names never
    runs; git's own merge decides."""
    try:
        empty = safe_git(root, ["hash-object", "-t", "tree", "/dev/null"])
    except GitError:
        return None
    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *SAFE_GIT, f"--attr-source={empty}", "merge-tree", "--write-tree", "--no-messages", *parents],
        cwd=root,
        env=safe_env(),
        capture_output=True,
        check=False,
    )
    tree = re.match(r"[0-9a-f]{40,64}", done.stdout.decode("utf-8", "replace"))
    return tree[0] if done.returncode in (0, 1) and tree else None


def _changes_architecture(root: Path, commit: str, parents: Sequence[str]) -> bool | None:
    """Whether a commit changes docs/architecture/ against every parent (git's TREESAME rule, as SDD 02 §13 applies
    it): a single-parent commit when its diff touches a file there; a merge when its tree there differs from the merge
    git makes on its own (a clean merge of the base does not count; a conflict resolved in the merge, or a hand edit
    folded into it, does). A merge of more than two parents always counts; None when git cannot recompute the merge
    (fail closed)."""
    under = ["--", f"{ARCHITECTURE_DIR}/"]
    if not parents:
        return safe_git(root, ["diff-tree", "-r", "--root", "--name-only", commit, *under]) != ""
    if len(parents) > 2:
        return True
    tree = parents[0] if len(parents) == 1 else _merge_tree(root, parents)
    if tree is None:
        return None
    return safe_git(root, ["diff-tree", "-r", "--name-only", "--no-renames", tree, commit, *under]) != ""


def post_freeze_architecture(root: Path | str, a: ActivePlan) -> list[str]:
    """gate verify's post-freeze check (SDD 02 §7, D-44 (5)): the commits of this change from its latest freeze record
    on (the freeze commit included) that change docs/architecture/ against every parent. The base's own commits are
    not the change's."""
    root = Path(root)
    record = a.plan.get("specFreeze")
    if not solution_arch_node(a.plan) or not record:
        return []
    try:
        blob = safe_git(root, ["rev-parse", "--verify", "--quiet", f"HEAD:{record}"])
    except GitError:
        blob = ""
    if not blob:
        return [
            f"{record} is not in HEAD: restore the freeze record (the post-freeze check is judged from the commit that "
            "wrote it)"
        ]
    # the commit that first wrote the current record's bytes: a later edit and revert of the record does not move it
    anchor = safe_git(root, ["log", "--reverse", "--format=%H", f"--find-object={blob}", "HEAD", "--", record])
    anchor = anchor.split("\n")[0]
    if not _FULL.fullmatch(anchor):
        return [f"{record} is not committed: the freeze record binds the commit after it"]
    base = base_ref_of(root, a.plan["baseBranch"])
    if not base:
        return [missing_base(a.plan["baseBranch"])]
    lines = safe_git(root, ["rev-list", "--parents", "HEAD", "--not", base, f"{anchor}^@"], limit=_REV_LIST_LIMIT)
    changed: list[str] = []
    unknown: list[str] = []
    for line in filter(None, lines.split("\n")):
        commit, *parents = line.split(" ")
        r = _changes_architecture(root, commit, parents)
        if r is None:
            unknown.append(commit)
        elif r:
            changed.append(commit)
    return [
        *(
            f"git cannot recompute merge {c[:12]} to judge whether it changes {ARCHITECTURE_DIR}/: fetch the full "
            "history (git fetch --unshallow) and use git 2.40 or later"
            for c in unknown
        ),
        *(
            f"{c[:12]} changes {ARCHITECTURE_DIR}/ after the freeze: the approval covered the architecture as frozen; "
            "re-freeze: new critic reviews of the solution-arch and spec nodes, a new spec-freeze-approval, then the "
            "re-freeze (--supersede)"
            for c in changed
        ),
    ]


# --- the render (carried D-44 (13)) --------------------------------------------------------------------------------

_EMBED_RULE = f"embed only PNGs under {ARCHITECTURE_DIR}/ (![alt](png/<name>.png))"
# the one form pandoc and this check read alike: no bracket, backslash or backtick in the alt text, a png/ path (in <…>
# or bare) with no space, %, # or ?, and at most a quoted title
_STRICT = re.compile(
    r'!\[[^\[\]\\\n`]*\]\((?:<(png/[A-Za-z0-9._-]+\.png)>|(png/[A-Za-z0-9._-]+\.png))(?:[ \t]+"[^"\n]*")?\)'
)
_IMAGE = re.compile(r"!\[[^\]\n]*\]\(([^)\n]*)\)")
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:", re.IGNORECASE)
# the frontmatter block and the blank line after it (as chain stamp writes it)
_FRONTMATTER = re.compile(r"\A\ufeff?---[ \t]*\r?\n(?:[\s\S]*?\r?\n)?---[ \t]*(?:\r?\n|\Z)(?:\r?\n)?")
_RENDER_FIX = f"render {SOLUTION_DOC} to PDF and DOCX and commit the change's evidence"
# upstream's maxBuffer for a blob the render hashes
_BLOB_LIMIT = 64 * 1024 * 1024


def embedded_pngs(markdown: str) -> dict[str, Any]:
    """The PNGs a markdown document embeds, in order of first use, deduplicated, as repository paths (`{"pngs": …}`);
    or the first embed the render cannot check (`{"problem": …}`): pandoc reads markdown without raw HTML, so markdown
    images are the only embeds. An image form other than `![alt](target)` (a reference image, brackets in the alt
    text), or a target that is a URL, absolute, outside docs/architecture/ or not a PNG. Linear scans."""
    for m in _IMAGE.finditer(markdown):
        raw = m[1].strip()
        target = raw[1 : raw.find(">")] if raw.startswith("<") else (raw.split() or [""])[0]
        # a %, #, ? or backslash is refused outright, so the target needs no decoding (upstream's decodeURI)
        bad = any(c in target for c in "%#?\\") or _SCHEME.match(target) or target.startswith("/")
        p = None if bad else posixpath.normpath(posixpath.join(posixpath.dirname(SOLUTION_DOC), target))
        if not p or not p.startswith(f"{ARCHITECTURE_DIR}/") or not p.lower().endswith(".png"):
            return {"problem": f"{SOLUTION_DOC} embeds {target}: {_EMBED_RULE}"}
    strict = list(_STRICT.finditer(markdown))
    # every image must be in the strict form (a looser one could make pandoc embed another file)
    if len(strict) != markdown.count("!["):
        return {
            "problem": f"{SOLUTION_DOC} has an image the render cannot check: write each as ![alt](png/<name>.png), "
            "with no brackets or backslash in the alt text and no space in the path"
        }
    pngs: list[str] = []
    for m in strict:
        p = f"{ARCHITECTURE_DIR}/{m[1] or m[2]}"
        if p not in pngs:
            pngs.append(p)
    return {"pngs": pngs}


def render_hash(read: Callable[[str], bytes | None]) -> dict[str, Any]:
    """The render hash (`{"hash": …, "pngs": …}`): the first 12 hex digits of the SHA-256 over the markdown's bytes,
    then for each PNG it embeds (in order of first use) a NUL, its repository path, a NUL and its bytes. `read` gives a
    file's bytes (the working tree for the render, HEAD for gate verify); a missing or outside PNG is a problem
    (`{"problem": …}`)."""
    md = read(SOLUTION_DOC)
    if md is None:
        return {"problem": f"{SOLUTION_DOC} is missing"}
    h = hashlib.sha256(md)
    # the body is what pandoc renders: the frontmatter is chain metadata, never read as markdown
    embeds = embedded_pngs(_FRONTMATTER.sub("", md.decode("utf-8", "replace"), count=1))
    if "problem" in embeds:
        return embeds
    for p in embeds["pngs"]:
        data = read(p)
        if data is None:
            return {"problem": f"{SOLUTION_DOC} embeds {p}, which is missing"}
        h.update(b"\0" + p.encode() + b"\0" + data)
    return {"hash": h.hexdigest()[:12], "pngs": embeds["pngs"]}


def _blob_at(root: Path, rev: str, path: str) -> bytes | None:
    """A file's exact bytes at a commit (`cat-file blob`: no filter or textconv), or None when it has none."""
    try:
        return safe_git_bytes(root, ["cat-file", "blob", f"{rev}:{path}"], limit=_BLOB_LIMIT)
    except GitError:
        return None


def render_problems(root: Path | str, a: ActivePlan) -> list[str]:
    """gate verify's render check (carried SDD 02 §13): when the head differs from its merge-base under
    docs/architecture/, the change's evidence holds a PDF and a DOCX named with the head's render hash, both recorded
    and present."""
    from sdlc_state.evidence import solution_renders  # here, not at the top: see the module's note

    root = Path(root)
    base = base_ref_of(root, a.plan["baseBranch"])
    if not base:
        return [missing_base(a.plan["baseBranch"])]
    fork = fork_point(root, base, "HEAD")
    if not fork:
        return [f"HEAD has no merge-base with {a.plan['baseBranch']}"]
    if not safe_git(root, ["diff", "--name-only", "--no-renames", fork, "HEAD", "--", f"{ARCHITECTURE_DIR}/"]):
        return []
    r = render_hash(lambda p: _blob_at(root, "HEAD", p))
    if "problem" in r:
        fix = (
            f"write the solution architecture there (drawio-architect), or keep other files out of {ARCHITECTURE_DIR}/"
            if r["problem"] == f"{SOLUTION_DOC} is missing"
            else _RENDER_FIX
        )
        return [f"{r['problem']}, so its render cannot be checked: {fix}"]
    try:
        recorded = solution_renders(root, a.change_id)
    except UsageError as err:
        return [str(err)]
    folder = f"{CHANGES}/{a.change_id}/evidence/solution-architecture"
    want = [f"{folder}/solution-{r['hash']}.{x}" for x in ("pdf", "docx")]
    missing = [p for p in want if p not in recorded or not (root / p).exists()]
    if not missing:
        return []
    names = " and ".join(posixpath.basename(p) for p in missing)
    return [f"{ARCHITECTURE_DIR}/ changed in this change but its render {names} is not in the evidence: {_RENDER_FIX}"]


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
