"""A change's current traceability and its attachment index, as the conformance register reads them (REQ-GOV-009,
REQ-ORC-005; carried SDD 02 §13).

Ported from sdlc-harness `21adf8c` `packages/cli/src/evidence.ts`: `currentTraceability` and `replacedAttachments`
with the index reader they need (`readIndex`, `validEntry`, `placed`, `planNodes`, `unowned`). The writers
(`evidence attach`, `evidence build`) and the rest of the module come with gate verify and evidence (M04 PR 5).
Upstream's "run harness trace build --out" hints are dropped: trace build is not one of the `sdlc` commands (D-51).
"""

from __future__ import annotations

import re
import stat
from pathlib import Path, PurePosixPath
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import git, git_ok
from sdlc_state.repo_files import MAX_FILE_BYTES, read_text

# The attachment kinds of the evidence-pack schema (`attachments[].kind`).
ATTACHMENT_KINDS = (
    "recipe-log",
    "equivalence-diff",
    "parallel-run-plan",
    "scan-report",
    "sbom",
    "test-report",
    "deploy-record",
    "solution-architecture",
    "delivery-report",
    "other",
)
_ENTRY_KEYS = frozenset({"kind", "path", "description", "replaces"})
_HEAD = re.compile(r"[0-9a-f]{40}")


def _dir_of(change_id: str) -> str:
    return f".harness/changes/{change_id}"


def _read_json(root: Path, path: str) -> Any:
    """A repo-relative JSON file, or None when it cannot be read (a link, or one in a folder under the root, included)
    or parsed."""
    try:
        return parse_json(read_text(root, path, MAX_FILE_BYTES))
    except (OSError, UnicodeDecodeError, DataError):
        return None


def _history_of(change_id: str, kind: str) -> str:
    """Where a kind's replaced copies go (carried DEV-207): out of `evidence/<kind>/`, which holds the current ones."""
    return f"{_dir_of(change_id)}/evidence/history/{kind}/"


def _placed(change_id: str, kind: str, path: str) -> bool:
    """An attachment's place: its kind's folder, or (a replaced copy, carried DEV-207) the kind's history folder."""
    return (
        path.startswith(f"{_dir_of(change_id)}/evidence/{kind}/") or path.startswith(_history_of(change_id, kind))
    ) and ".." not in path


def _node_of(path: str) -> str:
    """A copy's node, as `--node` names it: its file name up to the first dot."""
    return PurePosixPath(path).name.split(".")[0]


def _plan_nodes(root: Path, change_id: str) -> set[str]:
    """The change's node IDs, from its plan (none when it cannot be read: then every copy is some node's, fail
    closed)."""
    plan = _read_json(root, f"{_dir_of(change_id)}/plan.json")
    nodes = plan.get("nodes") if isinstance(plan, dict) else None
    if not isinstance(nodes, list):
        return set()
    return {n["id"] for n in nodes if isinstance(n, dict) and isinstance(n.get("id"), str)}


def _unowned(nodes: set[str], path: str) -> bool:
    """A copy attached without `--node` belongs to no node (its name starts with no node ID of the plan)."""
    return bool(nodes) and _node_of(path) not in nodes


def _valid_entry(root: Path, change_id: str, e: object, nodes: set[str]) -> bool:
    """Whether an index entry is well formed and its copy exists."""
    if not isinstance(e, dict) or not isinstance(e.get("path"), str) or not isinstance(e.get("kind"), str):
        return False
    if any(k not in _ENTRY_KEYS for k in e):
        return False
    if "description" in e and not isinstance(e["description"], str):
        return False
    replaces = e.get("replaces")
    if "replaces" in e and (
        not isinstance(replaces, str)
        or not _placed(change_id, e["kind"], replaces)
        or replaces == e["path"]
        or (_node_of(replaces) != _node_of(e["path"]) and not _unowned(nodes, replaces))
    ):
        return False
    return e["kind"] in ATTACHMENT_KINDS and _placed(change_id, e["kind"], e["path"]) and (root / e["path"]).exists()


def read_index(root: Path | str, change_id: str) -> list[dict[str, Any]]:
    """The change's attachments: the index `evidence/attachments.json` (attachments made on the change's branch) and
    one record per attachment under `evidence/index/<kind>/` (made in node worktrees). A link, a corrupt file, unknown
    keys or a missing copy are refused; so is a replaced copy that is not attached, or one replaced twice."""
    root = Path(root)
    nodes = _plan_nodes(root, change_id)
    index = f"{_dir_of(change_id)}/evidence/attachments.json"
    entries: list[dict[str, Any]] = []
    # never read or later write through a link (the render's rule, for every attachment)
    try:
        st = (root / index).lstat()
    except FileNotFoundError:
        st = None
    if st and not stat.S_ISREG(st.st_mode):  # a link is not a regular file to lstat
        raise UsageError(f"{index} is a link or not a file: restore it from git")
    if st:
        listed = _read_json(root, index)
        if not isinstance(listed, list) or not all(_valid_entry(root, change_id, e, nodes) for e in listed):
            raise UsageError(f"{index} is not a valid attachment list (or a copy is missing); restore it from git")
        entries = listed
    records = f"{_dir_of(change_id)}/evidence/index"
    for kind in ATTACHMENT_KINDS:
        folder = root / records / kind
        if not folder.is_dir():
            continue
        for name in sorted(f.name for f in folder.iterdir() if f.name.endswith(".json")):
            e = _read_json(root, f"{records}/{kind}/{name}")
            if not _valid_entry(root, change_id, e, nodes) or e.get("kind") != kind:
                raise UsageError(
                    f"{records}/{kind}/{name} is not a valid attachment record (or its copy is missing); "
                    "restore it from git"
                )
            entries = [*(x for x in entries if x["path"] != e["path"]), e]
    # carried DEV-195: each replaced copy is an attachment of the change, replaced once (fail closed: never guess)
    by: dict[str, str] = {}
    for e in entries:
        if "replaces" not in e:
            continue
        if not any(x["path"] == e["replaces"] for x in entries):
            raise UsageError(
                f"{e['path']} replaces {e['replaces']}, which is not attached: restore the change's attachment records "
                "from git"
            )
        first = by.get(e["replaces"])
        if first is not None:
            raise UsageError(
                f"{PurePosixPath(e['replaces']).name} is replaced twice, by {first} and {e['path']}: keep the newest "
                "round's record and remove the other's (two rounds were attached apart, e.g. in two worktrees)"
            )
        by[e["replaces"]] = e["path"]
    return entries


def replaced_attachments(root: Path | str, change_id: str) -> set[str]:
    """The change's replaced copies (carried DEV-195), for the gates that read a kind's folder; an invalid index
    refuses."""
    return {e["replaces"] for e in read_index(root, change_id) if "replaces" in e}


def current_traceability(root: Path | str, directory: str, *, under_release: bool = False) -> dict[str, Any] | None:
    """The change's traceability, if built: valid, for a commit in this branch, and current — no change outside
    `.harness/` and `docs/` (what trace build ignores) since it was built. Under a release (carried DEV-114) only valid:
    the head it was built for is gone (merge squashes), and the change PR's own gate verify checked it."""
    root = Path(root)
    path = f"{directory}/traceability.json"
    if not (root / path).exists():
        return None
    t = _read_json(root, path)
    if not isinstance(t, dict) or not validate_schema("traceability", t).ok:
        raise RefusedError(f"{path} is not valid")
    if under_release:
        return t
    head = t["head"]
    if not _HEAD.fullmatch(head) or not git_ok(root, ["merge-base", "--is-ancestor", head, "HEAD"]):
        raise RefusedError(f"{path} is not for this branch (head {head or 'missing'})")
    since = [p for p in git(root, ["diff", "--name-only", head, "HEAD"]).split("\n") if p]
    if any(not p.startswith((".harness/", "docs/")) for p in since):
        raise RefusedError(f"{path} is out of date (code changed after it was built)")
    return t
