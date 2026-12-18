"""`plan reopen` (carried SDD 02 §3, DEV-209; REQ-ORC-004): a person reopens a complete node for a follow-up fix.

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`reopen`, `dependantsOf`). The node's verdicts move
to `verdicts/history/<node>.<gate>.superseded-<n>.json` (archived, never deleted; numbered on), it is pending again with
its attempts kept, and the plan's commit records the reason on one line, so no trailer is ever written. Refused: a node
that is not complete, a human gate (approved again, never reopened) and a phase 0-2 node once the spec is frozen. The
nodes depending on it that are complete stay complete: they are returned, so the person reopens them too when they
reviewed its earlier work. `sdlc plan reopen` checks that a person runs it (PR 8). The three-level reopen is PR 7b's;
pausing a build node's delivery node comes with delivery nodes (M10).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.repo_files import no_link

# the longest reason `plan reopen` records: one line of the plan's history
REOPEN_REASON_MAX = 200


@dataclass(frozen=True)
class Reopened:
    node: dict[str, Any]
    # where its verdicts went
    superseded: list[str]
    # the complete nodes that depend on it, directly or through others
    dependants: list[str]
    reason: str


def reason_line(reason: str) -> str:
    """One line of history: control characters become spaces, and runs of white space one space."""
    plain = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in reason)
    return re.sub(r"\s+", " ", plain).strip()


def dependants_of(plan: Mapping[str, Any], node_id: str) -> list[Mapping[str, Any]]:
    """The nodes that depend on `node_id`, directly or through others."""
    out: dict[str, Mapping[str, Any]] = {}

    def walk(parent: str) -> None:
        for n in plan["nodes"]:
            if n["id"] not in out and parent in (n.get("dependsOn") or []):
                out[n["id"]] = n
                walk(n["id"])

    walk(node_id)
    return list(out.values())


def _next_number(history: Path, prefix: str) -> int:
    taken = [
        int(m.group(1))
        for f in (history.iterdir() if history.is_dir() else ())
        if (m := re.fullmatch(rf"{re.escape(prefix)}([0-9]+)\.json", f.name))
    ]
    return max(taken, default=0) + 1


def reopen(root: Path | str, node_id: str, reason: str, *, catalogue: Catalogue, change: str | None = None) -> Reopened:
    """Reopens the complete node `node_id` for the follow-up fix `reason`."""
    line = reason_line(reason)
    if not line:
        raise UsageError("--reason says why the node is reopened, in one line: the follow-up fix")
    if len(line) > REOPEN_REASON_MAX:
        raise UsageError(
            f"--reason is {len(line)} characters; keep it to {REOPEN_REASON_MAX}, one line (the detail goes in the "
            "fix's commits or its PR)"
        )

    def mutate(a: ActivePlan) -> Change[Reopened]:
        node = by_id(a.plan, node_id)
        if node.get("kind") == "human-gate":
            raise RefusedError(f"{node_id} is a human gate: it is approved again, never reopened")
        if node["status"] != "complete":
            raise RefusedError(
                f"{node_id} is {node['status']}: only a complete node is reopened (a running one is fixed in its run)"
            )
        if a.plan.get("specFreeze") and node["phase"] in ("0", "1", "2"):
            raise RefusedError(
                f"{node_id} is phase {node['phase']}, under the spec freeze: the frozen spec changes by a re-freeze (a "
                f"draft in docs/proposals/{a.change_id}/, reviewed and approved), not by reopening its node"
            )
        verdicts = f"{CHANGES}/{a.change_id}/verdicts"
        history = a.root / verdicts / "history"
        moves = []
        for gate in node["gates"]:
            src = f"{verdicts}/{node_id}.{gate}.json"
            if (a.root / src).is_file():
                prefix = f"{node_id}.{gate}.superseded-"
                moves.append((src, f"{verdicts}/history/{prefix}{_next_number(history, prefix)}.json"))
        for _, dst in moves:
            no_link(a.root, dst, "plan reopen")  # before the first move: a refused reopen moves nothing
        if moves:
            history.mkdir(parents=True, exist_ok=True)
        for src, dst in moves:
            (a.root / src).replace(a.root / dst)

        def undo() -> None:
            for src, dst in moves:
                (a.root / dst).replace(a.root / src)

        node["status"] = "pending"
        node.pop("claim", None)
        node.pop("blockedReason", None)
        dependants = [d["id"] for d in dependants_of(a.plan, node_id) if d["status"] == "complete"]
        return Change(
            f"chore(harness): reopen {node_id}: {line}",
            Reopened(node, [dst for _, dst in moves], dependants, line),
            paths=[p for move in moves for p in move],
            undo=undo,
        )

    return write_plan(root, change, mutate, catalogue=catalogue)
