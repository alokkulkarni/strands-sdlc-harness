"""A change's current traceability and its attachment index, as the conformance register reads them (REQ-GOV-009,
REQ-ORC-005; carried SDD 02 §13).

Ported from sdlc-harness `21adf8c` `packages/cli/src/evidence.ts`: `currentTraceability` and `replacedAttachments` with
the index reader they need (`readIndex`, `validEntry`, `placed`, `planNodes`, `unowned`), and `evidence attach`
(`evidenceAttach`, `replacedEntry`, `toHistory`), the `evidence_attach` library function (the agents' typed tool in M06,
D-51), and the security gate's SARIF reading (`readableSarif`, `sarifScans`, `securityBlockOn`; a profile's floor is its
`securityBlockOn` in `definitions/profiles`). Upstream's "run harness trace build --out" hints are dropped: trace build
is not one of the `sdlc` commands (D-51). Beyond upstream (CLAUDE.md rule 19): attach writes through no folder link,
inside the repository or not, and opens what it writes without following a link.
"""

from __future__ import annotations

import json
import math
import os
import re
import stat
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError, git, git_ok
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import commit_state, on_change_branch
from sdlc_state.repo_files import MAX_FILE_BYTES, linked_folder, read_regular, read_text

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
# Kinds only the harness writes (carried SDD 02 §13, §3): attach refuses them, naming the operation that writes them
_HARNESS_WRITTEN = {"solution-architecture": "docs render", "delivery-report": "delivery verify"}
_REPLACED = re.compile(r"\.replaced-[0-9]+(?=\.[^.]*$|$)")
_ENTRY_KEYS = frozenset({"kind", "path", "description", "replaces"})
_HEAD = re.compile(r"[0-9a-f]{40}")
# the severities a scan's findings are counted in, most severe first (carried SDD 10 §1)
SEVERITIES = ("critical", "high", "medium", "low")
# a security-severity score written as a decimal number (JavaScript's Number of a string, less hex and Infinity)
_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_SECRETS = re.compile(r"gitleaks|trufflehog|secret", re.IGNORECASE)
_SCA = re.compile(r"trivy|snyk|osv|dependency", re.IGNORECASE)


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


def solution_renders(root: Path | str, change_id: str) -> list[str]:
    """The recorded solution-architecture attachments' paths (the render's pair); an invalid index refuses."""
    return [e["path"] for e in read_index(root, change_id) if e["kind"] == "solution-architecture"]


def record_solution_render(root: Path | str, change_id: str, paths: Sequence[str]) -> None:
    """Records the render's new pair (carried SDD 02 §13): the index keeps every other attachment as it was (each still
    valid) and replaces the change's solution-architecture entries, whose earlier copies the render has removed; their
    worktree records go too. Never through a link: the index, the records folder and the folders above them."""
    root = Path(root)
    evidence = f"{_dir_of(change_id)}/evidence"
    _confined(root, evidence, evidence)
    index = f"{evidence}/attachments.json"
    if os.path.lexists(root / index) and not stat.S_ISREG(os.lstat(root / index).st_mode):
        raise UsageError(f"{index} is a link or not a file: restore it from git")
    listed = _read_json(root, index) if os.path.lexists(root / index) else []
    nodes = _plan_nodes(root, change_id)
    others = (
        [e for e in listed if not (isinstance(e, dict) and e.get("kind") == "solution-architecture")]
        if isinstance(listed, list)
        else None
    )
    if others is None or not all(_valid_entry(root, change_id, e, nodes) for e in others):
        raise UsageError(f"{index} is not a valid attachment list (or a copy is missing); restore it from git")
    records = root / evidence / "index/solution-architecture"
    if linked_folder(root, records) is not None:  # beyond upstream (rule 19): nothing is listed or removed through it
        raise UsageError(f"{evidence}/index/solution-architecture is reached through a symbolic link")
    if os.path.lexists(records):
        if not stat.S_ISDIR(os.lstat(records).st_mode):
            raise UsageError(f"{evidence}/index/solution-architecture is a link or not a folder")
        for f in os.listdir(records):
            if not stat.S_ISDIR(os.lstat(records / f).st_mode):  # a record file (unlink never follows a link)
                (records / f).unlink(missing_ok=True)
    added = [
        {
            "kind": "solution-architecture",
            "path": p,
            "description": "the solution architecture rendered by docs render "
            f"({'PDF' if PurePosixPath(p).name.endswith('.pdf') else 'DOCX'})",
        }
        for p in paths
    ]
    _write_json(root, index, [*others, *added])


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


def _record_of(change_id: str, kind: str, file: str) -> str:
    """Where an attachment made in a node worktree is recorded: one file per attachment (REQ-ORC-005)."""
    return f"{_dir_of(change_id)}/evidence/index/{kind}/{file}.json"


def _history_name(name: str, n: int) -> str:
    """A replaced copy's history name: `<name>` with `.replaced-<n>` before its extension (carried DEV-207)."""
    stem, ext = os.path.splitext(name)
    return f"{stem}.replaced-{n}{ext}"


def _original_name(path: str) -> str:
    """The name a history copy had before it was replaced."""
    return _REPLACED.sub("", PurePosixPath(path).name, count=1)


def _inside(root: Path, path: Path | str) -> bool:
    """True when `path`, its links resolved, lies inside the repository root."""
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(root))
    return rel != "." and not os.path.isabs(rel) and rel.split(os.sep)[0] != ".."


def _confined(root: Path, rel: str, label: str) -> None:
    """Refuses a folder `rel` reached through a symbolic link (upstream refused one that resolves outside; beyond
    upstream, CLAUDE.md rule 19, one inside is refused too), then creates it."""
    link = linked_folder(root, root / rel / "_")
    if link is not None:
        if not _inside(root, link):
            raise UsageError(f"{label} resolves outside the repository")
        raise UsageError(f"{label} is reached through a symbolic link")
    (root / rel).mkdir(parents=True, exist_ok=True)


def _write(path: Path, data: bytes) -> None:
    """Writes a regular file, never through a link at `path`."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _write_json(root: Path, rel: str, value: Any) -> None:
    _write(root / rel, f"{json.dumps(value, indent=2, ensure_ascii=False)}\n".encode())


def readable_sarif(path: Path) -> bool:
    """A SARIF report that can be read and counted: a version, and runs whose results and rules are lists (a file that
    cannot be read is never "no findings")."""
    try:
        data = read_regular(path, MAX_FILE_BYTES)
        s = parse_json(data.decode("utf-8")) if data is not None else None
    except (OSError, UnicodeDecodeError, DataError):
        return False

    def listed(v: object) -> bool:
        return v is None or isinstance(v, list)

    def rules(run: dict[str, Any]) -> object:
        tool = run.get("tool")
        driver = tool.get("driver") if isinstance(tool, dict) else None
        return driver.get("rules") if isinstance(driver, dict) else None

    return (
        isinstance(s, dict)
        and isinstance(s.get("version"), str)
        and isinstance(s.get("runs"), list)
        and all(isinstance(r, dict) and listed(r.get("results")) and listed(rules(r)) for r in s["runs"])
    )


def _replaced_entry(
    change_id: str,
    entries: list[dict[str, Any]],
    kind: str,
    node: str | None,
    named: str,
    copy: str,
    same: bool,
    nodes: set[str],
) -> str:
    """The earlier copy `replaces` names (carried DEV-195): its file name under `evidence/<kind>/` or its path, an
    attachment of the change of the same kind and node, not replaced already and not the file being attached."""
    base = PurePosixPath(named).name
    folder = f"{_dir_of(change_id)}/evidence/{kind}"
    hit = next(
        (e for e in entries if e["kind"] == kind and e["path"] == (named if "/" in named else f"{folder}/{named}")),
        None,
    )
    own = next((e for e in entries if e["path"] == copy), None)
    recorded: str | None = own.get("replaces") if own else None
    # carried DEV-207: the same attach again, after its replacement moved the earlier copy to the history, is a repeat
    # (by name or by the path it had), and so is a same-name replacement attached again
    if (
        same
        and recorded is not None
        and (
            (hit is not None and hit["path"] == copy)
            or (hit is None and ("/" not in named or named == f"{folder}/{base}") and _original_name(recorded) == base)
        )
    ):
        return recorded
    if hit is None:
        # a copy already replaced has moved to the history (carried DEV-207): name the one that replaced it
        gone = next(
            (
                e
                for e in entries
                if "replaces" in e
                and e["replaces"].startswith(_history_of(change_id, kind))
                and _original_name(e["replaces"]) == base
            ),
            None,
        )
        if gone:
            raise UsageError(f"{base} is already replaced by {gone['path']}: replace that one")
        raise UsageError(
            f"no {kind} attachment {named} in {change_id}: --replaces names an earlier copy by its file name in "
            f"evidence/{kind}/"
        )
    hit_name = PurePosixPath(hit["path"]).name
    copy_name = PurePosixPath(copy).name
    if not hit_name.startswith(f"{node}.") and not _unowned(nodes, hit["path"]):
        raise UsageError(
            f"{hit_name} is not {node}'s: a report replaces one of its own node (or one attached without --node)"
        )
    # carried DEV-207: a different file under the same name replaces it; the identical file is not its own replacement
    if hit["path"] == copy and same:
        raise UsageError("--replaces names the file being attached: name the earlier copy")
    # the same attach again is a repeat; a replaced copy never replaces its successor (a cycle would hide both)
    replaced_by = next((e for e in entries if e.get("replaces") == copy), None)
    if replaced_by:
        raise UsageError(f"{copy_name} is replaced by {replaced_by['path']}: attach a newer report replacing that one")
    if hit["path"] != copy and recorded is not None and recorded != hit["path"]:
        raise UsageError(
            f"{copy_name} already replaces {_original_name(recorded)} ({recorded}): a recorded replacement is not "
            f"moved (attach a newer report replacing {copy_name})"
        )
    later = next((e for e in entries if e.get("replaces") == hit["path"] and e["path"] != copy), None)
    if later:
        raise UsageError(f"{hit_name} is already replaced by {later['path']}: replace that one")
    return str(hit["path"])


def _to_history(root: Path, change_id: str, kind: str, entries: list[dict[str, Any]], path: str) -> str:
    """Carried DEV-207: moves a replaced copy to `evidence/history/<kind>/<name>.replaced-<n><ext>` (the first `n`
    free) and its record with it: a node worktree's own record file is renamed to the new name, an entry of the shared
    index is re-pointed. Returns the copy's new path."""
    folder = _history_of(change_id, kind)
    _confined(root, folder.rstrip("/"), f"evidence/history/{kind}/")
    name = PurePosixPath(path).name

    def taken(p: str) -> bool:
        other = PurePosixPath(p).name
        return (
            os.path.lexists(root / p)
            or any(e["path"] == p or PurePosixPath(e["path"]).name == other for e in entries)
            or os.path.lexists(root / _record_of(change_id, kind, other))
        )

    n = 1
    while taken(f"{folder}{_history_name(name, n)}"):
        n += 1
    moved = f"{folder}{_history_name(name, n)}"
    record = _record_of(change_id, kind, name)
    own = _read_json(root, record)
    os.rename(root / path, root / moved)
    if isinstance(own, dict) and own.get("path") == path:
        _write_json(root, _record_of(change_id, kind, PurePosixPath(moved).name), {**own, "path": moved})
        (root / record).unlink()
    else:
        index = f"{_dir_of(change_id)}/evidence/attachments.json"
        listed = _read_json(root, index)
        listed = listed if isinstance(listed, list) else []
        _write_json(root, index, [{**e, "path": moved} if e.get("path") == path else e for e in listed])
    return moved


def evidence_attach(
    root: Path | str,
    change: str | None,
    *,
    kind: str,
    path: str,
    description: str | None = None,
    cwd: Path | str | None = None,
    node: str | None = None,
    replaces: str | None = None,
) -> dict[str, Any]:
    """`evidence attach` (carried SDD §4.1): copies a report from inside the repository into
    `.harness/changes/<id>/evidence/<kind>/` and records it, in `evidence/attachments.json` on the change's branch, or
    in its own record under `evidence/index/<kind>/` in a node worktree, so parallel nodes never write the same file
    (REQ-ORC-005). With `node`, the copy is named `<node-id>.<file>` (unless it starts so), which is how tests-red-first
    finds a node's reports (REQ-AGT-007). The path is resolved from `cwd`; a file outside the repository (through a link
    too), a folder and a scan report that is not SARIF are refused, and a different file of the same name never
    overwrites a copy. With `replaces` (carried DEV-195), a later round's report names the earlier copy of its node and
    kind; the earlier copy moves to `evidence/history/<kind>/` with its record (carried DEV-207). Returns the entry."""
    if replaces is not None and node is None:
        raise UsageError("--replaces needs --node: a report replaces an earlier one of the same node and kind")
    a = active_plan(root, change)
    on_change_branch(a)
    root = a.root
    nodes = {n["id"] for n in a.plan["nodes"]}
    if node is not None and node not in nodes:
        raise UsageError(f"no node {node} in {a.change_id}")
    writer = _HARNESS_WRITTEN.get(kind)
    if writer:
        raise UsageError(f"attachments of kind {kind} are written by {writer}, not attached")
    if kind not in ATTACHMENT_KINDS:
        allowed = ", ".join(k for k in ATTACHMENT_KINDS if k not in _HARNESS_WRITTEN)
        raise UsageError(f"unknown attachment kind {kind} (one of {allowed})")
    given = Path(path) if os.path.isabs(path) else Path(cwd if cwd is not None else root) / path
    if not os.path.exists(given):
        raise UsageError(f"{path} not found")
    if not _inside(root, given):
        raise UsageError(f"{path} is outside the repository; attach only files from the change")
    real = Path(os.path.realpath(given))
    if not real.is_file():
        raise UsageError(f"{path} is not a regular file")
    if kind == "scan-report" and not readable_sarif(real):
        raise UsageError(
            f"{path} is not a SARIF report; scan reports are attached as SARIF 2.1.0 (an image's Trivy JSON report "
            "comes with the delivery node, M10)"
        )
    entries = read_index(root, a.change_id)
    folder = f"{_dir_of(a.change_id)}/evidence/{kind}"
    _confined(root, folder, f"evidence/{kind}/")
    name = real.name if node is None or real.name.startswith(f"{node}.") else f"{node}.{real.name}"
    copy = f"{folder}/{name}"
    try:
        st = (root / copy).lstat()
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise UsageError(f"{copy} is a symbolic link or not a regular file; remove it before attaching")
    data = real.read_bytes()
    same = st is None or (root / copy).read_bytes() == data
    # a repeat without `replaces` keeps the recorded replacement (it never makes the earlier round current again)
    own = next((e for e in entries if e["path"] == copy), None)
    replaced = (
        (own.get("replaces") if own else None)
        if replaces is None
        else _replaced_entry(a.change_id, entries, kind, node, replaces, copy, same, nodes)
    )
    if not same and replaced != copy:
        raise UsageError(
            f"evidence/{kind}/ already holds a different {name}; a later round's report of the same node replaces it: "
            f"attach it with --replaces {name}"
        )
    try:
        branch = git(root, ["branch", "--show-current"])
    except GitError:
        branch = ""
    worktree = branch != a.plan["branch"]
    record = _record_of(a.change_id, kind, name)
    if worktree:
        _confined(root, f"{_dir_of(a.change_id)}/evidence/index/{kind}", f"evidence/index/{kind}/")
        if (root / record).is_symlink():
            raise UsageError(f"{record} is a symbolic link; remove it before attaching")
    # carried DEV-207: the replaced copy moves to the kind's history, its record with it
    if replaced is not None and replaces is not None and not replaced.startswith(_history_of(a.change_id, kind)):
        replaced = _to_history(root, a.change_id, kind, entries, replaced)
        entries = read_index(root, a.change_id)
    _write(root / copy, data)
    entry: dict[str, Any] = {"kind": kind, "path": copy}
    if description:
        entry["description"] = description
    if replaced:
        entry["replaces"] = replaced
    if worktree:  # a node worktree: its own record, never the shared index (REQ-ORC-005)
        _write_json(root, record, entry)
        return entry
    # the shared index keeps only what was attached on the branch; worktree records stay in their own files
    shared = [
        e
        for e in entries
        if e["path"] != copy
        and not os.path.lexists(root / _record_of(a.change_id, e["kind"], PurePosixPath(e["path"]).name))
    ]
    _write_json(root, f"{_dir_of(a.change_id)}/evidence/attachments.json", [*shared, entry])
    # carried D-48 (SDD 02 §6): a three-level change's evidence is committed and pushed on the change branch
    commit_state(root, a.change_id, [f"{_dir_of(a.change_id)}/evidence"], f"attach {PurePosixPath(copy).name}")
    return entry


def _at(value: object, *keys: str) -> Any:
    """`value[k1][k2]…`, or None where a step is not an object (JavaScript's optional chaining)."""
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _first(*values: object) -> Any:
    """The first value that is not None (JavaScript's `??`)."""
    return next((v for v in values if v is not None), None)


def _objects(value: object) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _score(raw: object) -> float | None:
    """A security-severity score: a finite number, or a string that writes one; anything else (a bool, "nan", "inf",
    "1_0") is no score, so the level counts."""
    if isinstance(raw, str) and _NUMBER.fullmatch(raw.strip()):
        raw = float(raw)
    if isinstance(raw, int | float) and not isinstance(raw, bool) and math.isfinite(raw):
        return float(raw)
    return None


def sarif_scans(root: Path | str, path: str, block_on: Sequence[str]) -> list[dict[str, Any]]:
    """Each run of the SARIF report at `path`: its tool, the tool's kind, its findings by severity and how many of them
    are at `block_on` (carried SDD 10 §1). A result counts unless it is no failure, every suppression of it is
    accepted, it is gone since the baseline or its level is none; a security-severity score (≥9 critical, ≥7 high, ≥4
    medium) decides its severity, else its level (error high, note low, else medium). A report that cannot be read
    has no runs: the security gate refuses it first (`readable_sarif`)."""
    sarif = _read_json(Path(root), path)
    out = []
    for run in _objects(_at(sarif, "runs")):
        counts = dict.fromkeys(SEVERITIES, 0)
        declared = _at(run, "tool", "driver", "rules")
        rules = declared if isinstance(declared, list) else []  # unfiltered, so ruleIndex points at the right rule
        by_id: dict[str, Any] = {}  # by id once, the first rule winning (linear in results and rules)
        for x in _objects(rules):
            if isinstance(x.get("id"), str):
                by_id.setdefault(x["id"], x)
        for r in _objects(run.get("results")):
            suppressions = _objects(r.get("suppressions"))
            if (
                ("kind" in r and r["kind"] != "fail")
                or (suppressions and all(x.get("status", "accepted") == "accepted" for x in suppressions))
                or r.get("baselineState") == "absent"
            ):
                continue
            rule_id = _first(r.get("ruleId"), _at(r, "rule", "id"))
            index = _first(r.get("ruleIndex"), _at(r, "rule", "index"))
            in_range = isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(rules)
            if rule_id is not None:  # an id is looked up by id alone, as upstream's Map (a non-string finds none)
                rule = by_id.get(rule_id) if isinstance(rule_id, str) else None
            else:
                rule = rules[index] if in_range else None
            level = _first(r.get("level"), _at(rule, "defaultConfiguration", "level"), "warning")
            if level == "none":
                continue
            raw = _first(_at(r, "properties", "security-severity"), _at(rule, "properties", "security-severity"))
            score = None if raw == "" else _score(raw)
            if score is not None:
                counts["critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4 else "low"] += 1
            else:
                counts["high" if level == "error" else "low" if level == "note" else "medium"] += 1
        name = _at(run, "tool", "driver", "name")
        tool = name if isinstance(name, str) and name else "unknown"
        kind = "secrets" if _SECRETS.search(tool) else "sca" if _SCA.search(tool) else "sast"
        blocking = sum(counts.get(s, 0) for s in block_on)
        out.append({"tool": tool, "kind": kind, "blocking": blocking, **counts, "report": path})
    return out


def security_block_on(catalogue: Catalogue, profile: str | None, configured: Sequence[str] | None = None) -> list[str]:
    """The severities that block a passing security verdict: the profile's floor (`securityBlockOn`; the regulated
    profile's for a profile this harness does not know, failing closed), raised by what the repository's
    `security.blockOn` adds, in severity order (carried DEV-215)."""
    floors = catalogue.security_block_on
    floor = floors.get(profile or "", floors.get("regulated", SEVERITIES))
    named = {*floor, *(configured or ())}
    return [s for s in SEVERITIES if s in named]
