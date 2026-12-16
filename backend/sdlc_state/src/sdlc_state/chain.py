"""Chain stamp and the chain artifacts' upstream hashes (REQ-GOV-010; carried SDD 02 §13, D-45).

Ported from sdlc-harness `21adf8c` `packages/cli/src/chain.ts`: `chainStage`, `chainArtifacts`, `chainStamp` and
`staleUpstreams` (its `chainAuthors`, `hashes` and `assertChainMetadata` came with plan md, in `plan_md`). `chain_stamp`
is the orchestrator's typed tool in M06 (D-51 gives it no `sdlc` command); `stale_upstreams` is `gate verify`'s `chain`
check. Messages drop upstream's `harness chain stamp` and `harness intent new` hints (D-51). Beyond upstream: a file
over MAX_FILE_BYTES is reported, never read whole, and a stamp is never written through a linked folder.
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.freeze import _freeze_record
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_md import _with_front, assert_chain_metadata, chain_authors, hashes
from sdlc_state.refreeze_draft import draft_root, draft_target, file_sha256, next_supersede, sha256, strict_frontmatter
from sdlc_state.repo_files import (
    MAX_FILE_BYTES,
    NOT_REGULAR,
    NotRegularError,
    linked_folder,
    no_link,
    read_regular,
    read_text,
)
from sdlc_state.solution_arch import SOLUTION_DOC

# The chain artifacts in a change's spec folder, by name (SDD 02 §13).
_CHAIN_FILES = {
    "intent.md": "intent",
    "requirements.md": "requirements",
    "sdd.md": "sdd",
    "plan.md": "plan",
    "conformance.md": "conformance",
}
_PLAN_NODE = re.compile(r"plan/N[0-9]{2,}-[a-z0-9-]+\.md")
# The frontmatter block and the blank line after it, in either line ending; it ends at a line of its own.
_FRONT = re.compile(r"﻿?---[ \t]*\r?\n(?:[\s\S]*?\r?\n)?---[ \t]*(?:\r?\n|\Z)(?:\r?\n)?")


def chain_stage(change_id: str, path: str) -> str | None:
    """The chain artifact's `stage` of the repository-relative `path`, or None when it is not one: `chain_stamp` stamps
    them and `gate verify` checks their upstreams; any other file (design outputs, ADRs, contracts, notes) is not one,
    whatever its frontmatter says."""
    if path == SOLUTION_DOC:
        return "solution-architecture"  # stamped for the change that wrote it last (D-44 (3))
    spec = f"docs/specs/{change_id}/"
    if not path.startswith(spec):
        return None
    name = path[len(spec) :]
    return _CHAIN_FILES.get(name) or ("plan-node" if _PLAN_NODE.fullmatch(name) else None)


def chain_artifacts(root: Path, change_id: str) -> list[str]:
    """The change's chain artifacts present in the checkout, symbolic links included (listed, never followed)."""
    spec = f"docs/specs/{change_id}"
    plan = root / spec / "plan"
    plans = [f"{spec}/plan/{f}" for f in os.listdir(plan)] if plan.is_dir() and not plan.is_symlink() else []
    named = [*(f"{spec}/{f}" for f in _CHAIN_FILES), *plans, SOLUTION_DOC]
    return sorted(p for p in named if chain_stage(change_id, p) and os.path.lexists(root / p))


def chain_stamp(
    root: Path | str,
    change: str | None,
    cwd: Path | str,
    file: str,
    *,
    catalogue: Catalogue,
    agent: str | None = None,
    run_id: str | None = None,
    author: Sequence[str] = (),
) -> dict[str, Any]:
    """Writes `stage`, `changeId`, `authors` and the `upstream` hashes of SDD 02 §13's table into the frontmatter of the
    active change's `requirements.md`, `sdd.md`, `plan.md` or `plan/<node-id>.md`, or of the solution architecture,
    keeping its other keys and its body. `intent.md` and `conformance.md` are stamped by what writes them. A frozen file
    is stamped in its re-freeze draft (D-45). It does not commit."""
    root = Path(root)
    a = active_plan(root, change)
    spec = f"docs/specs/{a.change_id}"
    # Both sides through realpath (cwd may sit behind a symbolic link), the folder only: a linked file stays itself.
    at = Path(cwd, file)
    real = Path(os.path.realpath(at.parent), at.name)
    path = Path(os.path.relpath(real, os.path.realpath(root))).as_posix()
    draft = draft_target(a.change_id, path)
    stage = chain_stage(a.change_id, draft[1] if draft else path)
    if draft and stage not in ("requirements", "sdd"):
        raise RefusedError(
            f"{path} is not a chain artifact of {a.change_id} in a re-freeze draft "
            f"(requirements.md, sdd.md in {draft[0]})"
        )
    if stage == "intent":
        raise RefusedError(f"{path} is stamped when its intent is written, not by chain stamp")
    if stage == "conformance":
        raise RefusedError(f"{path} is stamped by conformance build, not by chain stamp")
    if not stage:
        raise RefusedError(
            f"{path} is not a chain artifact of {a.change_id} (requirements.md, sdd.md, plan.md, plan/<node-id>.md in "
            f"{spec}, or {SOLUTION_DOC})"
        )
    if not os.path.lexists(root / path):
        raise RefusedError(f"{path} does not exist")
    # D-45: a frozen file is never stamped in place (that would edit it); its re-freeze draft is
    record = a.plan.get("specFreeze")
    frozen = (_freeze_record(a, record) or {}).get("files") if record else {}
    if frozen is None and path.startswith(f"{spec}/"):
        raise RefusedError(f"{record} cannot be read, so {path} may be frozen: restore it first")
    if any(f.lower() == path.lower() for f in frozen or {}):
        target = f"{draft_root(a.change_id)}/supersede-{next_supersede(root, a.change_id)}/{path[len(spec) + 1 :]}"
        raise RefusedError(f"{path} is frozen in {a.change_id}'s spec: stamp its re-freeze draft instead, {target}")
    if (root / path).is_symlink():
        raise RefusedError(f"{path} is a symbolic link: stamp the file itself")
    no_link(root, path, "chain stamp")
    authors = chain_authors(
        root, a, catalogue=catalogue, command="chain stamp", agent=agent, run_id=run_id, author=author
    )
    needed = (
        []
        if stage == "requirements"
        else [f"{spec}/requirements.md"]
        if stage in ("sdd", "solution-architecture")
        else [f"{spec}/requirements.md", f"{spec}/sdd.md"]
    )
    for u in needed:
        if not (root / u).exists():
            raise RefusedError(f"{u} is missing: {path} follows it")
    # SDD 02 §13: the solution architecture follows the writing change's intent (when it has one) and requirements
    ups = (
        [f"{spec}/intent.md"]
        if stage == "requirements"
        else [f"{spec}/intent.md", *needed]
        if stage == "solution-architecture"
        else needed
    )
    # A draft's upstream is the one it will have once applied: the spec folder's paths, hashed from the draft's own
    # file when the draft has it; the solution architecture follows a re-freeze draft's requirements.md (D-45 (1)).
    folder = draft[0] if draft else None
    if not folder and stage == "solution-architecture" and record:
        folder = f"{draft_root(a.change_id)}/supersede-{next_supersede(root, a.change_id)}"
    upstream = _draft_hashes(root, folder, spec, ups) if folder else hashes(root, ups)
    text = read_text(root, path, MAX_FILE_BYTES)
    front = {**strict_frontmatter(text, path), "stage": stage, "changeId": a.change_id, "authors": authors}
    front["upstream"] = upstream
    assert_chain_metadata(path, front)
    body = _FRONT.sub("", text, count=1) if _FRONT.match(text) else text  # the body keeps its bytes
    with open(root / path, "w", encoding="utf-8", newline="") as out:
        out.write(_with_front(front, body))
    return {"path": path, "stage": stage, "upstream": upstream}


def _draft_hashes(root: Path, folder: str, spec: str, ups: Sequence[str]) -> list[dict[str, str]]:
    found = []
    for u in ups:
        own = f"{folder}/{u[len(spec) + 1 :]}"
        src = own if os.path.lexists(root / own) else u
        digest = file_sha256(root, src)
        if digest == "":
            raise RefusedError(f"{src} {NOT_REGULAR}")
        if digest is not None:
            found.append({"path": u, "sha256": digest})
    return found


def _escapes(root: str, target: str) -> bool:
    return os.path.relpath(target, root).split(os.sep)[0] == ".."


def stale_upstreams(root: Path | str, change_id: str) -> list[str]:
    """The chain artifacts of the change whose `upstream` hashes no longer match the files they name (SDD 02 §13), and
    those it cannot trust. Other files under `docs/specs/<change-id>/` are not read."""
    root = Path(root)
    problems: list[str] = []

    def linked(p: str) -> str:
        return f"{p} is a symbolic link: chain artifacts are regular files"

    if (root / f"docs/specs/{change_id}/plan").is_symlink():
        problems.append(linked(f"docs/specs/{change_id}/plan"))
    for path in chain_artifacts(root, change_id):
        if (root / path).is_symlink():
            problems.append(linked(path))
            continue
        try:
            data = read_regular(root / path, MAX_FILE_BYTES, root=root)
        except OSError:  # a linked folder above it (NotRegularError), or a file that cannot be opened
            problems.append(f"{path} {NOT_REGULAR}")
            continue
        if data is None:
            problems.append(f"{path} is over {MAX_FILE_BYTES} bytes")
            continue
        try:
            upstream = strict_frontmatter(data.decode("utf-8"), path).get("upstream")
        except (RefusedError, UnicodeDecodeError):
            problems.append(f"{path} has invalid frontmatter")
            continue
        if upstream is None:
            continue
        if not isinstance(upstream, list) or any(
            not isinstance(u, dict) or not isinstance(u.get("path"), str) or not isinstance(u.get("sha256"), str)
            for u in upstream
        ):
            problems.append(f"{path} has an invalid upstream list: each entry is {{path, sha256}}")
            continue
        problems += [p for u in upstream if (p := _upstream_problem(root, path, u["path"], u["sha256"]))]
    return problems


def _upstream_problem(root: Path, path: str, named: str, expected: str) -> str | None:
    at = expected[:12]
    target = os.path.normpath(os.path.join(root, named))
    if os.path.isabs(named) or _escapes(str(root), target):
        return f"{path} names {named}, which is outside the repository"
    if os.path.islink(target):
        return f"{path} names {named}, which is a symbolic link"
    if not os.path.exists(target):
        return f"{path} names {named} at {at}, which is missing"
    if _escapes(os.path.realpath(root), os.path.realpath(target)):
        return f"{path} names {named}, which is outside the repository"
    if not os.path.isfile(target):
        return f"{path} names {named}, which is not a file"
    if linked_folder(root, Path(target)):  # beyond upstream: a folder link inside the repository is not followed
        return f"{path} names {named}, which is reached through a symbolic link"
    try:
        data = read_regular(Path(target), MAX_FILE_BYTES, root=root)
    except NotRegularError:
        return f"{path} names {named}, which is not a file"
    if data is None:
        return f"{path} names {named}, which is over {MAX_FILE_BYTES} bytes"
    if sha256(data) != expected:
        return f"{path} names {named} at {at}, which has changed: re-stamp it"
    return None
