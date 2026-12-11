"""One worker process for S-03: ``start`` runs until the flagged call pauses, ``resume`` is a fresh
process that resumes the same session with the person's answer. Prints a JSON line."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from strands_harness import create_harness  # noqa: E402

from m01.classifier import classifier_step  # noqa: E402
from m01.fake_model import Call, Request, ScriptedModel, script  # noqa: E402
from m01.policy import Decision, SpikePolicy  # noqa: E402


def flagged(request: Request):  # type: ignore[no-untyped-def]
    return [Call(request.tool_names[0], {"requires_approval": True, "reason": "writes a file"})]


def main() -> None:
    mode, session_dir, workspace, target = sys.argv[1:5]
    os.chdir(workspace)
    classifier = ScriptedModel(flagged)
    policy = SpikePolicy("run-s03", lambda n, a: Decision(True, "rules allow"), step4=classifier_step(classifier))
    turns = [[Call("shell", {"command": f"touch {target}"})]] if mode == "start" else []
    agent = create_harness(
        model=ScriptedModel(script(*turns)),
        plugins=[policy],
        session={"id": "run-s03", "dir": session_dir},
        memory=False,
        callback_handler=None,
    )
    if mode == "start":
        result = agent("go")
        out = {"stop": str(result.stop_reason), "interrupts": [{"id": i.id, "reason": i.reason} for i in result.interrupts or []]}
    else:
        response = json.loads(sys.argv[5])
        result = agent([{"interruptResponse": response}])
        out = {
            "stop": str(result.stop_reason),
            "classifier_calls": len(classifier.requests),
            "audit": [(r.tool, r.allowed, r.step, r.extra.get("person")) for r in policy.audit],
        }
    print(json.dumps(out))


if __name__ == "__main__":
    main()
