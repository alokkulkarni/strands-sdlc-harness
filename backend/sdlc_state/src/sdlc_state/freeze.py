"""The spec freeze and the re-freeze (carried SDD 02 §7, §13; D-45; REQ-ORC-002, REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`freeze`, `walk`, `isSpecFile`, `covers`,
`freezeRecord`) and `workspace.ts` (`dependsOnOf`). A library function: D-51 gives `freeze` no `sdlc` command. The
freeze binds to the content that was reviewed and approved: phases 0-2 complete; a passing approval on the freeze node
that counts (the verdict rules and the binding rule re-applied); only spec files in the spec folder; and neither the
approval nor the spec's critic review predates the last commit to the spec. A re-freeze needs `supersede`; the old
record moves to `history/spec-freeze-<n>.json` and the new one names it in `supersedes`. The record and the plan are
written by the plan write, in one commit.

In the regulated profile the approval is read again from GitHub (`approvals.approval_problems`, REQ-GOV-002). Not
carried yet: a `dependsOn` on another repository's file is refused (multi-repository changes, M16). The walk of the spec
folder refuses a symbolic link rather than follow it (stricter than upstream).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.approvals import approval_problems
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.gate_binding import binding_problems
from sdlc_state.git import GitError, git, safe_git
from sdlc_state.github import GitHub
from sdlc_state.governance import governance
from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_dag import CHANGES, ActivePlan, active_plan
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.pr_levels import approval_change
from sdlc_state.refreeze_draft import (
    apply_draft,
    draft_to_apply,
    file_sha256,
    in_place_problems,
    next_supersede,
    sha256,
    spec_files_at_head,
    strict_frontmatter,
    unstage,
)
from sdlc_state.repo_files import MAX_FILE_BYTES, linked_folder, no_link, read_regular, read_text
from sdlc_state.solution_arch import freeze_architecture_problems, solution_arch_node
from sdlc_state.verdicts import read_verdict, requester, verdict_issues

_CHANGE_ID = re.compile(r"CHG-[0-9]{4,}")
_COMMIT = re.compile(r"[0-9a-f]{7,40}")


def spec_folder(change_id: str) -> str:
    return f"docs/specs/{change_id}"


def is_spec_file(change_id: str, path: str) -> bool:
    """The spec files a freeze covers (SDD 02 §7): requirements, SDD, intent, contracts and ADRs."""
    spec = spec_folder(change_id)
    return path in (f"{spec}/requirements.md", f"{spec}/sdd.md", f"{spec}/intent.md") or path.startswith(
        (f"{spec}/contracts/", f"{spec}/adr/")
    )


def _unfrozen(change_id: str, path: str) -> bool:
    """Files in the spec folder written after the freeze, never frozen: `plan.md`, `plan/` and `conformance.md` (SDD 02
    §7, §13), and phase 3's design outputs in `design/` (carried DEV-167; a first freeze refuses them)."""
    spec = spec_folder(change_id)
    return path in (f"{spec}/plan.md", f"{spec}/conformance.md") or path.startswith(
        (f"{spec}/plan/", f"{spec}/design/")
    )


def _frozen_set(change_id: str) -> list[str]:
    spec = spec_folder(change_id)
    return [f"{spec}/requirements.md", f"{spec}/sdd.md", f"{spec}/intent.md", f"{spec}/contracts", f"{spec}/adr"]


def _linked(rel: str) -> RefusedError:
    return RefusedError(f"{rel} is a symbolic link: the spec folder holds only regular files and folders")


def walk(root: Path, rel: str) -> list[str]:
    """Every file below `rel`, repository-relative, sorted by folder. A symbolic link, at `rel`, in a folder above it or
    anywhere below it, is refused, never followed; so is anything that is neither a regular file nor a folder."""
    link = linked_folder(root, root / rel / "-")
    if link:
        raise _linked(link.relative_to(root).as_posix())
    out: list[str] = []

    def visit(at: str) -> None:
        for name in sorted(os.listdir(root / at)):
            p = f"{at}/{name}"
            mode = os.lstat(root / p).st_mode
            if stat.S_ISLNK(mode):
                raise _linked(p)
            if stat.S_ISDIR(mode):
                visit(p)
            elif stat.S_ISREG(mode):
                out.append(p)
            else:
                raise RefusedError(f"{p} is not a regular file: the spec folder holds only regular files and folders")

    if (root / rel).is_dir():
        visit(rel)
    return out


def _hash(root: Path, rel: str) -> str:
    """A spec file's SHA-256, read as data (CLAUDE.md rules 19, 21)."""
    data = read_regular(root / rel, MAX_FILE_BYTES, root=root)
    if data is None:
        raise RefusedError(f"{rel} is over {MAX_FILE_BYTES} bytes: a spec file is kilobytes")
    return sha256(data)


def _covers(root: Path, commit: str | None, change_id: str) -> bool:
    """True when `commit` is in this branch and no later commit touched the frozen set: plan.md, plan/, conformance.md
    and design/ change after the freeze (SDD 02 §13, carried DEV-167)."""
    if not commit or not _COMMIT.fullmatch(commit):
        return False
    try:
        safe_git(root, ["merge-base", "--is-ancestor", commit, "HEAD"])
    except GitError:
        return False
    return safe_git(root, ["rev-list", f"{commit}..HEAD", "--", *_frozen_set(change_id)]) == ""


def _freeze_record(a: ActivePlan, path: str) -> dict[str, Any] | None:
    """The change's freeze record at `path` (in the repository), when it reads as one of this change whose every file
    is a spec file of it (stricter than upstream: a hand-edited path is never read); else None."""
    try:
        record = parse_json(read_text(a.root, path, MAX_FILE_BYTES))
    except (OSError, UnicodeDecodeError, DataError):
        return None
    if not validate_schema("spec-freeze", record).ok or record["changeId"] != a.change_id:
        return None
    files = record["files"]
    plain = all(is_spec_file(a.change_id, p) and ".." not in p.split("/") for p in files)
    return record if plain else None


def depends_on_of(root: Path, spec: str) -> list[dict[str, str]]:
    """`dependsOn` of the change's intent.md and requirements.md frontmatter, each entry once (`workspace.ts`)."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    for f in (f"{spec}/intent.md", f"{spec}/requirements.md"):
        try:
            data = read_regular(root / f, MAX_FILE_BYTES, root=root)
        except FileNotFoundError:
            continue
        if data is None:
            raise RefusedError(f"{f} is over {MAX_FILE_BYTES} bytes: a spec file is kilobytes")
        deps = strict_frontmatter(data.decode("utf-8", "replace"), f).get("dependsOn")
        if deps is None:
            continue
        entries = deps if isinstance(deps, list) else []
        if not isinstance(deps, list) or any(not _dependency(d) for d in entries):
            raise RefusedError(f"{f}: dependsOn is a list of {{changeId, repo, path}}")
        for d in entries:
            out[(d["repo"], d["path"])] = {"changeId": d["changeId"], "repo": d["repo"], "path": d["path"]}
    return list(out.values())


def _dependency(d: object) -> bool:
    if not isinstance(d, dict):
        return False
    path = d.get("path")
    return (
        isinstance(d.get("changeId"), str)
        and _CHANGE_ID.fullmatch(d["changeId"]) is not None
        and isinstance(d.get("repo"), str)
        and isinstance(path, str)
        and path != ""
        and not path.startswith("/")
        and all(seg not in ("", ".", "..") for seg in path.split("/"))
    )


def _no_inputs(root: Path, spec: str) -> None:
    """A spec that depends on another repository's file is not frozen here yet (multi-repository changes)."""
    deps = depends_on_of(root, spec)
    if deps:
        named = ", ".join(f"{d['repo']}'s {d['path']}" for d in deps)
        raise RefusedError(
            f"{spec}'s dependsOn names {named}: a file of another repository is not read by this harness yet "
            "(multi-repository changes): remove dependsOn"
        )


def _review_issues(
    a: ActivePlan, node_id: str | None, v: dict[str, Any], path: str | None, catalogue: Catalogue
) -> list[str]:
    """A critic review's problems under the verdict rules (carried SDD 02 §3, §5), as gate record would judge it."""
    node = next((n for n in a.plan["nodes"] if n["id"] == node_id), None)
    return verdict_issues(a, None, node, v, catalogue=catalogue, file=path)


def freeze(
    root: Path | str, change: str | None = None, *, catalogue: Catalogue, github: GitHub, supersede: bool = False
) -> list[str]:
    """Freezes the active change's spec, or with `supersede` re-freezes it; returns the frozen files. GitHub (D-50) is
    read for the approval in the regulated profile."""
    a0 = active_plan(root, change)
    spec = spec_folder(a0.change_id)
    if git(a0.root, ["status", "--porcelain", "--", spec]):
        raise RefusedError(f"commit the spec in {spec} before freezing it")
    node0 = next((n for n in a0.plan["nodes"] if "spec-freeze-approval" in n["gates"]), None)
    if node0 is None:
        raise RefusedError(f"{a0.change_id} has no freeze node")
    spec_node: str | None = (node0.get("dependsOn") or [None])[0]
    verdicts = f"{CHANGES}/{a0.change_id}/verdicts"
    approval_path = f"{verdicts}/{node0['id']}.spec-freeze-approval.json"
    critic_path = f"{verdicts}/{spec_node}.critic-verdict.json" if spec_node else None

    # runs after the plan write has fetched and fast-forwarded, so the content checked is the content frozen
    def mutate(a: ActivePlan) -> Change[list[str]]:
        root = a.root
        node = by_id(a.plan, node0["id"])
        incomplete = next((d for d in node["dependsOn"] if by_id(a.plan, d)["status"] != "complete"), None)
        if incomplete:
            raise RefusedError(f"freeze comes after {incomplete} is complete")
        approval = read_verdict(root, approval_path)
        if not approval or approval["verdict"] != "pass":
            raise RefusedError(f"freeze needs a passing human spec-freeze-approval verdict on {node['id']}")
        gov = governance(root, a.change_id, a.plan, catalogue=catalogue)
        issues = verdict_issues(a, gov, node, approval, catalogue=catalogue, file=approval_path)
        if not issues and catalogue.is_regulated(gov.profile):
            issues += approval_problems(root, github, approval, *approval_change(a.plan, approval))
        if not issues:  # carried DEV-099: given while the freeze gate waited, and no other node's
            issues += binding_problems(a, node, approval)
        if issues:
            raise RefusedError(f"the approval does not count: {'; '.join(issues)}")
        current = a.plan.get("specFreeze")
        current_hash = file_sha256(root, current) if current and in_repo(root, current) else None
        if current and current_hash is None:
            raise RefusedError(f"the freeze record {current} is missing; restore it before re-freezing")
        if current and not supersede:
            raise RefusedError(f"{a.change_id} is already frozen; use --supersede for a re-freeze")
        critic = read_verdict(root, critic_path) if critic_path else None
        critic_passes = critic is not None and critic["verdict"] == "pass"
        # stricter than upstream (a security review): both reviews pass the verdict rules on every freeze
        critic_issues = _review_issues(a, spec_node, critic, critic_path, catalogue) if critic and critic_passes else []
        draft = None
        if current:
            record = _freeze_record(a, current)
            if record is None:
                raise RefusedError(f"{current} is not a valid freeze record")
            # carried D-45: a re-freeze from an approved draft, every check made before it is copied
            draft = draft_to_apply(
                root,
                change_id=a.change_id,
                spec_node=spec_node,
                approval=approval,
                critic=critic,
                critic_issues=critic_issues,
                record=record["files"],
                frozen_set=_frozen_set(a.change_id),
                is_spec_file=lambda p: is_spec_file(a.change_id, p),
            )
            # carried D-45 (5): without a draft, an edit in place is never re-frozen; the refusal names the draft path
            in_place = (
                []
                if draft
                else in_place_problems(
                    root,
                    a.change_id,
                    record["files"],
                    spec_files_at_head(root, a.change_id),
                    lambda p: is_spec_file(a.change_id, p),
                )
            )
            if in_place:
                raise RefusedError("; ".join(in_place))

        present = walk(root, spec)
        # carried DEV-167: design/ is phase 3's, which follows the freeze: refused on a first freeze, never frozen
        early = [] if current else [p for p in present if p.startswith(f"{spec}/design/")]
        if early:
            raise RefusedError(
                f"{', '.join(early)} is phase 3's design output, written after the freeze: remove it before the first "
                "freeze"
            )
        stray = [p for p in present if not is_spec_file(a.change_id, p) and not _unfrozen(a.change_id, p)]
        if stray:
            raise RefusedError(
                f"{', '.join(stray)} is not a spec file (requirements.md, sdd.md, intent.md, contracts/, adr/) nor "
                "written after the freeze (plan.md, plan/, conformance.md, design/)"
            )
        files = [p for p in present if is_spec_file(a.change_id, p)]
        if f"{spec}/requirements.md" not in files or f"{spec}/sdd.md" not in files:
            raise RefusedError(f"{spec} needs requirements.md and sdd.md before it can be frozen")
        _no_inputs(root, spec)
        stale: list[str] = []
        # a draft is bound to the approval and the review by its commit (draft_to_apply), not by the spec's last commit
        if not draft and not _covers(root, approval.get("reviewedCommit"), a.change_id):
            stale.append("the spec changed after the approval; record a new spec-freeze-approval")
        if not critic_passes:
            stale.append(f"{spec_node}'s passing critic review is missing")
        elif critic_issues:
            stale.append(f"{spec_node}'s critic review does not count: {'; '.join(critic_issues)}")
        elif not draft and not _covers(root, (critic or {}).get("reviewedCommit"), a.change_id):
            stale.append(f"the spec changed after {spec_node}'s critic review; record a new review")
        # carried D-44 (5): the solution architecture is bound by the approval and the reviews, never frozen
        arch = solution_arch_node(a.plan)
        arch_path = f"{verdicts}/{arch['id']}.critic-verdict.json" if arch else None
        arch_review = read_verdict(root, arch_path) if arch_path else None
        if arch and arch_review is not None and arch_review["verdict"] == "pass":
            arch_issues = _review_issues(a, arch["id"], arch_review, arch_path, catalogue)
            if arch_issues:
                stale.append(f"{arch['id']}'s critic review does not count: {'; '.join(arch_issues)}")
        stale += freeze_architecture_problems(
            root,
            a.plan,
            approval=approval.get("reviewedCommit"),
            spec=((critic or {}).get("reviewedCommit") or "") if critic_passes else None,
            arch=(arch_review or {}).get("reviewedCommit"),
            arch_passes=arch_review is not None and arch_review["verdict"] == "pass",
        )
        if stale:
            raise RefusedError("; ".join(stale))

        record_path = f"{CHANGES}/{a.change_id}/spec-freeze.json"
        archived = (
            f"{CHANGES}/{a.change_id}/history/spec-freeze-{next_supersede(root, a.change_id)}.json" if current else None
        )
        for p in (record_path, *([archived] if archived else [])):
            no_link(root, p, "the freeze")  # before the first write: a refused freeze writes nothing
        drafted = {f.target: f.data for f in draft.files} if draft else {}
        frozen = sorted({*files, *drafted}, key=lambda p: p.split("/"))  # the walk's order
        hashes = {p: sha256(drafted[p]) if p in drafted else _hash(root, p) for p in frozen}
        supersedes = f"sha256:{current_hash}" if current else None
        new = {
            "schemaVersion": 1,
            "changeId": a.change_id,
            "files": hashes,
            # carried D-35: the requester recorded at plan create, not the change's own feature.json
            "requestedBy": gov.requester or requester(a) or "unknown",
            "approvedBy": approval["reviewer"]["id"],
            "approvedAt": approval["createdAt"],
            "approvalReference": approval["reviewer"].get("reference"),
            **({"criticVerdict": critic_path} if critic_path else {}),
            **({"supersedes": supersedes} if supersedes else {}),
        }
        if not validate_schema("spec-freeze", new).ok:  # pragma: no cover - every field is shaped by the checks above
            raise RefusedError("refusing to write an invalid freeze record")
        # carried D-45: the draft, as the approval's commit holds it, byte for byte; its folder goes in the same commit
        undo_draft = apply_draft(root, draft, a.change_id) if draft else None

        def undo() -> None:
            """Anything that fails from here on puts the record and the draft back: nothing stays half applied (carried
            D-45)."""
            if archived and current:
                with contextlib.suppress(FileNotFoundError):  # not archived yet
                    (root / archived).replace(root / current)
            else:
                (root / record_path).unlink(missing_ok=True)
            if undo_draft:
                undo_draft()
            # a commit that failed after staging: the record and its archive leave the index too
            unstage(root, [record_path, *([archived] if archived else [])])

        try:
            if archived and current:
                (root / archived).parent.mkdir(parents=True, exist_ok=True)
                (root / current).replace(root / archived)
            (root / record_path).write_text(f"{json.dumps(new, indent=2, ensure_ascii=False)}\n", encoding="utf-8")
        except BaseException:  # pragma: no cover - a write the checks above did not foresee (a full disk)
            undo()
            raise
        a.plan["specFreeze"] = record_path
        message = f"chore(harness): {'re-freeze' if current else 'freeze'} {a.change_id}"
        if draft:
            message = (
                f"{message} from {draft.folder}\n\nThe draft as approved at {draft.commit} "
                f"({approval['reviewer']['id']}, {approval['reviewer'].get('reference') or ''}), copied byte for byte "
                "(carried D-45)."
            )
        return Change(
            message,
            frozen,
            paths=[
                record_path,
                approval_path,
                *([critic_path] if critic_path else []),
                *([archived] if archived else []),
                *(drafted if draft else []),
                *([draft.folder] if draft else []),
            ],
            undo=undo,
        )

    return write_plan(root, change, mutate, catalogue=catalogue)
