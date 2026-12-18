"""What `plan complete` refuses about a node's outputs once its gates pass, without spending an attempt (carried
DEV-170, DEV-171, owner decision 142; REQ-ORC-003, REQ-GOV-006, REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/src/node-outputs.ts` (`outputProblems`, `untaggedProblems`,
`scopeProblems`, `exportProblems` and their helpers). `plan complete` prefixes each problem with `<node id>: `; a
three-level writer node is read in its node checkout, its own commits those its `not` refs lack (carried D-48). Not
ported: `gitignoreProblems` (carried owner decision 122: `root-files.ts`'s `INIT_GITIGNORE` and
`committedText` are not ported yet, they come with `sdlc init`, PR 8); `touches_diagrams` is gate verify's (carried
DEV-248).
`plan_complete` calls this module, so its helpers are imported where they are used, never at the top (a cycle).
"""

from __future__ import annotations

import os
import posixpath
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json

from sdlc_state.catalogue import Catalogue
from sdlc_state.diagram_export import MANIFEST, MAX_MANIFEST_BYTES, export_check
from sdlc_state.diagram_lint import _JS_SPACE_CLASS, _head
from sdlc_state.errors import RefusedError
from sdlc_state.git import _GIT, _NO_HOOKS, GitError, _own_env, ref_exists
from sdlc_state.node_trailer import messages_of, nodes_named
from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_dag import ActivePlan
from sdlc_state.repo_files import linked_folder, read_regular

type Node = Mapping[str, Any]

_TREE = ["diff-tree", "--root", "--no-commit-id", "--name-only", "-r", "--no-renames", "-z"]
_LINES = re.compile(f"\n{_JS_SPACE_CLASS}*")


def _git(cwd: Path, args: Sequence[str], *, input: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """`sdlc_state.git.git`, read leniently as upstream's Node strings are: a commit message or a path that is not
    UTF-8 is replaced, never a failed read (history is never rewritten, so it could never complete otherwise)."""
    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *_NO_HOOKS, *args],
        cwd=cwd,
        input=None if input is None else input.encode(),
        env={**_own_env(), **(env or {})},
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise GitError(args, done.stderr.decode("utf-8", "replace"))
    return done.stdout.decode("utf-8", "replace").strip()


def _paths(out: str) -> list[str]:
    return [p for p in out.split("\0") if p]


def _state_path(a: ActivePlan, p: str) -> bool:
    """The change's state, never judged here: the harness's own files (`.harness/`) and the register's rendering."""
    from sdlc_state.plan_complete import register_paths

    return p.removeprefix("./").startswith(".harness/") or p in register_paths(a.change_id)


def _own_outputs(root: Path, a: ActivePlan, node: Node) -> list[str]:
    """A node's outputs in this repository (the validator node's register included), the change's state and the
    repository itself left out."""
    from sdlc_state.plan_complete import node_outputs

    return [o for o in node_outputs(a.plan, node) if in_repo(root, o) and not _state_path(a, o)]


def _here(node: Node) -> bool:
    """An agent node of this repository (a node of another repository is judged in its own checkout, carried D-40)."""
    return node.get("kind") == "agent" and node.get("agent") is not None and node.get("repo") is None


def _base_of(root: Path, a: ActivePlan) -> tuple[list[str], str]:
    """The base branch's refs (origin's first) and where the change forked from them: the merge-base with HEAD, or the
    empty tree when the branch shares no history with them."""
    base = a.plan["baseBranch"]
    refs = [r for r in (f"refs/remotes/origin/{base}", f"refs/heads/{base}") if ref_exists(root, r)]
    for r in refs:
        try:
            fork = _git(root, ["merge-base", "HEAD", r])
        except GitError:  # no merge-base with this ref: try the next
            fork = ""
        if fork:
            return refs, fork
    return refs, _git(root, ["hash-object", "-t", "tree", "--stdin"], input="")


def _scope_problems(root: Path, a: ActivePlan, node: Node, catalogue: Catalogue) -> list[str]:
    """Carried DEV-170: the commits of a node whose agent cannot commit (no `git commit` grant) that carry its
    `Harness-Node:` line, on the branch and not on the base, merges aside, change only its outputs; `.harness/` is
    ignored. A path outside counts only while the branch still differs from the fork point there, so a later commit that
    restores it clears the refusal. Build nodes keep their own rule (Departures, carried D-32); untagged commits are
    judged below."""
    from sdlc_state.plan_complete import PATHSPEC_ENV, node_outputs, output_pathspecs

    if not _here(node) or node["phase"] == "5" or node["agent"] in catalogue.committers:
        return []
    outputs = _own_outputs(root, a, node)
    refs, fork = _base_of(root, a)
    log = _git(root, ["log", "-z", "--no-merges", "--format=%H%n%B", "HEAD", *(["--not", *refs] if refs else [])])
    stray: dict[str, list[str]] = {}  # commit → its paths outside the outputs
    for sha, message in messages_of(log).items():
        if node["id"] not in nodes_named(message):
            continue
        # the register is the change's state, never a path to restore
        every = [p for p in _paths(_git(root, [*_TREE, sha])) if not _state_path(a, p)]
        if not every:
            continue
        inside = (
            set(_paths(_git(root, [*_TREE, sha, "--", *output_pathspecs(outputs)], env=PATHSPEC_ENV)))
            if outputs
            else set()
        )
        outside = [p for p in every if p not in inside]
        if outside:
            stray[sha] = outside
    if not stray:
        return []
    # only what the branch still changes there: a path a later commit restored is no longer outside
    named = dict.fromkeys(p for outside in stray.values() for p in outside)
    diff = ["diff", "--name-only", "--no-renames", "-z", fork, "HEAD", "--", *(f":(literal){p}" for p in named)]
    still = set(_paths(_git(root, diff, env=PATHSPEC_ENV)))
    # the outputs as the node declares them (the state ones too), not the subset judged here
    declared = ", ".join(node_outputs(a.plan, node)) or "none"
    problems = []
    for sha, outside in stray.items():
        left = [p for p in outside if p in still]
        if left:
            problems.append(
                f"commit {sha[:7]} (Harness-Node: {node['id']}) changes {', '.join(left)}, outside the node's outputs "
                f"({declared}): its agent's files are committed only after it stops, only its outputs, with its "
                "Harness-Node line; restore those paths to the base branch's content in a new commit, or, when one is "
                "another node's output, stop and report it"
            )
    return problems


def export_problems(root: Path | str, a: ActivePlan, node: Node) -> list[str]:
    """Carried DEV-171: an agent node completes only while every `.drawio` the change touched under its outputs (changed
    since the fork point, committed or not, or new) has PNG and PDF exports current with its source. Diagrams the change
    did not touch are CI's. An unreadable export manifest is refused, not a crash."""
    from sdlc_state.plan_complete import PATHSPEC_ENV, output_pathspecs

    root = Path(root)
    if not _here(node):
        return []
    outputs = _own_outputs(root, a, node)
    if not outputs:
        return []
    _, fork = _base_of(root, a)
    specs = output_pathspecs(outputs)
    touched = [
        *_paths(_git(root, ["diff", "--name-only", "--no-renames", "-z", fork, "--", *specs], env=PATHSPEC_ENV)),
        *_paths(_git(root, ["ls-files", "-z", "--others", "--exclude-standard", "--", *specs], env=PATHSPEC_ENV)),
    ]
    # a link, or a path through a linked folder, is judged (and refused), never skipped as a removed diagram
    drawio = sorted(
        f
        for f in set(touched)
        if f.endswith(".drawio") and (os.path.lexists(root / f) or linked_folder(root, root / f))
    )
    if not drawio:
        return []
    # the manifest beside each diagram's exports: png/ and pdf/ beside the file, or beside its drawio/
    bases = dict.fromkeys(
        posixpath.dirname(posixpath.dirname(f))
        if posixpath.basename(posixpath.dirname(f)) == "drawio"
        else posixpath.dirname(f)
        for f in drawio
    )
    unreadable = [m for m in (posixpath.join(b, MANIFEST) for b in bases) if _unreadable(root, root / m)]
    if unreadable:
        return [f"{m} is not readable" for m in unreadable]
    try:
        export_check(root, drawio)
    except RefusedError as err:
        return [_LINES.sub(" ", str(err))]
    return []


def touches_diagrams(root: Path | str, a: ActivePlan) -> bool:
    """Whether the change touched a `.drawio` at all (since its fork point, committed or not, or new): gate verify runs
    the export check of its complete nodes only then (carried DEV-248), so a verify without diagrams pays two git
    reads."""
    from sdlc_state.plan_complete import PATHSPEC_ENV

    root = Path(root)
    _, fork = _base_of(root, a)
    spec = ":(glob)**/*.drawio"
    reads = (
        ["diff", "--name-only", "--no-renames", "-z", fork, "--", spec],
        ["ls-files", "-z", "--others", "--exclude-standard", "--", spec],
    )
    return any(_paths(_git(root, args, env=PATHSPEC_ENV)) for args in reads)


def _unreadable(root: Path, manifest: Path) -> bool:
    """Whether a manifest that is there is not a JSON object read within its limit: a link (or one in a folder under the
    root), a FIFO or a device is unreadable, never read through."""
    try:
        data = read_regular(manifest, MAX_MANIFEST_BYTES, root=root)
        return data is None or not isinstance(parse_json(data.decode("utf-8", "replace")), dict)
    except FileNotFoundError:
        return False
    except (OSError, DataError):
        return True


def _declares(output: str, p: str) -> bool:
    """Whether a declared output covers `p`, as git's pathspecs read outputs (`output_pathspecs`): a path, which also
    covers what is under it, or a glob (`*` and `?` within a segment, `**` any number of segments), matched whole.
    Segments are matched by a table, never a backtracking pattern."""
    o = re.sub(r"/+$", "", output.removeprefix("./"))
    if not o:
        return False
    if not re.search(r"[*?[]", o):
        return p == o or p.startswith(f"{o}/")

    def seg(g: str, s: str) -> bool:
        # one segment's glob, by a table over (glob position, text position)
        row = [True] + [False] * len(s)
        for c in g:
            nxt = [False] * (len(s) + 1)
            for k in range(len(s) + 1):
                if c == "*":
                    nxt[k] = row[k] or (k > 0 and nxt[k - 1])
                elif k > 0 and row[k - 1] and c in ("?", s[k - 1]):
                    nxt[k] = True
            row = nxt
        return row[len(s)]

    have = p.split("/")
    # whole segments, `**` for any number of them, by the same kind of table
    row = [True] + [False] * len(have)
    for g in o.split("/"):
        nxt = [False] * (len(have) + 1)
        for k in range(len(have) + 1):
            if g == "**":
                nxt[k] = row[k] or (k > 0 and nxt[k - 1])
            elif k > 0 and row[k - 1] and seg(g, have[k - 1]):
                nxt[k] = True
        row = nxt
    return row[len(have)]


PUSHED = (
    "it stays on the pushed node branch, and merge_request refuses the node's PR for it too (every commit of a node "
    "branch carries the line): report it to a person; an agent never rewrites a pushed branch"
)


def _plan_file(a: ActivePlan, p: str) -> bool:
    """The change's plan files `sdlc plan md` writes: never a node's work."""
    return p == f"docs/specs/{a.change_id}/plan.md" or p.startswith(f"docs/specs/{a.change_id}/plan/")


def _untagged_problems(root: Path, a: ActivePlan, node: Node, not_: Sequence[str] | None = None) -> list[str]:
    """Carried owner decision 142: a commit since the node's (first) claim commit, the base branch's commits left out,
    with no `Harness-Node:` line, that changes a path other than the change's state and plan files, refuses, naming the
    commit. A path counts while its content still differs from before the commit, no later commit with the node's line
    changed it (a restore or a redo clears it), no other node declares it (one branch carries every node's commits) and
    it is not one of the change's re-freeze drafts. Merges, the cloud agent's nodes, nodes of another repository and
    build nodes (carried D-32 counts an untagged commit for every build node) are left out.

    In a three-level change (`not_`, carried D-48: the refs a node branch's own commits are not on, read in its node
    checkout `root`) every such commit of the node branch counts, build nodes' too, as merge_request counts it."""
    from sdlc_state.plan_complete import PATHSPEC_ENV, node_outputs

    three = not_ is not None
    if not _here(node) or (node["phase"] == "5" and not three):
        return []
    if node.get("executor") == "copilot-cloud" or (node.get("claim") or {}).get("executor") == "copilot-cloud":
        return []
    if not_ is not None:
        if not not_:
            return []
        span = ["HEAD", "--not", *not_]
    else:
        refs, _ = _base_of(root, a)
        no_base = ["--not", *refs] if refs else []
        subjects = _git(root, ["log", "--first-parent", "--format=%H %s", "HEAD", *no_base]).split("\n")
        claims = [line for line in subjects if f" chore(harness): claim {node['id']} (" in line]
        if not claims:
            return []
        span = [f"{claims[-1].split(' ')[0]}..HEAD", *no_base]
    log = _git(root, ["log", "-z", "--no-merges", "--format=%H%n%B", *span])
    oldest_first = list(reversed(messages_of(log).items()))
    touched: dict[str, list[str]] = {}

    def paths_of(sha: str) -> list[str]:
        if sha not in touched:
            touched[sha] = _paths(_git(root, [*_TREE, sha]))
        return touched[sha]

    # one branch carries every node's commits: a path another node declares is that node's (the commit of its
    # outputs at its completion, a re-freeze's spec files), and the change's re-freeze drafts are freeze's own
    others = [o for n in a.plan["nodes"] if n["id"] != node["id"] for o in node_outputs(a.plan, n)]
    drafts = f"docs/proposals/{a.change_id}/"
    problems = []
    for i, (sha, message) in enumerate(oldest_first):
        if nodes_named(message):
            continue
        changed = [p for p in paths_of(sha) if not _state_path(a, p) and not _plan_file(a, p)]
        if not changed:
            continue
        if three:
            # a node branch carries only its node's commits: each untagged one stays on the pushed branch
            subject = _head(message.split("\n")[0], 72)
            problems.append(
                f'commit {sha[:7]} ("{subject}") has no Harness-Node line and changes {", ".join(changed)}: {PUSHED}'
            )
            continue
        redone = {p for c, m in oldest_first[i + 1 :] if node["id"] in nodes_named(m) for p in paths_of(c)}
        diff = [
            "diff",
            "--name-only",
            "--no-renames",
            "-z",
            f"{sha}^1",
            "HEAD",
            "--",
            *(f":(literal){p}" for p in changed),
        ]
        differs = set(_paths(_git(root, diff, env=PATHSPEC_ENV)))
        left = [
            p
            for p in changed
            if p not in redone
            and p in differs
            and not p.startswith(drafts)
            and not any(_declares(o, p) for o in others)
        ]
        if not left:
            continue
        subject = _head(message.split("\n")[0], 72)
        problems.append(
            f'commit {sha[:7]} ("{subject}") has no Harness-Node line and changes {", ".join(left)}: a node\'s commits '
            "carry its Harness-Node line: restore those paths in a new commit with the line (or redo the change in "
            "one), then complete it again"
        )
    return problems


def output_problems(
    root: Path | str, a: ActivePlan, node: Node, *, catalogue: Catalogue, not_: Sequence[str] | None = None
) -> list[str]:
    """What `plan complete` refuses about a node's outputs once its gates pass (carried DEV-170, DEV-171, owner decision
    142): untagged commits since its claim, its own commits outside its outputs, and stale exports of its diagrams.
    `not_`: a three-level writer node's refs its own commits are not on (its node checkout is `root`)."""
    root = Path(root)
    return [
        *_untagged_problems(root, a, node, not_),
        *_scope_problems(root, a, node, catalogue),
        *export_problems(root, a, node),
    ]
