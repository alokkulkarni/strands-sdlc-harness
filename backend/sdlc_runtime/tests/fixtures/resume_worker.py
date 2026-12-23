"""One worker process for the resume case, ported from M01's `spikes/tests/fixtures/s03_worker.py` (S-03).

`start` builds a node's agent with `build_agent` and runs it until the classifier-flagged call pauses for a person;
`resume` is a fresh process that builds the same node again and resumes its session with the person's answer. Each
prints one JSON line.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, cast

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TESTS), str(TESTS.parents[1] / "sdlc_policy" / "tests")]

from policy_bundles import approved_bundle  # noqa: E402
from scripted_model import ScriptedModel, Text, ToolCall  # noqa: E402
from sdlc_policy.audit import MemorySink  # noqa: E402
from sdlc_policy.engine import PolicyEngine, Run  # noqa: E402
from sdlc_runtime.build import NodeAgent, build_agent  # noqa: E402
from sdlc_runtime.classifier import ClassifierRequest, Verdict  # noqa: E402
from sdlc_runtime.plugin import Limits  # noqa: E402
from strands import tool  # noqa: E402
from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment  # noqa: E402


class Flagging:
    """A classifier that flags every call for a person, and counts what it was asked."""

    model = "harness/policy-classifier"

    def __init__(self) -> None:
        self.requests: list[ClassifierRequest] = []

    async def classify(self, request: ClassifierRequest) -> Verdict:
        self.requests.append(request)
        return Verdict(True, "an external write")


def main() -> None:
    mode, root = sys.argv[1], Path(sys.argv[2])
    os.chdir(root / "workspace")
    made = root / "made"

    @tool(name="create_issue")
    def create_issue(title: str) -> str:
        """Create an issue."""
        made.write_text(title)
        return "created #7"

    sink, classifier = MemorySink(), Flagging()
    turns = [[ToolCall("create_issue", {"title": "t"})]] if mode == "start" else []
    node = NodeAgent(
        model=ScriptedModel(*turns),
        instructions="Open the issue.",
        engine=PolicyEngine(approved_bundle(root / f"bundle-{mode}"), sink=sink),
        run=Run("run-1", "sdlc-core/orchestrator", "core", "smart", "feature/CHG-0001-x"),
        alias="harness/coding",
        sandbox=NotASandboxLocalEnvironment(),
        session_id="run-1",
        session_dir=root / "volume" / "sessions",
        memory_root=root / "memory",
        repository="org/app",
        extractor=ScriptedModel(*[[Text("[]")]] * 20),
        limits=Limits(100, 300),
        tools=[create_issue],
        tool_names={"create_issue": "mcp:github:create_issue"},
        classifier=classifier,
    )
    agent = build_agent(node)
    out: dict[str, Any]
    if mode == "start":
        result = agent("go")
        out = {
            "stop": str(result.stop_reason),
            "interrupts": [{"id": i.id, "reason": i.reason} for i in result.interrupts or []],
        }
    else:
        result = agent(cast(Any, [{"interruptResponse": json.loads(sys.argv[3])}]))
        out = {
            "stop": str(result.stop_reason),
            "classifier_calls": len(classifier.requests),
            "records": [[r.tool, r.decision, r.step] for r in sink.records if r.tool == "mcp:github:create_issue"],
        }
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
