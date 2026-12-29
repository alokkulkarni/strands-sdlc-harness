"""The worker's hook records (carried SDD 02 §5, D-27; owner decision 115; owner 2026-12-23 and 24): what upstream's
agent-session hook wrote into a checkout's `.harness/tmp/sessions/`, the worker writes into the run volume's
`changes/<change>/sessions/`, which is never mounted in a run's container, in the same layout, so the readers
(`recorded_runs`, `attributed_runs`, `commit_work`, given `sessions=`) read them unchanged:

- `<squadSessionId>/<changeId>/<agent>/<agentRunId>`: the run, `{squadSessionId, changeId, agent, agentRunId,
  platform, at}`, written once (a resume keeps its start);
- `nodes/<changeId>/<node>/<agentRunId>`: the node the run's claim gave it, once;
- `commits/<changeId>/<agentRunId>.jsonl`: each push's move `{from, to}`, from the branch's tip as fetched to what the
  run pushed, so a commit the push rebased onto (a state write) is never the run's.

Every name comes from the claim, the run and the agent's definition, never from a tool's arguments, and must be one
safe path segment (the agent its bare name, as the plan names it). A record that cannot be written raises: the
worker fails the tool call or the run, never silently (owner 2026-12-24; upstream's hook never failed a call). The
gate-record and conformance-build call records wait for those typed tools."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sdlc_state.sessions import SQS

SESSIONS = "sessions"  # under the run volume's changes/<change>/
PLATFORM = "strands"
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_AGENT = re.compile(r"[a-z][a-z0-9-]*")
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def sessions_on_volume(volume: Path, change_id: str) -> Path:
    """The folder the worker's hook records for `change_id` are in, the readers' `sessions=`."""
    return Path(volume) / "changes" / _segment(change_id, "change") / SESSIONS


def _segment(value: str, what: str, pattern: re.Pattern[str] = _SEGMENT) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value) or ".." in value:
        raise ValueError(f"no hook record for {what} {value!r}: it is no safe path segment")
    return value


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class HookRecords:
    """One run's hook records."""

    root: Path
    squad_session_id: str
    change_id: str
    agent: str
    run_id: str

    @classmethod
    def on_volume(cls, volume: Path, *, squad_session_id: str, change_id: str, agent: str, run_id: str) -> HookRecords:
        if not SQS.fullmatch(squad_session_id):
            raise ValueError(f"no hook record for squad session {squad_session_id!r}: it is no SQS-<squad>-<ULID>")
        return cls(
            sessions_on_volume(volume, change_id),
            squad_session_id,
            change_id,
            _segment(agent, "agent", _AGENT),
            _segment(run_id, "run"),
        )

    def _once(self, path: Path, record: dict[str, str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as out:
                out.write(json.dumps(record) + "\n")
        except FileExistsError:
            return  # the first record of the run stands

    def started(self) -> None:
        """The run's record, once; and its commit record, empty until it pushes."""
        self._once(
            self.root / self.squad_session_id / self.change_id / self.agent / self.run_id,
            {
                "squadSessionId": self.squad_session_id,
                "changeId": self.change_id,
                "agent": self.agent,
                "agentRunId": self.run_id,
                "platform": PLATFORM,
                "at": _now(),
            },
        )
        commits = self.root / "commits" / self.change_id / f"{self.run_id}.jsonl"
        commits.parent.mkdir(parents=True, exist_ok=True)
        commits.touch()

    def node(self, node_id: str) -> None:
        """The node the run's claim gave it, once."""
        self._once(
            self.root / "nodes" / self.change_id / _segment(node_id, "node") / self.run_id,
            {"changeId": self.change_id, "node": node_id, "agent": self.agent, "agentRunId": self.run_id, "at": _now()},
        )

    def moved(self, start: str, to: str) -> None:
        """A push's move: from the branch's tip as fetched to the commit the run pushed."""
        for sha in (start, to):
            _segment(sha, "commit", _SHA)
        move = {"changeId": self.change_id, "agent": self.agent, "agentRunId": self.run_id, "from": start, "to": to}
        path = self.root / "commits" / self.change_id / f"{self.run_id}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({**move, "at": _now()}) + "\n")
