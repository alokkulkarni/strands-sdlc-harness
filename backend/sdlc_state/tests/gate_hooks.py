"""The agent-session hook's records, for the gate record tests: written here in the shape sdlc-harness `21adf8c`
`packages/hooks-runtime/src/hooks/agent-session.ts` writes them (one JSON line each), since nothing in this repository
writes them until the runtime's hooks (M06). And the fixtures those tests share: a change with its spec drafted
(upstream's `change` of gates.test.ts), a review verdict and the call of `gate record`."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from github_fake import FakeGitHub
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.gate_record import Recorded, RecordOptions, gate_record
from sdlc_state.github import PullRequest, Review
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import iso
from sdlc_state.sessions import SQS, squad_session

CATALOGUE = load_catalogue(Path(__file__).resolve().parents[3] / "definitions")
CHANGE = "CHG-0001"
CHG = f".harness/changes/{CHANGE}"
PLAN = f"{CHG}/plan.json"
SPEC = f"docs/specs/{CHANGE}"
SESSIONS = ".harness/tmp/sessions"
SQS_A = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
SQS_B = "SQS-default-01JC0000000000000000000000"
AUTHOR = {"squadSessionId": SQS_A, "changeId": CHANGE, "agent": "requirements-analyst", "agentRunId": "a1"}


def now(seconds: float = 0) -> str:
    return iso(datetime.now(UTC) + timedelta(seconds=seconds))


def _line(repo: Path, rel: str, record: dict[str, Any]) -> Path:
    put(repo, rel, f"{json.dumps(record)}\n")
    return repo / rel


def call(
    repo: Path, node: str, gate: str, agent: str, run: str = "run-7", *, at: str | None = None, **over: Any
) -> Path:
    """The hook's record of a run's `gate record --node <node> --gate <gate>` call."""
    record = {"changeId": CHANGE, "node": node, "gate": gate, "agent": agent, "agentRunId": run, "at": at or now()}
    return _line(repo, f"{SESSIONS}/gate-record/{CHANGE}/{run}.json", {**record, **over})


def session(repo: Path, sqs: str, agent: str, run: str, *, at: str | None = None) -> Path:
    """The hook's record of an agent run: its path is the session."""
    record = {
        "squadSessionId": sqs,
        "changeId": CHANGE,
        "agent": agent,
        "agentRunId": run,
        "platform": "claude-code",
        "at": at or now(),
    }
    return _line(repo, f"{SESSIONS}/{sqs}/{CHANGE}/{agent}/{run}", record)


def started(repo: Path, agent: str, run: str, *, at: str | None = None, commits: bool = True) -> None:
    """A run's first tool call: its session record and (unless an older hook recorded it) its empty commit record."""
    session(repo, SQS_A, agent, run, at=at)
    if commits:
        put(repo, f"{SESSIONS}/commits/{CHANGE}/{run}.jsonl", "")


def committed(repo: Path, agent: str, run: str, files: list[str], *, record: bool = True) -> str:
    """A run's `git commit` of `files`, its HEAD move recorded as the hook records it."""
    before = git(repo, "rev-parse", "HEAD")
    for f in files:
        put(repo, f, f"{run} {f}\n")
    git(repo, "add", "-A", "--", *files)
    git(repo, *IDENTITY, "commit", "-q", "-m", f"feat: {run}")
    after = git(repo, "rev-parse", "HEAD")
    if record:
        move = {"changeId": CHANGE, "agent": agent, "agentRunId": run, "from": before, "to": after, "at": now()}
        rel = f"{SESSIONS}/commits/{CHANGE}/{run}.jsonl"
        old = read(repo, rel) if (repo / rel).exists() else ""
        put(repo, rel, f"{old}{json.dumps(move)}\n")
    return after


def named(repo: Path, node: str, agent: str, run: str) -> None:
    """The hook's record of a harness line of the run that named the node."""
    record = {"changeId": CHANGE, "node": node, "agent": agent, "agentRunId": run, "at": now()}
    _line(repo, f"{SESSIONS}/nodes/{CHANGE}/{node}/{run}", record)


def drafted(base: Path, *, remote: bool = False, profile: str = "lite", requester: str = "dev") -> Path:
    """CHG-0001 planned by @dev, its spec drafted and its clarifications answered (upstream's `change`). In the
    regulated profile the requester is the person running plan create (GITHUB_ACTOR), as upstream's `harnessAs`."""
    repo, _ = onboarded(base, remote=remote, profile=profile)
    if profile == "regulated":
        actor = os.environ.get("GITHUB_ACTOR")
        os.environ["GITHUB_ACTOR"] = requester
        try:
            plan_create(repo, PlanCreateOptions(title="X"), catalogue=CATALOGUE)
        finally:
            if actor is None:
                del os.environ["GITHUB_ACTOR"]
            else:
                os.environ["GITHUB_ACTOR"] = actor
    else:
        plan_create(repo, PlanCreateOptions(title="X", requested_by=f"@{requester}"), catalogue=CATALOGUE)
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n\nREQ-X-001\n")
    put(repo, f"{SPEC}/sdd.md", "# S\n")
    put(repo, f"{SPEC}/contracts/api.yaml", "openapi: 3.1.0\n")
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\n## Q1. Scope?\n\n**Answer:** As written.\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "docs(spec): draft")
    return repo


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def replan(repo: Path, edit: Any) -> None:
    """Edits the plan (a fixture commit)."""
    p = plan(repo)
    edit(p)
    put(repo, PLAN, f"{json.dumps(p, indent=2)}\n")
    git(repo, "add", "-A", "--", PLAN)
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: plan (fixture)")


def agent_node(node_id: str, agent: str, phase: str, gates: list[str], **over: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": "agent",
        "agent": agent,
        "phase": phase,
        "description": node_id,
        "inputs": [],
        "outputs": [],
        "dependsOn": [],
        "gates": gates,
        "executor": "any",
        "isolation": "none",
        "status": "pending",
        "attempts": 0,
        "maxAttempts": 3,
        **over,
    }


def review(**over: Any) -> dict[str, Any]:
    return {
        "verdict": "pass",
        "reviewer": {"kind": "agent", "id": "critic", "session": {"agent": "critic", "agentRunId": "c1"}},
        "authors": [AUTHOR],
        "findings": [],
        **over,
    }


def tool(agent: str, **over: Any) -> dict[str, Any]:
    return {"verdict": "pass", "reviewer": {"kind": "tool", "id": agent}, "findings": [], **over}


def record(
    repo: Path,
    node: str,
    gate: str,
    verdict: Any,
    *,
    hook: bool = True,
    human: bool = False,
    ref: str | None = None,
    pr: int | None = None,
    github: FakeGitHub | None = None,
) -> Recorded:
    """gate record of `verdict` (a string as it is, anything else as JSON). With `hook`, a review that names its run
    gets the records the hook writes for the call (upstream's hookSim): the call and, unless recorded, the run's
    session in the squad session the verdict names, else the cached one; both are removed after the call."""
    text = verdict if isinstance(verdict, str) else json.dumps(verdict)
    r = verdict.get("reviewer") if isinstance(verdict, dict) else None
    given: dict[str, Any] = r["session"] if isinstance(r, dict) and isinstance(r.get("session"), dict) else {}
    run = given.get("agentRunId")
    written: list[Path] = []
    if hook and isinstance(r, dict) and r.get("kind") == "agent" and isinstance(run, str):
        written.append(call(repo, node, gate, r["id"], run))
        if not list((repo / SESSIONS).glob(f"SQS-*/{CHANGE}/{r['id']}/{run}")):
            sqs = given.get("squadSessionId")
            if not (isinstance(sqs, str) and SQS.fullmatch(sqs)):
                sqs = squad_session(repo, "default")
            written.append(session(repo, sqs, r["id"], run))
    try:
        o = RecordOptions(node, gate, text, human=human, ref=ref, pr=pr)
        return gate_record(repo, None, o, catalogue=CATALOGUE, github=github or FakeGitHub())
    finally:
        for f in written:
            f.unlink(missing_ok=True)


def verdict(repo: Path, node: str, gate: str = "critic-verdict") -> Any:
    return json.loads(read(repo, f"{CHG}/verdicts/{node}.{gate}.json"))


def github_origin(repo: Path, url: str) -> None:
    """origin on GitHub at `url`, served from a local bare repository (upstream's `githubOrigin`): the configured URL
    is GitHub's, and git reaches the bare one through `insteadOf`."""
    bare = repo.parent / "github-origin.git"
    git(repo.parent, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "remote", "add", "origin", url)
    git(repo, "config", f"url.{bare}.insteadOf", url)
    git(repo, "push", "-q", "origin", "--all")


def approved_on_github(slug: str, pr: int, review_id: int, login: str, commit: str, branch: str) -> FakeGitHub:
    """GitHub with `login`'s approval of `commit` on PR `pr`, the change's own (upstream's `approvedOnGitHub`)."""
    url = f"https://github.com/{slug}/pull/{pr}#pullrequestreview-{review_id}"
    approval = Review(review_id, login.removeprefix("@"), "APPROVED", commit, "2026-11-01T10:00:00Z", url)
    the_pr = PullRequest(pr, branch, "develop", "open", auto_merge=False, head_repo=slug)
    return FakeGitHub(prs=[the_pr], reviews_of={pr: [approval]})
