"""`sdlc plan md` and a build node's plan file (REQ-ORC-013; carried SDD 02 §13, D-32, owner decisions 11a, 13a, 52).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-md.ts` (`planMd`, `buildNodes`, `buildNodeProblems` and their
readers of the plan file), `plan-dag.ts` (`isPlanBuildNode`, `planFileProblem`, DEV-142) and `chain.ts` (`chainAuthors`,
`hashes`, `assertChainMetadata`). In a three-level plan (carried D-48) a claimed node's plan file is its node branch's,
and `build_node_problems` reads a node branch's own commits (its window); the head `gate verify --node` reads comes with
merge_request (PR 8). `plan claim` refuses a build node with `plan_file_problem`; `plan complete` refuses one with
`build_node_problems`.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from sdlc_core.load import DataError, parse_yaml
from sdlc_core.schemas import validate_schema

from sdlc_state.branching import is_three_level
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import SAFE_GIT, GitError, git, ref_exists, safe_env, safe_git_bytes
from sdlc_state.node_trailer import nodes_named
from sdlc_state.plan_create import load_squad
from sdlc_state.plan_dag import ActivePlan, abandoned_problem, active_plan, is_build_node
from sdlc_state.plan_write import commit_state, on_change_branch
from sdlc_state.repo_files import MAX_FILE_BYTES, NOT_REGULAR, NotRegularError, no_link, read_regular
from sdlc_state.sessions import squad_session

SECTIONS = ("Files", "Order", "Risks", "Proof", "Departures")
REQUIRED = ("Files", "Order", "Risks", "Proof")

# A chain artifact's author: a person's login or an agent session (carried SDD 02 §13, D-27).
type Author = dict[str, str]


def _spec(change_id: str) -> str:
    return f"docs/specs/{change_id}"


def node_file(change_id: str, node_id: str) -> str:
    """A build node's plan file."""
    return f"{_spec(change_id)}/plan/{node_id}.md"


def is_plan_build_node(node: Mapping[str, Any]) -> bool:
    """A build node as `plan md` and `plan complete` judge one (carried SDD 02 §13): phase 5, not a human gate."""
    return is_build_node(node)


def build_nodes(plan: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Build nodes: phase 5's agent nodes; a build node's cross-squad gate is a human gate, no build node."""
    return [n for n in plan["nodes"] if is_plan_build_node(n)]


# --- chain metadata (chain.ts) ----------------------------------------------------------------------------------------


def chain_authors(
    root: Path,
    a: ActivePlan,
    *,
    catalogue: Catalogue,
    command: str,
    agent: str | None = None,
    run_id: str | None = None,
    author: Sequence[str] = (),
) -> list[Author]:
    """Authors for chain metadata until run records exist (carried owner decision 9a): `--agent` with `--run-id` (an
    agent session in the current squad session) and/or `--author @login`."""
    if (not agent) != (not run_id):
        raise UsageError("--agent and --run-id go together (the agent session that wrote it)")
    authors: list[Author] = []
    if agent and run_id:
        squad = a.plan.get("squad") or load_squad(root, catalogue).squad
        authors.append(
            {
                "squadSessionId": squad_session(root, squad),
                "changeId": a.change_id,
                "agent": agent,
                "agentRunId": run_id,
            }
        )
    authors += [{"login": login if login.startswith("@") else f"@{login}"} for login in author]
    if not authors:
        raise UsageError(f"{command} needs its authors: --agent <id> --run-id <id> or --author @login")
    return authors


def hashes(root: Path, paths: Sequence[str]) -> list[dict[str, str]]:
    """`[{path, sha256}]` of the paths that are files now, in the order given. One that is there but is a symbolic link
    (or under one), not a regular file or over MAX_FILE_BYTES is refused, never hashed through (CLAUDE.md rule 21)."""
    found = []
    for p in paths:
        try:
            if stat.S_ISDIR(os.lstat(root / p).st_mode):
                continue  # a folder is no file
            data = read_regular(root / p, MAX_FILE_BYTES, root=root)
        except (FileNotFoundError, NotADirectoryError):
            continue  # not there now
        except NotRegularError as err:
            raise RefusedError(f"{p} {NOT_REGULAR}") from err
        if data is None:
            raise RefusedError(f"{p} is over {MAX_FILE_BYTES} bytes")
        found.append({"path": p, "sha256": hashlib.sha256(data).hexdigest()})
    return found


def assert_chain_metadata(path: str, front: Mapping[str, Any]) -> None:
    """Refuses frontmatter that is not valid chain metadata (schema artifact-frontmatter)."""
    check = validate_schema("artifact-frontmatter", front)
    if not check.ok:
        shown = "; ".join(f"{i.path} {i.message}" for i in check.issues)
        raise RefusedError(f"{path} frontmatter is not valid chain metadata: {shown}")


def _with_front(front: Mapping[str, Any], body: str) -> str:
    """Markdown with YAML frontmatter: the values quoted wherever a plain scalar would read as something else."""
    yaml = YAML(typ="safe", pure=True)
    yaml.default_flow_style = False
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    out = io.StringIO()
    yaml.dump(dict(front), out)
    return f"---\n{out.getvalue()}---\n\n{body}"


def _frontmatter(text: str) -> Mapping[str, Any]:
    """A file's frontmatter, leniently: {} when it has none or it does not read as a mapping."""
    m = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    try:
        front = parse_yaml(m[1]) if m and m[1] else None
    except DataError:
        return {}
    return front if isinstance(front, dict) else {}


# --- plan md ----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlanMd:
    index: str
    written: list[str]
    kept: list[str]
    removed: list[str]


def _fill(template: str, values: Mapping[str, str]) -> str:
    return re.sub(r"\{\{([A-Za-z0-9_]+)\}\}", lambda m: values.get(m[1], ""), template)


def _cell(s: str) -> str:
    """A table cell: a pipe escaped, line breaks (and the spaces around them) one space."""
    return re.sub(r"\s*\r?\n\s*", " ", s.replace("|", "\\|"))


def _template(catalogue: Catalogue, name: str) -> str:
    template = catalogue.templates.get(name)
    if template is None:
        raise UsageError(f"definitions/templates/{name} is not in the catalogue: plan md writes its files from it")
    return template


def plan_md(
    root: Path | str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    agent: str | None = None,
    run_id: str | None = None,
    author: Sequence[str] = (),
) -> PlanMd:
    """`sdlc plan md` (carried SDD 02 §13): `docs/specs/<id>/plan.md`, an index of the build nodes, and one
    `plan/<node-id>.md` per build node with Files, Order, Risks, Proof and an empty Departures, both with chain metadata
    (upstream: requirements.md, sdd.md). Re-running rewrites the index, adds files for new build nodes, removes those
    of dropped nodes, and never touches a node file that exists."""
    a = active_plan(root, change)
    on_change_branch(a)
    at = a.root
    abandoned = abandoned_problem(at, a.change_id, a.plan)
    if abandoned:
        raise RefusedError(abandoned)
    # after plan extend (carried SDD 02 §13): an extended plan has nodes past phase 2
    if not any(re.fullmatch(r"[3-8]", n["phase"]) for n in a.plan["nodes"]):
        raise RefusedError(
            "the plan has no nodes past phase 2: plan md writes the build nodes' plan files once the plan is extended"
        )
    index_template, node_template = _template(catalogue, "plan.md"), _template(catalogue, "plan-node.md")
    authors = chain_authors(at, a, catalogue=catalogue, command="plan md", agent=agent, run_id=run_id, author=author)
    upstream_paths = [f"{_spec(a.change_id)}/requirements.md", f"{_spec(a.change_id)}/sdd.md"]
    for u in upstream_paths:
        if not (at / u).is_file():
            raise RefusedError(f"{u} is missing: plan files follow it")
    upstream = hashes(at, upstream_paths)
    nodes = build_nodes(a.plan)
    index = f"{_spec(a.change_id)}/plan.md"
    index_front = {"stage": "plan", "changeId": a.change_id, "authors": authors, "upstream": upstream}
    assert_chain_metadata(index, index_front)
    rows = (
        "\n".join(
            [
                "| Node | Agent | Does | Plan |",
                "|---|---|---|---|",
                *(
                    f"| {n['id']} | {_cell(n.get('agent') or '—')} | {_cell(n.get('description') or '')} "
                    f"| [plan/{n['id']}.md](plan/{n['id']}.md) |"
                    for n in nodes
                ),
            ]
        )
        if nodes
        else "No build nodes: this plan builds nothing (for example a smoke plan)."
    )
    folder_path = f"{_spec(a.change_id)}/plan"
    for checked in (index, folder_path, *(node_file(a.change_id, n["id"]) for n in nodes)):
        no_link(at, checked, "plan md")  # every check before the first write: a refused run writes nothing
    (at / _spec(a.change_id)).mkdir(parents=True, exist_ok=True)
    body = _fill(index_template, {"changeId": a.change_id, "title": _cell(a.plan.get("title") or ""), "rows": rows})
    (at / index).write_text(_with_front(index_front, body), encoding="utf-8")

    written: list[str] = []
    kept: list[str] = []
    node_front = {"stage": "plan-node", "changeId": a.change_id, "authors": authors, "upstream": upstream}
    for n in nodes:
        path = node_file(a.change_id, n["id"])
        if (at / path).exists():
            kept.append(path)
            continue
        # carried D-48 (SDD 02 §6): a claimed node's plan file belongs to its node branch, where its coder fills it
        if is_three_level(a.plan) and ("branch" in n or "claim" in n):
            continue
        (at / path).parent.mkdir(parents=True, exist_ok=True)
        values = {"nodeId": n["id"], "agent": n.get("agent") or "", "description": n.get("description") or ""}
        (at / path).write_text(_with_front(node_front, _fill(node_template, values)), encoding="utf-8")
        written.append(path)
    # only node plan files (stage plan-node) of dropped nodes go; other notes stay
    removed: list[str] = []
    folder = at / folder_path
    if folder.is_dir():
        ids = {f"{n['id']}.md" for n in nodes}
        for f in sorted(folder.iterdir()):
            if (
                f.name.endswith(".md")
                and f.is_file()
                and f.name not in ids
                and _frontmatter(f.read_text(encoding="utf-8", errors="replace")).get("stage") == "plan-node"
            ):
                f.unlink()
                removed.append(f"{_spec(a.change_id)}/plan/{f.name}")
    # carried D-48 (SDD 02 §6): a three-level change's plan files are committed and pushed on the change branch
    commit_state(at, a.change_id, [index, *written, *removed], "plan files")
    return PlanMd(index, written, kept, removed)


# --- a build node's plan file -----------------------------------------------------------------------------------------

_FENCE = re.compile(r"\s*(```|~~~)")
# `## Files`, `## Files (planned)`: the heading's first word, as upstream's ASCII `\w+\b`
_HEADING = re.compile(r"##\s+([A-Za-z0-9_]+)(?![A-Za-z0-9_])")
_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_ITEM = r"\s*(?:[-*+]|[0-9]+[.)])\s+"
_PATH_ITEM = re.compile(_ITEM + r"(?:`([^`]+)`|(\S+))")
_ANY_ITEM = re.compile(_ITEM + r"(.*)")
_DEPARTED = re.compile(r"`[^`]+`(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)`[^`]+`)*")
_GLOB = re.compile(r"[*?\[\]{}]")


def _sections(text: str) -> dict[str, str]:
    """The plan file's sections (`## Files`, `## Files (planned)` …), CRLF read as LF, fenced code blocks kept inside
    their section, HTML comments (closed or not) and surrounding blank lines removed."""
    out: dict[str, str] = {}
    current: str | None = None
    fenced = False
    for line in re.sub(r"\r\n?", "\n", text).split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
        h = None if fenced else _HEADING.match(line)
        if h:
            current = h[1] if h[1] in SECTIONS else None
            if current:
                out[current] = ""
            continue
        if current:
            out[current] += f"{line}\n"
    return {k: _COMMENT.sub("", v).strip() for k, v in out.items()}


def _filled(text: str | None) -> bool:
    s = _sections(text or "")
    return all(s.get(k, "") != "" for k in REQUIRED)


def _listed(section: str) -> tuple[list[str], list[str]]:
    """The paths of a section's list items (`- \\`path\\`` or `- path`; a directory ends with /) and the lines that are
    not list items of a path."""
    paths: list[str] = []
    stray: list[str] = []
    for line in (x for x in section.split("\n") if x.strip() != ""):
        m = _PATH_ITEM.match(line)
        if m:
            paths.append((m[1] if m[1] is not None else m[2]).strip())
        else:
            stray.append(line.strip())
    return paths, stray


def _departures(section: str) -> list[str]:
    """DEV-205: the paths a Departures item names: its leading list of backticked paths, separated by `,`, `and` or
    `, and`; a path in the reason or in a parenthesis after the list is not departed. An item that does not start with
    a backticked path is read by its first word."""
    out: list[str] = []
    for line in section.split("\n"):
        m = _ANY_ITEM.match(line)
        if m is None:
            continue
        head = _DEPARTED.match(m[1])
        if head:
            out += [p.strip() for p in re.findall(r"`([^`]+)`", head[0])]
        else:
            out += _listed(line)[0]
    return out


_GIT = shutil.which("git") or "git"


def _text(root: Path, args: Sequence[str]) -> str:
    """git's trimmed stdout, read leniently as upstream's Node strings are: bytes that are not UTF-8 (a commit message,
    a path or a blob in another encoding) are replaced, never a failed read. A safe read: what it reads is
    outsider-written. Raises GitError on a non-zero exit."""
    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *SAFE_GIT, *args], cwd=root, env=safe_env(), capture_output=True, check=False
    )
    if done.returncode != 0:
        raise GitError(args, done.stderr.decode("utf-8", errors="replace"))
    return done.stdout.decode("utf-8", errors="replace").strip()


def _blob(root: Path, rev: str, path: str) -> str | None:
    """A file as committed at `rev`; None when it is not a file there."""
    try:
        return _text(root, ["cat-file", "blob", f"{rev}:{path}"])
    except GitError:
        return None


def _committed_file(root: Path, commit: str, path: str) -> bytes | None:
    """The regular file `path` as committed at `commit` (no link, no folder), or None."""
    try:
        if _text(root, ["cat-file", "-t", f"{commit}:{path}"]) != "blob":
            return None
        mode = _text(root, ["ls-tree", "--format=%(objectmode)", commit, "--", path])
        if mode not in ("100644", "100755"):
            return None
        return safe_git_bytes(root, ["cat-file", "blob", f"{commit}:{path}"], limit=MAX_FILE_BYTES + 1)
    except GitError:
        return None


def _fork(root: Path, refs: Sequence[str], head: str = "HEAD") -> str:
    """Where `head` forked from the first of `refs`; "" without one."""
    if not refs:
        return ""
    try:
        return _text(root, ["merge-base", head, refs[0]])
    except GitError:
        return ""


def build_node_problems(
    root: Path | str,
    change_id: str,
    node_id: str,
    base_branch: str,
    build_node_ids: Sequence[str] | None = None,
    not_: Sequence[str] | None = None,
    head: str = "HEAD",
) -> list[str]:
    """Why a build node may not complete yet (carried SDD 02 §13): its plan file has an empty Files, Order, Risks or
    Proof section; its first commit touching a file outside docs/specs/ precedes the commit that filled the plan file;
    or it has an unrecorded departure: a file it changed that Files does not list, or a listed file it did not change,
    with no Departures item naming it exactly (an item may name several, DEV-205). Files takes list items of paths (no
    globs).

    The node's commits are the commits after its first claim commit that the base branch does not have, merge commits
    aside, each against its first parent: a re-claim keeps earlier attempts, worktree commits count however they were
    merged back, and base-branch commits never do (carried owner decision 11a); `.harness/` is ignored. A node claimed
    again after it completed (a re-freeze reopened it) leaves out the commits from its `complete` commit to that claim
    (DEV-181). A commit whose `Harness-Node:` line names another build node of `build_node_ids` (default: this node) is
    theirs, so build nodes can share a branch; an untagged commit, or one naming no build node of the plan, counts for
    every build node, and one naming this node and another counts for both (carried owner decision 13a).

    `not_` (carried D-48, SDD 02 §13): a three-level node's window is its node branch's own commits, those none of
    `not_` has (its phase branch, the change branch, the base), read in its node checkout `root`; its fork from the
    first of them stands for the claim commit, so its plan file was filled at the fork if it was there. `head` other
    than HEAD (M04 PR 8b, gate verify --node): the node branch's head, its plan file read there, not in a checkout."""
    root = Path(root)
    ids = [node_id] if build_node_ids is None else list(build_node_ids)
    path = node_file(change_id, node_id)
    short = f"plan/{node_id}.md"
    if head == "HEAD":
        if not (root / path).is_file():
            return [f"{short} is missing: run sdlc plan md"]
        try:
            data = read_regular(root / path, MAX_FILE_BYTES, root=root)
        except OSError:
            data = None
    else:
        blob = _committed_file(root, head, path)
        if blob is None:
            return [f"{short} is missing at {head[:12]}, or not a regular file there: run sdlc plan md"]
        data = blob if len(blob) <= MAX_FILE_BYTES else None
    if data is None:
        return [f"{short} cannot be read: a symbolic link, not a regular file or over {MAX_FILE_BYTES} bytes"]
    sections = _sections(data.decode("utf-8", "replace"))
    problems = [f"{short} has an empty {k} section" for k in REQUIRED if sections.get(k, "") == ""]
    if problems:
        return problems
    files, stray = _listed(sections.get("Files", ""))
    problems += [
        f"{g}: globs are not supported under Files; list paths (a directory ends with /)"
        for g in files
        if _GLOB.search(g)
    ]
    if stray:
        shown = ", ".join(json.dumps(x, ensure_ascii=False) for x in stray)
        problems.append(f"Files lists paths as list items (- `path`); not: {shown}")
    if problems:
        return problems

    subjects = [] if not_ is not None else _text(root, ["log", "--first-parent", "--format=%H %s", "HEAD"]).split("\n")
    claims = [line for line in subjects if f" chore(harness): claim {node_id} (" in line]
    # the first claim: a re-claim keeps earlier attempts; a node branch's fork from its phase branch stands for it
    if not_ is not None:
        claim = _fork(root, not_[:1], head)
    else:
        claim = claims[-1].split(" ")[0] if claims else ""
    if not claim:
        return [f"no claim commit for {node_id} on this branch"]
    # every commit after the claim that the base branch does not have, merges aside, parents first: worktree commits
    # count however they were merged back; what came from the base never does
    base = [r for r in (f"refs/remotes/origin/{base_branch}", f"refs/heads/{base_branch}") if ref_exists(root, r)]
    listing = [
        "rev-list",
        "--reverse",
        "--topo-order",
        "--no-merges",
        f"{claim}..{head}",
        *(["--not", *base, *(not_ or [])] if base or not_ else []),
    ]
    commits = [c for c in _text(root, listing).split("\n") if c]
    # DEV-181: a node a re-freeze reopened is claimed again; the commits made while it was complete, from its
    # `complete` commit to its next claim (the re-freeze's among them), are not its own
    away: set[str] = set()
    completed: str | None = None
    for line in reversed(subjects):
        sha, _, subject = line.partition(" ")
        if subject == f"chore(harness): complete {node_id}":
            completed = sha
        elif completed and subject.startswith(f"chore(harness): claim {node_id} ("):
            away.update(c for c in _text(root, ["rev-list", f"{completed}..{sha}"]).split("\n") if c)
            completed = None
    # carried owner decisions 13a and 52: a commit naming other build nodes in a `Harness-Node:` line is theirs; a
    # value naming no build node counts as untagged
    mine: list[str] = []
    for c in commits:
        if c in away:
            continue
        named = [x for x in nodes_named(_text(root, ["log", "-1", "--format=%B", c])) if x in ids]
        if not named or node_id in named:
            mine.append(c)
    touched = {
        c: [
            f
            for f in _text(root, ["diff", "--name-only", f"{c}^1", c]).split("\n")
            if f and not f.startswith(".harness/")
        ]
        for c in mine
    }

    # plan first: the plan file was filled at the claim, or by a commit no later than the first code commit
    fill_index = -1 if _filled(_blob(root, claim, path)) else len(mine)
    if fill_index == len(mine):
        fill_index = next((i for i, c in enumerate(mine) if _filled(_blob(root, c, path))), len(mine))
    code_index = next((i for i, c in enumerate(mine) if any(not f.startswith("docs/specs/") for f in touched[c])), None)
    if code_index is not None and code_index < fill_index:
        problems.append(f"first code commit {mine[code_index][:7]} precedes the commit that filled its plan file")

    # departures: what the node changed against what its plan said, unless an item names it exactly; the node's own
    # plan files need no listing either way (DEV-205): listed and left alone is no departure
    own = {path, f"{_spec(change_id)}/plan.md"}
    changed_all = sorted({f for fs in touched.values() for f in fs})
    departed = _departures(sections.get("Departures", ""))

    def covers(entry: str, f: str) -> bool:
        return f.startswith(entry) if entry.endswith("/") else entry == f

    for f in changed_all:
        if f not in own and not any(covers(e, f) for e in files) and not any(covers(d, f) for d in departed):
            problems.append(f"{f} changed but is not under Files or Departures")
    for e in files:
        if e not in own and not any(covers(e, f) for f in changed_all) and not any(covers(d, e) for d in departed):
            problems.append(f"{e} is under Files but the node did not change it")
    return problems


def plan_file_problem(root: Path | str, change_id: str, node: Mapping[str, Any]) -> str | None:
    """DEV-142: why a build node may not be claimed yet, if so: its plan file, which `sdlc plan md` writes once the plan
    is extended (carried SDD 02 §13), is not committed at the branch's HEAD, the base the claim commit goes on. The
    coder fills it after the claim, before its first code commit; this only makes sure the file is there, at its one
    path, before any coder starts. Claim asks it after `claim_refusal`, so a complete node keeps its own refusal."""
    if not is_plan_build_node(node):
        return None
    path = node_file(change_id, node["id"])
    try:
        kind = git(root, ["cat-file", "-t", f"HEAD:{path}"])
    except GitError:
        kind = ""
    if kind == "blob":
        return None
    files = f"{_spec(change_id)}/plan.md and {_spec(change_id)}/plan/"
    return (
        f"{node['id']} is a build node and its plan file {path} is not committed on this branch (carried DEV-142): "
        f"run sdlc plan md --agent orchestrator --run-id <run>, commit {files}, then claim it; its coder fills Files, "
        "Order, Risks and Proof in that file before its first code commit (carried SDD 02 §13); if another checkout "
        "committed it, pull first"
    )
