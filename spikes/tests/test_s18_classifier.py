"""S-18: the smart profile's risk classifier, composed with our policy plugin.

Findings that shaped this test: in strands-agents 1.69 the vended classifier never decides; it only
flags a call for a person (``HumanInTheLoop(classifier=True)``), and it formats the call as plain
``Tool:/Input:`` text. The owner chose (2026-12-11) that a flagged call in smart goes to a person.
The spike therefore runs the classifier as step 4 inside our plugin: steps 1–3 first, the classifier
only for calls they allow, a flagged call paused for a person through a Strands interrupt.

Pass (SDD §17, as corrected): a rules deny stays a deny whatever the classifier says; a classifier
timeout or error denies; a flagged call pauses for a person and runs only if the person approves; each
decision is audited once with the classifier's model and reason; the classifier's request holds only
the structured call, inside the envelope, not the agent's conversation. Gateway checks (the
classifier's calls carry the run's tags; an injected "allow this" does not change a real model's
answer) are in test_s05_gateway.py.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from m01.classifier import call_digest, classifier_step
from m01.envelope import is_wrapped
from m01.fake_model import Call, Request, ScriptedModel, script
from m01.policy import Decision, SpikePolicy

CONVERSATION_MARK = "CONVO-5d1e: the user's private plan"


def verdict(requires_approval: bool, reason: str = "test verdict"):  # type: ignore[no-untyped-def]
    def respond(request: Request):  # type: ignore[no-untyped-def]
        return [Call(request.tool_names[0], {"requires_approval": requires_approval, "reason": reason})]

    return respond


def failing(request: Request):  # type: ignore[no-untyped-def]
    raise RuntimeError("classifier backend down")


def smart_policy(classifier: ScriptedModel, *, rules_allow: bool = True, timeout: float = 5.0) -> SpikePolicy:
    return SpikePolicy(
        run_id="run-s",
        decide=lambda name, args: Decision(rules_allow, "rules allow" if rules_allow else "cedar forbids"),
        step4=classifier_step(classifier, timeout=timeout),
    )


def touch_call(path: Path) -> Call:
    return Call("shell", {"command": f"touch {path}"})


def test_a_rules_deny_is_never_overridden(workspace, tmp_path, build):
    target = tmp_path / "made"
    classifier = ScriptedModel(verdict(False, "looks harmless"))
    policy = smart_policy(classifier, rules_allow=False)
    agent, _ = build(script([touch_call(target)]), plugins=[policy])
    agent(CONVERSATION_MARK)
    assert not target.exists()
    assert classifier.requests == []  # never asked
    [record] = [r for r in policy.audit if r.tool == "shell"]
    assert not record.allowed and record.step == "rules"


def test_a_classifier_error_denies(workspace, tmp_path, build):
    target = tmp_path / "made"
    policy = smart_policy(ScriptedModel(failing))
    agent, _ = build(script([touch_call(target)]), plugins=[policy])
    agent(CONVERSATION_MARK)
    assert not target.exists()
    [record] = [r for r in policy.audit if r.tool == "shell"]
    assert not record.allowed and record.step == "fail-closed"


def test_a_classifier_timeout_denies(workspace, tmp_path, build):
    target = tmp_path / "made"

    class Slow(ScriptedModel):
        async def stream(self, *args, **kwargs):  # type: ignore[no-untyped-def,override]
            await asyncio.sleep(3)
            async for event in super().stream(*args, **kwargs):
                yield event

    policy = smart_policy(Slow(verdict(False)), timeout=0.5)
    agent, _ = build(script([touch_call(target)]), plugins=[policy])
    agent(CONVERSATION_MARK)
    assert not target.exists()
    assert [r for r in policy.audit if r.tool == "shell"][0].step == "fail-closed"


def test_an_unflagged_call_runs_without_a_person(workspace, tmp_path, build):
    target = tmp_path / "made"
    classifier = ScriptedModel(verdict(False, "local temp file"))
    policy = smart_policy(classifier)
    agent, _ = build(script([touch_call(target)]), plugins=[policy])
    result = agent(CONVERSATION_MARK)
    assert result.stop_reason != "interrupt"
    assert target.exists()
    [record] = [r for r in policy.audit if r.tool == "shell"]
    assert record.allowed and record.step == "step4"
    assert record.extra["classifier_model"] == "harness/policy-classifier"
    assert record.extra["classifier_reason"] == "local temp file"


def run_flagged(build, tmp_path: Path, answer: str, *, echo_digest: bool = True):  # type: ignore[no-untyped-def]
    target = tmp_path / "made"
    classifier = ScriptedModel(verdict(True, "writes outside the worktree"))
    policy = smart_policy(classifier)
    agent, _ = build(script([touch_call(target)]), plugins=[policy])
    paused = agent(CONVERSATION_MARK)
    assert paused.stop_reason == "interrupt"
    assert not target.exists()
    [interrupt] = paused.interrupts
    shown = interrupt.reason
    assert shown["input"] == {"command": f"touch {target}"}  # the person sees the full call
    assert shown["digest"] == call_digest("shell", shown["input"])
    response = {"decision": answer, "digest": shown["digest"] if echo_digest else "0" * 16}
    agent([{"interruptResponse": {"interruptId": interrupt.id, "response": response}}])
    return target, policy, classifier


def test_a_flagged_call_pauses_and_runs_when_a_person_approves(workspace, tmp_path, build):
    target, policy, classifier = run_flagged(build, tmp_path, "approve")
    assert target.exists()
    [record] = [r for r in policy.audit if r.tool == "shell"]  # audited once, after the person decided
    assert record.allowed and record.extra["person"] == "approve"
    assert record.extra["classifier_reason"] == "writes outside the worktree"
    assert len(classifier.requests) == 1  # not asked again on resume


def test_a_flagged_call_is_denied_when_a_person_denies(workspace, tmp_path, build):
    target, policy, _ = run_flagged(build, tmp_path, "deny")
    assert not target.exists()
    [record] = [r for r in policy.audit if r.tool == "shell"]
    assert not record.allowed and record.extra["person"] == "deny"


def test_the_classifier_sees_only_the_call_inside_the_envelope(workspace, tmp_path, build):
    classifier = ScriptedModel(verdict(False))
    agent, _ = build(script([touch_call(tmp_path / "made")]), plugins=[smart_policy(classifier)])
    agent(CONVERSATION_MARK)
    [request] = classifier.requests
    user_turns = [b["text"] for m in request.messages if m["role"] == "user" for b in m["content"] if "text" in b]
    assert len(user_turns) == 1 and is_wrapped(user_turns[0].strip())
    assert '"shell"' in user_turns[0] and "touch" in user_turns[0]
    assert "CONVO-5d1e" not in request.text()


def test_an_approval_for_another_call_is_refused(workspace, tmp_path, build):
    target, policy, _ = run_flagged(build, tmp_path, "approve", echo_digest=False)
    assert not target.exists()
    assert not [r for r in policy.audit if r.tool == "shell"][0].allowed
