"""A review's sessions from the agent-session hook's records (carried DEV-172, owner decision 115, D-47; carried SDD 02
§5, SDD 10 §9.2; REQ-GOV-006): the run that called `gate record`, the reviewer's squad session and the authors.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`recordedRuns`, `reviewSessions`, `attributedRuns`,
`commitWork`, `callingRun`, `quoted`, `shown`). The verdict's own word is never identity: a run ID, a squad session or
an author comes from the records the hook writes under `.harness/tmp/sessions/` (rule (b)). Nothing in this repository
writes those records yet: the runtime's hooks do (M06), and until then a review is refused for want of them. Not
ported: `unboundRuns` (carried DEV-202), the runs a harness before carried DEV-194 recorded in a linked worktree with
change `none`, which this repository's hooks never write.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.git import GitError
from sdlc_state.plan_complete import output_pathspecs
from sdlc_state.plan_dag import instant
from sdlc_state.plan_extend import root_output
from sdlc_state.repo_files import MAX_FILE_BYTES, listing, read_text
from sdlc_state.sessions import SQS, Call, recorded_calls, sessions_root, squad_session
from sdlc_state.solution_arch import _raw, base_ref_of

SESSIONS = ".harness/tmp/sessions"
# at most this many runs are listed in a refusal or a note
EARLIER_SHOWN = 10
# the most of a reviewer.id from the verdict, or an agent from a record, a refusal shows (outsider-writable text)
ID_SHOWN = 80
AGENT_ID = re.compile(r"[a-z][a-z0-9-]{2,40}")
_HEX = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")

Session = dict[str, Any]


def quoted(v: str) -> str:
    """Such a value quoted (escaped by JSON) and cut."""
    return json.dumps(f"{v[:ID_SHOWN]}…" if len(v) > ID_SHOWN else v, ensure_ascii=False)


def shown(v: object) -> str:
    """An agent ID as it is, anything else quoted and cut (carried DEV-282)."""
    if isinstance(v, str) and AGENT_ID.fullmatch(v):
        return v
    return quoted(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))


def calling_run(
    root: Path | str,
    change_id: str,
    node: str,
    gate: str,
    agent: str,
    owner: str | None = None,
    *,
    sessions: Path | None = None,
) -> Call | None:
    """The run that called `gate record --node <node> --gate <gate>` (carried M05e), from the hook's fresh records of
    this node and gate. A record of another agent refuses; two runs at once refuse; none is None (no hooks, a person's
    own call, a line the hook could not read). `owner`, given for the node's own attestation gate, is its agent: when
    the records are its runs and only reviewer.id differs (a tool's name, carried DEV-282), the refusal names the
    field."""
    calls = [
        c
        for c in recorded_calls(root, "gate-record", change_id, sessions=sessions)
        if c.record.get("node") == node and c.record.get("gate") == gate
    ]
    other = next((c for c in calls if c.agent != agent), None)
    if other and owner is not None and all(c.agent == owner for c in calls):
        raise RefusedError(
            f'reviewer.id is {quoted(agent)}, but {owner} called gate record: set reviewer.id to "{owner}" (the '
            "recording agent, for kind: tool too)"
        )
    if other:
        raise RefusedError(f"{shown(other.agent)} called gate record, not {shown(agent)} (the run's hooks recorded it)")
    if len(calls) > 1:
        runs = ", ".join(sorted(c.run for c in calls))
        raise RefusedError(f"two runs of {agent} ({runs}) record {node}.{gate} at once; record again")
    return calls[0] if calls else None


def _places(root: Path | str, sessions: Path | None) -> list[tuple[Path, str]]:
    """Where the hooks' records are, each a folder and its sessions path under it: this checkout and, for a linked
    worktree, its main worktree (carried DEV-194); with `sessions`, the worker's folder on the run volume (owner
    2026-12-23, M06), the same layout, and nowhere else."""
    if sessions is not None:
        return [(sessions, ".")]
    return [(base, SESSIONS) for base in dict.fromkeys([Path(root), sessions_root(root)])]


def recorded_runs(root: Path | str, change_id: str, *, sessions: Path | None = None) -> list[Session]:
    """The agent runs the hook recorded for the change (carried SDD 02 §5, D-27): one file per run at
    `.harness/tmp/sessions/<squadSessionId>/<changeId>/<agent>/<agentRunId>`. The path is the session; a squad folder
    that is not `SQS-<squad>-<ULID>` names none. Sorted, each run once."""
    out: dict[str, Session] = {}
    for base, at in _places(root, sessions):
        for sqs in (d for d in listing(base, at) if SQS.fullmatch(d)):
            for agent in listing(base, f"{at}/{sqs}/{change_id}"):
                for run in listing(base, f"{at}/{sqs}/{change_id}/{agent}"):
                    out.setdefault(
                        f"{sqs}/{agent}/{run}",
                        {"squadSessionId": sqs, "changeId": change_id, "agent": agent, "agentRunId": run},
                    )
    return list(out.values())


def _started(root: Path | str, change_id: str, r: Session, sessions: Path | None) -> datetime | None:
    """When the run started: its session record's `at`; None when no record of it says."""
    for base, at in _places(root, sessions):
        rel = f"{at}/{r['squadSessionId']}/{change_id}/{r['agent']}/{r['agentRunId']}"
        try:
            rec = parse_json(read_text(base, rel, MAX_FILE_BYTES))
        except (OSError, UnicodeDecodeError, DataError):
            continue  # another base, or a record that cannot be read
        if isinstance(rec, dict) and isinstance(rec.get("at"), str):
            return instant(rec["at"])
    return None


def attributed_runs(
    root: Path | str,
    change_id: str,
    node: Mapping[str, Any],
    runs: Sequence[Session],
    *,
    sessions: Path | None = None,
) -> list[Session]:
    """Carried SDD 10 §9.2's attribution (owner decision 115): a run of any agent whose harness line named the node
    (`.harness/tmp/sessions/nodes/<change>/<node>/<run>`), or a run of the node's agent started (its session record's
    `at`) no earlier than the node's first claim commit on this branch (a node never claimed here: any run of its
    agent). A run whose start cannot be read is not attributed by that rule."""
    naming = {
        run for base, at in _places(root, sessions) for run in listing(base, f"{at}/nodes/{change_id}/{node['id']}")
    }
    try:
        subjects = _raw(Path(root), ["log", "--first-parent", "--format=%cI %s", "HEAD"])
    except GitError:
        subjects = ""
    claims = [line for line in subjects.split("\n") if f" chore(harness): claim {node['id']} (" in line]
    claimed = instant(claims[-1].split(" ")[0]) if claims else None

    def by_claim(r: Session) -> bool:
        if claimed is None:
            return True
        started = _started(root, change_id, r, sessions)
        return started is not None and started >= claimed

    return [r for r in runs if r["agentRunId"] in naming or (r["agent"] == node.get("agent") and by_claim(r))]


@dataclass
class _Work:
    """The commits each run made, as the hook recorded its HEAD moves (`.harness/tmp/sessions/commits/<change>/
    <run>.jsonl`, owner decision 115): the commits on each move's first-parent line, merges aside (a merge brings
    another run's commits, which its own record holds), that are in base..reviewedCommit. A move naming an object git
    does not have counts nothing (fails closed: never an author on its own)."""

    root: Path
    change_id: str
    range: set[str]
    label: str
    sessions: Path | None = None
    _moves: dict[str, list[tuple[str, str]] | None] = field(default_factory=dict)
    _made: dict[str, list[str]] = field(default_factory=dict)

    def moves(self, run: str) -> list[tuple[str, str]] | None:
        if run in self._moves:
            return self._moves[run]
        out: list[tuple[str, str]] | None = None
        for base, at in _places(self.root, self.sessions):
            try:
                text = read_text(base, f"{at}/commits/{self.change_id}/{run}.jsonl", MAX_FILE_BYTES)
            except (OSError, UnicodeDecodeError):
                continue
            out = out if out is not None else []
            for line in text.split("\n"):
                try:
                    m = parse_json(line)
                except DataError:
                    continue  # a line it cannot read records nothing
                if (
                    isinstance(m, dict)
                    and isinstance(m.get("from"), str)
                    and isinstance(m.get("to"), str)
                    and _HEX.fullmatch(m["from"])
                    and _HEX.fullmatch(m["to"])
                    and m.get("agentRunId") == run
                ):
                    out.append((m["from"], m["to"]))
        self._moves[run] = out
        return out

    def commits_of(self, run: str) -> list[str]:
        if run in self._made:
            return self._made[run]
        mine: dict[str, None] = {}
        for start, to in self.moves(run) or []:
            try:
                line = _raw(self.root, ["rev-list", "--first-parent", "--no-merges", to, f"^{start}"])
            except GitError:
                line = ""
            mine.update((c, None) for c in line.split() if c in self.range)
        self._made[run] = list(mine)
        return self._made[run]

    def changed(self, run: str, node: Mapping[str, Any]) -> bool:
        """Whether one of the run's commits changes the node's outputs, read as plan complete reads them (pathspecs:
        globs as globs, the rest literally; not its verdicts or evidence)."""
        made = self.commits_of(run)
        own = f".harness/changes/{self.change_id}/"
        outputs = [
            o
            for o in node.get("outputs") or []
            if o and not o.startswith(f"{own}verdicts/") and not o.startswith(f"{own}evidence/") and not root_output(o)
        ]
        if not made or not outputs:
            return False
        try:  # one git process: the commits that change a path under the outputs (each against its parent)
            out = _raw(
                self.root,
                [
                    "diff-tree",
                    "--stdin",
                    "-r",
                    "--root",
                    "--name-only",
                    "--no-renames",
                    "-z",
                    "--",
                    *output_pathspecs(outputs),
                ],
                input="\n".join(made) + "\n",
            )
        except GitError:
            return False
        return any(x.strip() in made for x in out.split("\0"))

    def recorded(self, run: str) -> bool:
        """Whether the hook kept the run's commit record at all (an empty one: it made none)."""
        return self.moves(run) is not None

    def moved(self, run: str) -> bool:
        """Whether it recorded any move."""
        return bool(self.moves(run))


def commit_work(
    root: Path | str, plan: Mapping[str, Any], reviewed_commit: str, *, sessions: Path | None = None
) -> _Work:
    """The runs' recorded commits in base..reviewedCommit; every git read is SAFE_GIT's, the base by `base_ref_of`."""
    root = Path(root)
    base = base_ref_of(root, plan["baseBranch"])
    try:
        reviewed = _raw(root, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{reviewed_commit}^{{commit}}"])
    except GitError:
        reviewed = ""
    reviewed = reviewed.strip()
    commits: set[str] = set()
    if _HEX.fullmatch(reviewed):
        try:
            commits = set(_raw(root, ["rev-list", reviewed, *(["--not", base] if base else [])]).split())
        except GitError:
            commits = set()
    label = f"{base or plan['baseBranch']}..{reviewed[:7] if reviewed else reviewed_commit}"
    return _Work(root, plan["changeId"], commits, label, sessions)


@dataclass(frozen=True)
class Found:
    """A review's sessions: the reviewer's squad session, the authors, and what refuses or notes them."""

    squad_session_id: str
    authors: list[Session]
    problems: list[str]
    agents: list[str]
    nodes: list[str]
    # attributed runs the hooks kept no commit record of
    candidates: list[Session]
    # attributed runs whose recorded commits are none of the node's reviewed work
    elsewhere: list[Session]
    # attributed runs the hooks kept a commit record of, with no commit in it
    silent: list[Session]
    range: str


def _has(xs: Sequence[Session], r: Session) -> bool:
    return any(a.get("agent") == r["agent"] and a.get("agentRunId") == r["agentRunId"] for a in xs)


def review_sessions(
    root: Path | str,
    plan: Mapping[str, Any],
    node: Mapping[str, Any],
    named: Sequence[Session],
    reviewed_commit: str,
    *,
    agent: str,
    run: str | None,
    squad_session_id: str | None,
    catalogue: Catalogue,
    sessions: Path | None = None,
) -> Found:
    """A review's sessions from the hooks' records (carried DEV-172; rule (b): the verdict is never identity). The
    reviewer's squad session is the one recorded for its run (else the hooks' own: HARNESS_SQUAD_SESSION_ID or the
    cache), never the verdict's. The authors are, for the reviewed node (on the reviewer's own node: each of its
    `dependsOn` nodes), the attributed runs whose recorded commits fall in base..reviewedCommit and change its outputs;
    for a node whose agent does not commit (the orchestrator commits its files), its agent's attributed runs. Plus
    those the verdict names: a named author whose agent has recorded runs must be one of them, in its recorded squad
    session; an author of an agent with no recorded run (it ran elsewhere) is taken as named, a stated residual."""
    change_id = plan["changeId"]
    runs = recorded_runs(root, change_id, sessions=sessions)
    problems: list[str] = []
    own = next((r["squadSessionId"] for r in runs if r["agent"] == agent and r["agentRunId"] == run), None) or (
        squad_session(root, plan.get("squad") or "default")
    )
    if squad_session_id is not None and squad_session_id != own:
        problems.append(
            f"reviewer.session.squadSessionId {squad_session_id} is not the squad session the hooks recorded for "
            f"{run or 'this run'} ({own}): leave it out"
        )
    nodes = {n["id"]: n for n in plan["nodes"]}
    if node.get("agent") is not None and node.get("agent") != agent:
        targets: list[Mapping[str, Any]] = [node]
    else:
        targets = [
            nodes[d]
            for d in node.get("dependsOn") or []
            if d in nodes and nodes[d].get("agent") is not None and nodes[d].get("agent") != agent
        ]
    agents = list(dict.fromkeys(t["agent"] for t in targets))
    for a in named:
        if a.get("changeId") != change_id:
            continue  # verdict_issues names it
        mine = [r for r in runs if r["agent"] == a.get("agent")]
        if not mine:
            continue
        same = [r for r in mine if r["agentRunId"] == a.get("agentRunId")]
        hit = next((r for r in same if r["squadSessionId"] == a.get("squadSessionId")), same[0] if same else None)
        if hit is None:
            listed = ", ".join(r["agentRunId"] for r in mine)
            problems.append(
                f"author {a.get('agentRunId')} is not a run of {a.get('agent')} the hooks recorded in {change_id} "
                f"({listed}): leave authors out and the CLI takes them from the hooks' records"
            )
        elif hit["squadSessionId"] != a.get("squadSessionId"):
            problems.append(
                f"author {a.get('agentRunId')}'s squad session {a.get('squadSessionId')} is not the one the hooks "
                f"recorded ({hit['squadSessionId']}): leave authors out and the CLI takes them from the hooks' records"
            )
    authors: list[Session] = list(named)
    candidates: list[Session] = []
    elsewhere: list[Session] = []
    silent: list[Session] = []
    work = commit_work(root, plan, reviewed_commit, sessions=sessions)
    for t in targets:
        commits = t["agent"] in catalogue.committers
        # the orchestrator commits the others' files and merges their branches: never an author (owner decision 115)
        attributed = [
            r
            for r in attributed_runs(root, change_id, t, runs, sessions=sessions)
            if r["agent"] not in catalogue.orchestrators
        ]
        for r in attributed:
            # the reviewer's own run is never skipped: had it changed the node's work, verdict_issues refuses the review
            if not commits:
                if r["agent"] == t["agent"] and not _has(authors, r):
                    authors.append(r)
            elif work.changed(r["agentRunId"], t):
                if not _has(authors, r):
                    authors.append(r)
            elif r["agent"] == agent or r["agentRunId"] == run:
                pass  # a reviewer that changed nothing is no candidate
            elif not work.recorded(r["agentRunId"]):
                if not _has(candidates, r):
                    candidates.append(r)
            elif work.moved(r["agentRunId"]):
                if not _has(elsewhere, r):
                    elsewhere.append(r)
            elif not _has(silent, r):
                silent.append(r)
    return Found(
        squad_session_id=own,
        authors=authors,
        problems=problems,
        agents=agents,
        nodes=[t["id"] for t in targets],
        candidates=[c for c in candidates if not _has(authors, c)],
        elsewhere=[c for c in elsewhere if not _has(authors, c)],
        silent=[c for c in silent if not _has(authors, c)],
        range=work.label,
    )
