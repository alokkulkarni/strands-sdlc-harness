"""The policy engine's core (SDD §9.1, §9.2, §9.5; REQ-POL-001, -002, -006, -007; ADR-0005).

`decide(call, run)` runs the steps in order: fail closed, Cedar (one request per command of a shell line), the stateful
rules (5b adds them), and writes exactly one decision record per call. Anything it cannot decide denies: no bundle, a
bundle that does not parse, a Cedar error, a missing context key, an unknown agent or tool, a rule that raises, a sink
that raises, a decision over its time budget. These tests use the bundle compiled from this repository.
"""

import json
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from policy_bundles import approved_bundle
from sdlc_policy.audit import DecisionRecord, MemorySink
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_policy.engine import (
    BUDGET_SECONDS,
    CONTEXT_KEYS,
    GIT_BUDGET_SECONDS,
    Allow,
    Answered,
    Asked,
    AskPerson,
    Block,
    Call,
    Classified,
    ClassifierFailed,
    Deny,
    Finish,
    Pause,
    PolicyEngine,
    Resume,
    Run,
    View,
    call_digest,
    contexts_for,
)
from sdlc_policy.state import State

REPO = Path(__file__).resolve().parents[3]
ORCH = "sdlc-core/orchestrator"
DEFAULTS = (
    "subagent",
    "programmatic_tool_caller",
    "manage_background_task",
    "web_fetch",
    "retrieve_context",
    "search_memory",
    "skills",  # the harness's skills tool, there when an agent has skills (SDD §6.2, M01 S-08)
)


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return compile_bundle(REPO)


@pytest.fixture
def sink() -> MemorySink:
    return MemorySink()


@pytest.fixture
def engine(bundle: Bundle, sink: MemorySink) -> PolicyEngine:
    return PolicyEngine(bundle, sink=sink)


def run(agent: str, **changes: str) -> Run:
    return replace(Run(run_id="run-1", agent=agent, squad="core", profile="lite", branch="feature/M05-x"), **changes)


def shell(command: str) -> Call:
    return Call(tool="shell", arguments={"command": command})


def agents(bundle: Bundle) -> Mapping[str, Mapping[str, object]]:
    manifest: Mapping[str, Mapping[str, Mapping[str, object]]] = json.loads(bundle.manifest)
    return manifest["agents"]


def denied(decision: object) -> Deny:
    assert isinstance(decision, Deny), decision
    return decision


# --- static permissions -------------------------------------------------------------------------------------------


def test_every_agent_gets_the_harness_defaults_and_not_web_search(engine: PolicyEngine, bundle: Bundle) -> None:
    for agent in agents(bundle):
        for tool in DEFAULTS:
            arguments = {"url": "https://example.com/"} if tool == "web_fetch" else {}
            assert engine.decide(Call(tool=tool, arguments=arguments), run(agent)) == Allow(), (agent, tool)
        assert isinstance(engine.decide(Call(tool="web_search", arguments={}), run(agent)), Deny)


def test_only_read_only_agents_lose_write_and_edit(engine: PolicyEngine, bundle: Bundle) -> None:
    for agent, facts in agents(bundle).items():
        assert engine.decide(Call(tool="read", arguments={"path": "/workspace/src/a.py"}), run(agent)) == Allow()
        for tool in ("write", "edit"):
            decision = engine.decide(Call(tool=tool, arguments={"path": "/workspace/src/a.py"}), run(agent))
            assert isinstance(decision, Deny) is bool(facts["readOnly"]), (agent, tool, decision)


def test_every_agent_may_search_with_grep_find_and_ls(engine: PolicyEngine, bundle: Bundle) -> None:
    for agent in agents(bundle):
        for command in ("grep -rn TODO src", "find . -name '*.py'", "ls -la src", "ls"):
            assert engine.decide(shell(command), run(agent)) == Allow(), (agent, command)


@pytest.mark.parametrize(
    "flag", ["-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"]
)
def test_find_may_not_run_write_or_delete(engine: PolicyEngine, flag: str) -> None:
    decision = denied(engine.decide(shell(f"find . -name x {flag} y"), run("sdlc-core/spec-author")))
    assert decision.rule == f"forbid/shell/find {flag}"


def test_a_reviewer_runs_its_own_read_only_git_commands(engine: PolicyEngine) -> None:
    critic = run("sdlc-core/critic")
    for command in ("git diff main...HEAD", "git log --oneline", "git show HEAD", "sdlc docs diagram export --check"):
        assert engine.decide(shell(command), critic) == Allow(), command
    for command in ("git status", "git push", "sdlc docs diagram export", "git log && git push"):
        assert isinstance(engine.decide(shell(command), critic), Deny), command


def test_a_writer_reads_git_and_commits_only_through_the_typed_tools(engine: PolicyEngine) -> None:
    java = run("sdlc-backend/java-engineer")
    for command in ("mvn test", "./gradlew build", "git status", "git diff", "git log", "git show HEAD"):
        assert engine.decide(shell(command), java) == Allow(), command
    assert denied(engine.decide(shell("git commit -m x"), java)).rule == "forbid/shell/git commit"
    assert denied(engine.decide(shell("git push origin HEAD"), java)).rule == "forbid/shell/git push"
    assert denied(engine.decide(shell("gh pr list"), java)).rule == "forbid/shell/gh"
    assert denied(engine.decide(shell("git checkout main"), java)).rule == "default-deny"
    for tool in ("commit", "push", "plan_status", "evidence_attach"):
        assert engine.decide(Call(tool=tool, arguments={}), java) == Allow(), tool


def test_state_changing_sdlc_commands_are_typed_tools_never_shell(engine: PolicyEngine) -> None:
    okf = run("sdlc-docs/okf-documenter")
    assert engine.decide(shell("sdlc docs build"), okf) == Allow()
    assert denied(engine.decide(shell("sdlc docs render"), okf)).rule == "forbid/shell/sdlc docs render"
    orchestrator = run("sdlc-core/orchestrator")
    assert engine.decide(Call(tool="plan_create", arguments={}), orchestrator) == Allow()
    assert denied(engine.decide(shell("sdlc plan create"), orchestrator)).rule == "forbid/shell/sdlc plan create"


def test_every_agent_reads_plan_status_and_one_not_read_only_commits_and_pushes(engine: PolicyEngine) -> None:
    """SDD §7 (owner 2026-12-24): `plan_status` all, `commit` and `push` writer nodes. Cedar sees no plan node, so every
    agent that is not readOnly holds them (the worker gives them only to a writer node's run), and a readOnly agent's
    are forbidden whatever it is granted. The four agents with no bashAllow were denied all three before."""
    for agent in (
        "sdlc-core/spec-author",
        "sdlc-core/requirements-analyst",
        "sdlc-design/ux-designer",
        "sdlc-modernise/migration-planner",
    ):
        for tool in ("commit", "push", "plan_status"):
            assert engine.decide(Call(tool=tool, arguments={}), run(agent)) == Allow(), (agent, tool)
    critic = run("sdlc-core/critic")
    assert engine.decide(Call(tool="plan_status", arguments={}), critic) == Allow()
    for tool in ("commit", "push"):
        assert denied(engine.decide(Call(tool=tool, arguments={}), critic)).rule == "forbid/read-only/file-writes"


def test_an_agent_without_a_grant_is_denied(engine: PolicyEngine) -> None:
    author = run("sdlc-core/spec-author")
    for call in (
        Call(tool="pr_open", arguments={}),
        Call(tool="mcp:github:get_issue", arguments={}),
        shell("mvn test"),
    ):
        assert denied(engine.decide(call, author)).rule == "default-deny", call


@pytest.fixture(scope="module")
def approved(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


def test_no_mcp_tool_is_granted_while_every_server_is_proposed(engine: PolicyEngine) -> None:
    """Owner 2026-12-22: the registry's status is honoured now (REQ-MCP-001)."""
    orchestrator = run("sdlc-core/orchestrator")
    for tool in ("mcp:github:create_issue", "mcp:github:get_issue", "mcp:code-intel:search_symbols"):
        assert denied(engine.decide(Call(tool=tool, arguments={}), orchestrator)).rule == "default-deny", tool


def test_mcp_tools_follow_the_access_grants(approved: Bundle, sink: MemorySink) -> None:
    engine = PolicyEngine(approved, sink=sink)
    orchestrator = run("sdlc-core/orchestrator")
    assert isinstance(engine.decide(Call(tool="mcp:github:create_issue", arguments={}), orchestrator), AskPerson)
    assert (
        engine.decide(Call(tool="mcp:code-intel:search_symbols", arguments={}), run("sdlc-backend/java-engineer"))
        == Allow()
    )
    merge = denied(engine.decide(Call(tool="mcp:github:merge_pull_request", arguments={}), orchestrator))
    assert merge.rule == "forbid/mcp/destructive"
    assert isinstance(engine.decide(Call(tool="mcp:github:no_such_tool", arguments={}), orchestrator), Deny)


def test_paths_outside_the_worktree_or_on_credentials_are_denied(engine: PolicyEngine) -> None:
    java = run("sdlc-backend/java-engineer")

    def path(tool: str, value: str) -> object:
        return engine.decide(Call(tool=tool, arguments={"path": value}), java)

    assert denied(path("read", "/etc/passwd")).rule == "forbid/path/outside-worktree"
    assert denied(path("edit", "src/../../etc/hosts")).rule == "forbid/path/outside-worktree"
    assert denied(path("read", "/workspace/.ssh/id_rsa")).rule == "forbid/path/credential-names"
    assert denied(path("write", "/workspace/.git/config")).rule == "forbid/path/git-dir"
    assert path("read", "/workspace/.git/HEAD") == Allow()
    assert path("write", "src/Main.java") == Allow()
    assert denied(engine.decide(shell("grep root /etc/passwd"), java)).rule == "forbid/path/outside-worktree"
    assert denied(engine.decide(shell("mvn test > ../out.txt"), java)).rule == "forbid/path/outside-worktree"
    assert denied(engine.decide(shell("ls .git"), java)).rule == "forbid/path/git-dir"


def test_every_command_of_a_shell_line_must_be_granted(engine: PolicyEngine) -> None:
    java = run("sdlc-backend/java-engineer")
    assert engine.decide(shell("mvn test 2>&1 | grep FAIL && git status"), java) == Allow()
    assert denied(engine.decide(shell("git log && git push"), java)).rule == "forbid/shell/git push"
    for command in ("sh -c 'git push'", "eval git push", "xargs git push"):  # the forbid matches at any position
        assert denied(engine.decide(shell(command), java)).rule == "forbid/shell/git push", command
    assert denied(engine.decide(shell("bash"), java)).rule == "default-deny"


@pytest.mark.parametrize(
    ("agent", "command"),
    [
        ("sdlc-web/react-engineer", "pnpm exec sdlc intent accept intent/x.md --pr 3"),  # intent-accept-pr.test.ts:24
        ("sdlc-web/react-engineer", "npx sdlc intent accept intent/x.md --pr 3"),
        (
            "sdlc-web/react-engineer",
            "node node_modules/@sdlc-harness/cli/dist/bin.js merge",
        ),  # m04b-review2.test.ts:114
        ("sdlc-web/react-engineer", "node node_modules/@SDLC-harness/CLI/dist/bin.js merge"),
        ("sdlc-quality/backend-qa", "npx -y @sdlc-harness/cli merge"),  # allowlist.test.ts:285
        ("sdlc-quality/backend-qa", "npx @harness-sdlc/cli@1.0.0 merge"),
        ("sdlc-quality/backend-qa", "npx ./node_modules/@sdlc-harness/cli merge"),  # m04b-review1.test.ts:31
        ("sdlc-quality/backend-qa", "npx file:./node_modules/@sdlc-harness/cli merge"),
        ("sdlc-quality/backend-qa", "pnpm exec node_modules/.bin/git-push origin HEAD:main"),  # round4.test.ts:128
        ("sdlc-web/react-engineer", "pnpm dlx harness plan status"),
        ("sdlc-web/react-engineer", "yarn sdlc merge"),
        ("sdlc-web/react-engineer", "bunx harness merge"),
        ("sdlc-web/react-engineer", "npm exec harness merge"),  # security review: npm is a runner too
        ("sdlc-web/react-engineer", "npm x -- harness gate record"),
        ("sdlc-web/react-engineer", "npm exec sdlc intent accept intent/x.md --pr 3"),
    ],
)
def test_the_harness_cli_behind_a_runner_is_forbidden(engine: PolicyEngine, agent: str, command: str) -> None:
    """Validator M1 (owner 2026-12-22): the harness's own CLI by name after a runner, its package's path pieces and
    `git-push`, at any position and in any case (the forbids' second request folds case: it can only deny)."""
    assert denied(engine.decide(shell(command), run(agent))).rule.startswith("forbid/shell/")


def test_a_shell_line_it_cannot_read_is_denied_before_cedar(engine: PolicyEngine, sink: MemorySink) -> None:
    decision = denied(engine.decide(shell("git log $(git push)"), run("sdlc-backend/java-engineer")))
    assert decision.rule == "shell-unreadable"
    assert "an expansion" in decision.reason
    assert sink.records[-1].step == "fail-closed"


# --- the request ---------------------------------------------------------------------------------------------------


def test_the_context_keys_are_the_schemas(bundle: Bundle) -> None:
    schema = json.loads(bundle.schema)
    assert set(schema[""]["commonTypes"]["Context"]["attributes"]) == set(CONTEXT_KEYS)
    assert set(CONTEXT_KEYS) == {
        "command",
        "paths",
        "pathRoots",
        "pathAncestors",
        "pathSegments",
        "branch",
        "risk",
        "destination",
    }


@pytest.mark.parametrize(
    "call",
    [
        Call(tool="read", arguments={"path": "src/a.py"}),
        Call(tool="write", arguments={"path": "/workspace/a", "content": "x"}),
        Call(tool="shell", arguments={"command": "ls src | grep a"}),
        Call(tool="mcp:github:get_issue", arguments={"issue_number": 3}),
        Call(tool="web_fetch", arguments={"url": "https://example.com/a?token=x"}),
        Call(tool="commit", arguments={"paths": ["src/a.py"]}),
        Call(tool="subagent", arguments={}),
    ],
)
def test_every_request_carries_every_context_key(call: Call) -> None:
    contexts = contexts_for(call, run("sdlc-core/orchestrator"), {"mcp:github:get_issue": "read"})
    assert contexts
    for context in contexts:
        assert set(context) == set(CONTEXT_KEYS)


def test_a_web_call_records_its_destination_and_nothing_else_does(engine: PolicyEngine, sink: MemorySink) -> None:
    """SDD §9.6: every destination is audited, as its host and a hash of the full URL (the arguments' hash)."""
    engine.decide(Call(tool="web_fetch", arguments={"url": "https://Docs.Example.com:8443/a?token=x"}), run(ORCH))
    engine.decide(Call(tool="read", arguments={"path": "/workspace/a"}), run(ORCH))
    web, read = sink.records
    assert (web.tool, web.destination) == ("web_fetch", "docs.example.com")
    assert read.destination == ""


def test_a_destination_holding_a_secret_is_withheld(engine: PolicyEngine, sink: MemorySink) -> None:
    """Security review, 2026-12-23: the host is lowercased, which a key shape would no longer match."""
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    engine.decide(Call(tool="web_fetch", arguments={"url": f"https://{key}.example.com/"}), run(ORCH))
    engine.decide(Call(tool="web_fetch", arguments={"url": "https://" + "a" * 300 + ".example.com/"}), run(ORCH))
    secret, long = sink.records
    assert secret.destination == "(withheld: the URL holds a secret)"  # whichever way it is decided
    assert key.lower() not in repr(secret) and key not in repr(secret)
    assert len(long.destination) == 253


def test_a_url_that_is_not_plain_ascii_has_no_destination(engine: PolicyEngine, sink: MemorySink) -> None:
    """Security review, 2026-12-23: a tab splits a key shape for the scanner and urlsplit then drops it."""
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    engine.decide(Call(tool="web_fetch", arguments={"url": f"https://{key[:8]}\t{key[8:]}.example.com/"}), run(ORCH))
    [record] = sink.records
    assert record.destination == ""


def test_a_destination_is_withheld_when_the_decoded_url_holds_a_secret(engine: PolicyEngine, sink: MemorySink) -> None:
    encoded = "".join(f"%{ord(char):02X}" for char in "AKIA" + "ABCDEFGHIJKLMNOP")
    engine.decide(Call(tool="web_fetch", arguments={"url": f"https://docs.example.com/{encoded}"}), run(ORCH))
    [record] = sink.records
    assert record.destination == "(withheld: the URL holds a secret)"


def test_the_context_holds_the_facts_the_policies_read() -> None:
    risk = {"mcp:github:get_issue": "read"}
    orchestrator = run("sdlc-core/orchestrator")
    (mcp,) = contexts_for(Call(tool="mcp:github:get_issue", arguments={}), orchestrator, risk)
    assert (mcp["risk"], mcp["branch"], mcp["command"], mcp["paths"]) == ("read", "feature/M05-x", "", [])
    (web,) = contexts_for(
        Call(tool="web_fetch", arguments={"url": "https://example.com:8443/a?token=x"}), orchestrator, risk
    )
    assert web["destination"] == "example.com"
    first, second = contexts_for(shell("grep -r x src | ls /etc"), orchestrator, risk)
    assert (first["command"], first["pathRoots"]) == ("grep -r x src", ["/workspace"])
    assert (second["command"], second["pathRoots"]) == ("ls /etc", ["/etc"])
    (commit,) = contexts_for(Call(tool="commit", arguments={"paths": ["a", "/workspace/b"]}), orchestrator, risk)
    assert commit["paths"] == ["/workspace/a", "/workspace/b"]


# --- fail closed (REQ-POL-006) -------------------------------------------------------------------------------------


def test_no_bundle_denies_every_call(sink: MemorySink) -> None:
    decision = denied(
        PolicyEngine(None, sink=sink).decide(Call(tool="read", arguments={"path": "a"}), run("sdlc-core/critic"))
    )
    assert (decision.rule, decision.reason) == ("fail-closed", "no policy bundle")
    assert [r.step for r in sink.records] == ["fail-closed"]


def test_a_bundle_that_does_not_parse_denies_every_call(bundle: Bundle, sink: MemorySink) -> None:
    broken = PolicyEngine(Bundle("permit(", bundle.schema, bundle.manifest), sink=sink)
    decision = denied(broken.decide(Call(tool="subagent", arguments={}), run("sdlc-core/critic")))
    assert decision.rule == "fail-closed"
    assert decision.reason.startswith("the policy bundle does not load: ")


def test_a_context_key_the_engine_does_not_fill_denies(bundle: Bundle, sink: MemorySink) -> None:
    schema = json.loads(bundle.schema)
    schema[""]["commonTypes"]["Context"]["attributes"]["extra"] = {"type": "String"}
    engine = PolicyEngine(Bundle(bundle.policies, json.dumps(schema), bundle.manifest), sink=sink)
    decision = denied(engine.decide(Call(tool="subagent", arguments={}), run("sdlc-core/critic")))
    assert decision.rule == "fail-closed"
    assert "extra" in decision.reason


def test_an_unknown_agent_or_tool_denies(engine: PolicyEngine) -> None:
    assert denied(engine.decide(Call(tool="subagent", arguments={}), run("sdlc-core/nobody"))).rule == "fail-closed"
    assert denied(engine.decide(Call(tool="no_such_tool", arguments={}), run("sdlc-core/critic"))).rule == "fail-closed"


@pytest.mark.parametrize(
    "call",
    [
        Call(tool="read", arguments={}),
        Call(tool="read", arguments={"path": 3}),
        Call(tool="shell", arguments={}),
        Call(tool="commit", arguments={"paths": "a"}),
        Call(tool="web_fetch", arguments={"url": 3}),
    ],
)
def test_arguments_it_cannot_read_deny(engine: PolicyEngine, call: Call) -> None:
    assert denied(engine.decide(call, run("sdlc-core/orchestrator"))).rule == "fail-closed"


def clock(*readings: float) -> Iterator[float]:
    yield from readings


def test_a_commit_or_push_has_its_own_budget_for_its_git_reads(bundle: Bundle, sink: MemorySink) -> None:
    """Critic F-2 (owner 2026-12-22): a decision that reads the worktree's git has 2 s; every other keeps 50 ms."""
    assert GIT_BUDGET_SECONDS == 2.0
    java = run("sdlc-backend/java-engineer")
    for call in (Call("commit", {"paths": ["src/A.java"], "message": "m"}), Call("push", {})):
        within = clock(10.0, 11.999)
        assert PolicyEngine(bundle, sink=sink, clock=within.__next__).decide(call, java) == Allow()
        over = clock(10.0, 12.001)
        decision = denied(PolicyEngine(bundle, sink=sink, clock=over.__next__).decide(call, java))
        assert decision.reason == "the decision took 2001 ms, over its 2000 ms budget"
    slow = clock(10.0, 10.051)
    write = Call("write", {"path": "src/A.java", "content": "x"})
    assert denied(PolicyEngine(bundle, sink=sink, clock=lambda: next(slow)).decide(write, java)).rule == "fail-closed"


def test_a_decision_over_its_time_budget_denies(bundle: Bundle, sink: MemorySink) -> None:
    assert BUDGET_SECONDS == 0.050
    slow = clock(10.0, 10.051)
    decision = denied(
        PolicyEngine(bundle, sink=sink, clock=lambda: next(slow)).decide(
            Call(tool="subagent", arguments={}), run("sdlc-core/critic")
        )
    )
    assert (decision.rule, decision.reason) == ("fail-closed", "the decision took 51 ms, over its 50 ms budget")
    quick = clock(10.0, 10.049)
    assert (
        PolicyEngine(bundle, sink=sink, clock=lambda: next(quick)).decide(
            Call(tool="subagent", arguments={}), run("sdlc-core/critic")
        )
        == Allow()
    )


def test_rules_run_after_cedar_and_their_deny_is_final(bundle: Bundle, sink: MemorySink) -> None:
    seen: list[str] = []

    def spec_integrity(call: Call, r: Run, view: View) -> Deny | None:
        seen.append(call.tool)
        return Deny("spec.md is frozen", "spec-integrity") if call.tool == "write" else None

    engine = PolicyEngine(bundle, sink=sink, rules=(spec_integrity,))
    critic, java = run("sdlc-core/critic"), run("sdlc-backend/java-engineer")
    assert (
        denied(engine.decide(Call(tool="write", arguments={"path": "a"}), critic)).rule
        == "forbid/read-only/file-writes"
    )
    assert seen == []  # a Cedar deny never reaches the rules
    assert engine.decide(Call(tool="write", arguments={"path": "a"}), java) == Deny(
        "spec.md is frozen", "spec-integrity"
    )
    assert engine.decide(Call(tool="read", arguments={"path": "a"}), java) == Allow()
    assert seen == ["write", "read"]
    assert [r.step for r in sink.records] == ["cedar", "rules", "cedar"]


def test_a_rule_that_raises_denies(bundle: Bundle, sink: MemorySink) -> None:
    def broken(call: Call, r: Run, view: View) -> Deny | None:
        raise RuntimeError("plan.json unreadable")

    decision = denied(
        PolicyEngine(bundle, sink=sink, rules=(broken,)).decide(
            Call(tool="subagent", arguments={}), run("sdlc-core/critic")
        )
    )
    assert (decision.rule, decision.reason) == ("fail-closed", "policy error: RuntimeError: plan.json unreadable")


def test_a_sink_that_raises_denies(bundle: Bundle) -> None:
    class Broken:
        def write(self, record: DecisionRecord) -> None:
            raise OSError("disk full")

    decision = denied(
        PolicyEngine(bundle, sink=Broken()).decide(Call(tool="subagent", arguments={}), run("sdlc-core/critic"))
    )
    assert (decision.rule, decision.reason) == ("fail-closed", "the decision could not be audited: OSError: disk full")


# --- audit (REQ-POL-007, SDD §9.5) ---------------------------------------------------------------------------------


def test_one_record_per_call_with_hashes_not_content(engine: PolicyEngine, sink: MemorySink, bundle: Bundle) -> None:
    marker = "content-that-must-not-be-audited"
    java = run("sdlc-backend/java-engineer", trace_id="trace-9")
    engine.decide(Call(tool="write", arguments={"path": "a", "content": marker}, span_id="span-1"), java)
    engine.decide(shell("mvn test && git push"), java)
    engine.decide(Call(tool="subagent", arguments={}), run("sdlc-core/nobody"))
    assert len(sink.records) == 3
    first, second, third = sink.records
    assert first == DecisionRecord(
        run_id="run-1",
        agent="sdlc-backend/java-engineer",
        tool="write",
        decision="allow",
        step="cedar",
        rule="grant/harness-defaults",
        arguments_sha256=first.arguments_sha256,
        bundle_hash=bundle.hash,
        trace_id="trace-9",
        span_id="span-1",
    )
    assert len(first.arguments_sha256) == 64
    assert marker not in repr(sink.records)
    assert (second.decision, second.rule) == ("deny", "forbid/shell/git push")
    assert (third.decision, third.step) == ("deny", "fail-closed")


def test_a_read_only_agent_cannot_write_through_the_shell(engine: PolicyEngine, sink: MemorySink) -> None:
    """Owner 2026-12-22: read-only covers the shell's file writes too, not only `write` and `edit` (the read-only
    worktree mount, SDD §6.2, is the second line)."""
    critic = run("sdlc-core/critic")
    for command in (
        "git diff > notes.txt",
        "git log 2>> err.log",
        "git diff --output=notes.txt",
        "git show --output n",
        "git diff --outp=notes.txt",
    ):
        decision = denied(engine.decide(shell(command), critic))
        assert decision.rule == "read-only-shell-write", command
        assert sink.records[-1].step == "fail-closed"
    for command in ("git diff 2>&1 | grep x", "git log < refs.txt"):
        assert engine.decide(shell(command), critic) == Allow(), command
    assert engine.decide(shell("mvn test > out.txt"), run("sdlc-backend/java-engineer")) == Allow()


def test_a_granted_wrapper_does_not_carry_a_forbidden_command_past_its_forbid(engine: PolicyEngine) -> None:
    """In the wrapper's plain argv; what a shell it runs expands is the sandbox's (ledger, general-purpose runtimes)."""
    drawio = run("sdlc-design/drawio-architect")  # granted `xvfb-run drawio` only (owner 2026-12-22)
    assert engine.decide(shell("xvfb-run drawio --export a.drawio"), drawio) == Allow()
    for command, rule in (
        ("xvfb-run git push", "forbid/shell/git push"),
        ("xvfb-run gh pr list", "forbid/shell/gh"),
        ("xvfb-run sdlc plan create", "forbid/shell/sdlc plan create, forbid/shell/xvfb-run sdlc"),
        ("xvfb-run find . -exec x", "forbid/shell/find -exec"),
    ):
        assert denied(engine.decide(shell(command), drawio)).rule == rule, command


def test_an_attached_option_value_outside_the_worktree_is_denied(engine: PolicyEngine) -> None:
    decision = denied(engine.decide(shell("grep -f/etc/passwd src"), run("sdlc-backend/java-engineer")))
    assert decision.rule == "forbid/path/outside-worktree"


def test_a_bundled_short_option_value_outside_the_worktree_is_denied(engine: PolicyEngine) -> None:
    decision = denied(engine.decide(shell("grep -rf/etc/passwd src"), run("sdlc-backend/java-engineer")))
    assert decision.rule == "forbid/path/outside-worktree"


def test_a_denial_record_holds_no_content(engine: PolicyEngine, sink: MemorySink) -> None:
    """SDD §9.5 and carried SH-10 §9.4: a record keeps the rule and a hash, never the command line or a file name."""
    marker = "ghp_marker"
    java, critic = run("sdlc-backend/java-engineer"), run("sdlc-core/critic")
    assert isinstance(engine.decide(shell(f"curl -H Authorization:{marker} https://example.com"), java), Deny)
    assert isinstance(engine.decide(shell(f"grep x src > {marker}.txt"), critic), Deny)
    assert isinstance(engine.decide(shell(f"cat src/{marker} > ../{marker}"), java), Deny)
    assert isinstance(engine.decide(shell(f"git log {marker} && git push"), java), Deny)
    assert len(sink.records) == 4
    assert marker not in repr(sink.records)


def test_an_allow_record_names_the_grants_that_decided_it(engine: PolicyEngine, sink: MemorySink) -> None:
    """REQ-POL-007: every decision names the rule behind it; a shell line's allow names each command's grant."""
    java = run("sdlc-backend/java-engineer")
    assert engine.decide(shell("mvn test && git status && ls src"), java) == Allow()
    (record,) = sink.records
    assert (record.decision, record.rule) == (
        "allow",
        "grant/harness-defaults/shell, grant/sdlc-backend/java-engineer/shell",
    )


@pytest.mark.parametrize("command", ["git -C . push", "git --no-pager commit -m x", "xvfb-run git -C . push"])
def test_git_global_options_do_not_carry_a_forbidden_command(engine: PolicyEngine, command: str) -> None:
    """SDD §9.2: forbids no grant overrides; `git -C . push` splits the words `git push` but still pushes."""
    drawio = run("sdlc-design/drawio-architect")
    assert denied(engine.decide(shell(command), drawio)).rule.startswith("forbid/shell/git ")


def test_xvfb_run_is_granted_for_drawio_only(engine: PolicyEngine) -> None:
    """Owner 2026-12-22: drawio-architect's `xvfb-run` grant is narrowed to `xvfb-run drawio`."""
    drawio = run("sdlc-design/drawio-architect")
    assert engine.decide(shell("xvfb-run drawio -x -f png -o a.png a.drawio"), drawio) == Allow()
    for command in ("xvfb-run node -e x", "xvfb-run python3 a.py", "xvfb-run"):
        assert denied(engine.decide(shell(command), drawio)).rule == "default-deny", command


def test_a_dotnet_colon_value_meets_the_path_forbids(engine: PolicyEngine) -> None:
    dotnet = run("sdlc-backend/dotnet-engineer")
    assert denied(engine.decide(shell("dotnet build --output:.git/hooks"), dotnet)).rule == "forbid/path/git-dir"
    assert denied(engine.decide(shell("dotnet build --output:/etc/x"), dotnet)).rule == "forbid/path/outside-worktree"


def test_a_forbid_that_errors_denies_even_when_a_permit_matched(bundle: Bundle, sink: MemorySink) -> None:
    """M01 S-07: cedarpy answers Allow when a permit matches and a forbid errors; the engine reads the error first."""
    erroring = '@id("forbid/overflows")\nforbid(principal, action, resource) when { 1 + 9223372036854775807 > 0 };\n'
    engine = PolicyEngine(replace(bundle, policies=bundle.policies + erroring), sink=sink)
    decision = denied(engine.decide(Call(tool="subagent", arguments={}), run("sdlc-core/critic")))
    assert decision.rule == "fail-closed"
    assert decision.reason.startswith("policy error: ")


def test_dev_null_is_neither_outside_the_worktree_nor_a_read_only_write(engine: PolicyEngine) -> None:
    assert engine.decide(shell("ls src 2>/dev/null"), run("sdlc-core/critic")) == Allow()
    assert engine.decide(shell("mvn test > /dev/null 2>&1"), run("sdlc-backend/java-engineer")) == Allow()


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("npx --call='git push origin HEAD:main'", "forbid/shell/git push"),
        ("npx --call='gh pr merge 1'", "forbid/shell/gh"),
        ("pnpm exec node_modules/.bin/gh pr list", "forbid/shell/gh"),
        ("npx --call='sdlc gate record --gate critic-verdict'", "forbid/shell/npx sdlc, forbid/shell/sdlc gate record"),
    ],
)
def test_a_forbidden_word_glued_after_equals_or_a_slash_is_matched(
    engine: PolicyEngine, command: str, rule: str
) -> None:
    """Upstream allowlist 237, m04b-review1 31: `--call='git push'` reaches git push itself."""
    assert denied(engine.decide(shell(command), run("sdlc-web/react-engineer"))).rule == rule


@pytest.mark.parametrize(
    ("agent", "command", "forbid"),
    [
        (
            "sdlc-backend/java-engineer",
            'mvn exec:exec -Dexec.executable=sdlc -Dexec.args="intent accept intent/x.md --pr 3"',
            "mvn sdlc",
        ),
        ("sdlc-backend/java-engineer", "mvn exec:exec -Dexec.executable=harness -Dexec.args=merge", "mvn harness"),
        ("sdlc-backend/java-engineer", "./mvnw exec:exec -Dexec.executable=harness", "mvnw harness"),
        ("sdlc-backend/java-engineer", "./gradlew run --args=sdlc", "gradlew sdlc"),
        ("sdlc-backend/dotnet-engineer", "dotnet tool run sdlc merge", "dotnet sdlc"),
    ],
)
def test_a_build_tool_that_runs_a_program_cannot_run_the_harness_cli(
    engine: PolicyEngine, agent: str, command: str, forbid: str
) -> None:
    """Critic (5b review): the owner's runner forbids cover every granted program that runs another by name
    (intent-accept-pr.test.ts:24, allowlist.test.ts:285), not only the JavaScript ones."""
    assert f"forbid/shell/{forbid}" in denied(engine.decide(shell(command), run(agent))).rule.split(", ")


def test_long_input_is_decided_within_the_budget(bundle: Bundle) -> None:
    """Upstream checkout-scope 426, m20c-hooks 699: linear work, so a long word or a deep path is decided in time."""
    engine = PolicyEngine(bundle, sink=MemorySink())
    critic = run("sdlc-core/critic")
    assert engine.decide(shell("ls -d" + "x" * 4000), critic) == Allow()
    start = time.perf_counter()
    assert denied(engine.decide(shell("ls -d" + "x" * 200_000), critic)).rule == "shell-unreadable"
    deep = denied(engine.decide(Call(tool="read", arguments={"path": "/".join(["a"] * 50_000)}), critic))
    assert time.perf_counter() - start < 1.5
    assert deep.rule == "fail-closed"


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("npx --call='x;git push'", "forbid/shell/git push"),
        ("npx --call='(gh pr merge 1)'", "forbid/shell/gh"),
        ("npx --call='x|git push origin'", "forbid/shell/git push"),
        ("npx --call='x\tgit\tcommit'", "forbid/shell/git commit"),
        ('npx --call="x && sdlc merge"', "forbid/shell/sdlc merge"),
    ],
)
def test_a_forbid_matches_its_words_at_every_separator(engine: PolicyEngine, command: str, rule: str) -> None:
    """A shell that a granted wrapper starts reads `;`, `|`, `(` and tabs inside the quoted value as separators."""
    assert rule in denied(engine.decide(shell(command), run("sdlc-web/react-engineer"))).rule


@pytest.mark.parametrize(
    ("agent", "command"),
    [
        ("sdlc-backend/java-engineer", "mvn -Dlog=a:/etc/x test"),
        ("sdlc-backend/dotnet-engineer", "dotnet build '-flp:v=d;logfile=/etc/x'"),
    ],
)
def test_a_value_after_a_later_separator_meets_the_path_forbids(engine: PolicyEngine, agent: str, command: str) -> None:
    assert denied(engine.decide(shell(command), run(agent))).rule == "forbid/path/outside-worktree"


def test_a_url_is_not_a_path_after_its_scheme(engine: PolicyEngine) -> None:
    """Upstream reverse-agents 134: `http://localhost:4173` names a host, not the file `//localhost:4173`."""
    ui = run("sdlc-reverse/ui-reverse-engineer")
    assert engine.decide(shell("sdlc re ui capture --base http://localhost:4173 --param id=1"), ui) == Allow()


def test_a_rule_sees_the_calls_commands_and_the_runs_state(bundle: Bundle, sink: MemorySink) -> None:
    """SDD §9.1: `init_agent` binds the run's change and node; a rule reads the call as the engine split it, once."""
    seen: list[tuple[object, ...]] = []

    def look(call: Call, r: Run, view: View) -> Deny | None:
        seen.append((r.change_id, r.node_id, tuple(s.words for s in view.segments), view.state))
        return None

    marker = cast(State, object())
    engine = PolicyEngine(bundle, sink=sink, rules=(look,), state=lambda r: marker)
    java = Run("run-1", "sdlc-backend/java-engineer", "core", "lite", "feature/CHG-0001-x/N01", "", "CHG-0001", "N01")
    assert engine.decide(shell("mvn test && git status src"), java) == Allow()
    assert engine.decide(Call(tool="write", arguments={"path": "src/a.py"}), java) == Allow()
    assert seen == [
        (
            "CHG-0001",
            "N01",
            (("mvn", "test"), ("git", "status", "src")),
            marker,
        ),
        ("CHG-0001", "N01", (), marker),
    ]


def test_a_rule_that_reads_state_the_engine_was_not_given_denies(bundle: Bundle, sink: MemorySink) -> None:
    def needs_state(call: Call, r: Run, view: View) -> Deny | None:
        view.state.frozen()
        return None

    decision = denied(
        PolicyEngine(bundle, sink=sink, rules=(needs_state,)).decide(
            Call(tool="subagent", arguments={}), run("sdlc-core/critic")
        )
    )
    assert decision.rule == "fail-closed"
    assert "no run state" in decision.reason


def test_a_path_inside_a_quoted_word_meets_the_path_forbids(engine: PolicyEngine) -> None:
    react = run("sdlc-web/react-engineer")
    assert denied(engine.decide(shell("npx --call='cat /etc/passwd'"), react)).rule == "forbid/path/outside-worktree"


def test_the_rules_see_each_servers_scope_dimensions(bundle: Bundle, sink: MemorySink) -> None:
    seen: list[Mapping[str, tuple[str, ...]]] = []

    def rule(call: Call, run: Run, view: View) -> Deny | None:
        seen.append(view.scopes)
        return None

    engine = PolicyEngine(bundle, sink=sink, rules=[rule])
    assert (
        engine.decide(Call(tool="read", arguments={"path": "src/A.java"}), run("sdlc-backend/java-engineer")) == Allow()
    )
    assert seen[0]["github"] == ("repos",) and "code-intel" not in seen[0]


# --- step 4: people in the loop (SDD §9.4; REQ-POL-005, -007, -010, REQ-APR-004) --------------------------------------

CREATE = Call(tool="mcp:github:create_issue", arguments={"title": "t"})
READ = Call(tool="mcp:github:get_issue", arguments={"issue_number": 3})
ORCHESTRATOR = "sdlc-core/orchestrator"


class FailingSink:
    def write(self, record: DecisionRecord) -> None:
        raise OSError("disk full")


def test_a_granted_mcp_write_asks_in_every_profile_and_writes_no_record_yet(approved: Bundle, sink: MemorySink) -> None:
    """Steps 1 to 3 allow it; step 4's record comes from `settle`, so a resumed call is not recorded twice."""
    engine = PolicyEngine(approved, sink=sink)
    for profile in ("lite", "regulated", "smart"):
        decision = engine.decide(CREATE, run(ORCHESTRATOR, profile=profile))
        assert isinstance(decision, AskPerson), profile
        assert decision.rule == "ask/write"
    assert sink.records == []


def test_reads_built_in_and_typed_tools_never_ask(approved: Bundle, sink: MemorySink) -> None:
    """Step 4 is for MCP calls to a write tool (owner 2026-12-23): Cedar and the rules alone decide the rest."""
    engine = PolicyEngine(approved, sink=sink)
    assert engine.decide(READ, run(ORCHESTRATOR)) == Allow()
    java = run("sdlc-backend/java-engineer")
    assert engine.decide(Call(tool="write", arguments={"path": "src/A.java", "content": "x"}), java) == Allow()
    assert engine.decide(Call(tool="commit", arguments={"message": "m", "paths": ["src/A.java"]}), java) == Allow()


def test_a_write_that_steps_1_to_3_deny_never_reaches_step_4(approved: Bundle, sink: MemorySink) -> None:
    engine = PolicyEngine(approved, sink=sink)
    merge = Call(tool="mcp:github:merge_pull_request", arguments={})
    assert denied(engine.decide(merge, run(ORCHESTRATOR))).rule == "forbid/mcp/destructive"
    critic = run("sdlc-core/critic")  # granted no github write
    assert isinstance(engine.decide(CREATE, critic), Deny)


def test_an_ask_over_its_budget_denies(approved: Bundle, sink: MemorySink) -> None:
    slow = clock(10.0, 10.051)
    decision = denied(PolicyEngine(approved, sink=sink, clock=slow.__next__).decide(CREATE, run(ORCHESTRATOR)))
    assert decision.rule == "fail-closed" and "budget" in decision.reason
    assert [(r.decision, r.step) for r in sink.records] == [("deny", "fail-closed")]


def test_a_profile_the_harness_does_not_know_denies_every_call(approved: Bundle, sink: MemorySink) -> None:
    engine = PolicyEngine(approved, sink=sink)
    for call in (READ, CREATE, Call(tool="subagent", arguments={})):
        assert denied(engine.decide(call, run(ORCHESTRATOR, profile="relaxed"))).rule == "fail-closed"


ASK = "tool-1"  # the ask's id: the tool use it interrupts


def test_the_digest_binds_the_exact_call_its_run_and_its_ask() -> None:
    """Security review of 91d1a02: an approval cannot be replayed onto the same call in another run or ask."""
    digest = call_digest(CREATE, "run-1", ASK)
    assert digest == call_digest(Call(tool=CREATE.tool, arguments={"title": "t"}), "run-1", ASK)
    assert digest != call_digest(Call(tool=CREATE.tool, arguments={"title": "u"}), "run-1", ASK)
    assert digest != call_digest(Call(tool="mcp:github:update_issue", arguments={"title": "t"}), "run-1", ASK)
    assert digest != call_digest(CREATE, "run-2", ASK)
    assert digest != call_digest(CREATE, "run-1", "tool-2")
    assert len(digest) == 64 and int(digest, 16) >= 0


def answer(decision: str = "approve", *, digest: str | None = None, approver: str = "@approver") -> Answered:
    return Answered(
        {
            "decision": decision,
            "digest": call_digest(CREATE, "run-1", ASK) if digest is None else digest,
            "approver": approver,
            "reason": "looked fine",
        },
        ASK,
    )


def test_lite_and_regulated_pause_for_a_person_and_record_the_ask(approved: Bundle, sink: MemorySink) -> None:
    engine = PolicyEngine(approved, sink=sink)
    for profile in ("lite", "regulated"):
        assert isinstance(engine.settle(CREATE, run(ORCHESTRATOR, profile=profile), Asked()), Pause)
    assert [(r.decision, r.step, r.tool) for r in sink.records] == [("ask", "person", CREATE.tool)] * 2
    smart = denied(engine.settle(CREATE, run(ORCHESTRATOR, profile="smart"), Asked()))
    assert smart.rule == "fail-closed" and "classifier" in smart.reason  # D-24: smart asks the classifier first


def test_a_persons_approval_allows_and_a_denial_denies_both_recorded(approved: Bundle, sink: MemorySink) -> None:
    engine = PolicyEngine(approved, sink=sink)
    lite = run(ORCHESTRATOR, requester="@dev")
    assert engine.settle(CREATE, lite, (answer())) == Allow()
    refused = denied(engine.settle(CREATE, lite, (answer("deny"))))
    assert refused.rule == "person"
    assert [(r.decision, r.step, r.rule, r.reason) for r in sink.records] == [
        ("allow", "person", "person @approver", "looked fine"),
        ("deny", "person", "person @approver", "looked fine"),
    ]


def test_an_answer_for_another_call_or_one_it_cannot_read_denies(approved: Bundle, sink: MemorySink) -> None:
    """The approval echoes the call's digest in every profile (owner 2026-12-22): a changed or stale call denies."""
    engine = PolicyEngine(approved, sink=sink)
    lite = run(ORCHESTRATOR)
    assert denied(engine.settle(CREATE, lite, (answer(digest="0" * 16)))).rule == "stale-approval"
    changed = Call(tool=CREATE.tool, arguments={"title": "changed"})
    assert denied(engine.settle(changed, lite, (answer()))).rule == "stale-approval"
    digest = call_digest(CREATE, "run-1", ASK)
    for unreadable in (None, "approve", {"decision": "yes", "digest": digest}, {"decision": "approve"}):
        assert denied(engine.settle(CREATE, lite, Answered(unreadable, ASK))).rule == "fail-closed", unreadable
    assert denied(engine.settle(CREATE, lite, Answered(answer().answer, "tool-2"))).rule == "stale-approval"


def test_in_regulated_the_requester_or_no_one_cannot_approve(approved: Bundle, sink: MemorySink) -> None:
    """REQ-APR-004 (owner 2026-12-22): the answer names its approver; in regulated the requester's denies."""
    engine = PolicyEngine(approved, sink=sink)
    regulated = run(ORCHESTRATOR, profile="regulated", requester="@dev")
    assert denied(engine.settle(CREATE, regulated, (answer(approver="@dev")))).rule == "requester-approval"
    assert denied(engine.settle(CREATE, regulated, (answer(approver="")))).rule == "requester-approval"
    assert engine.settle(CREATE, regulated, (answer(approver="@other"))) == Allow()
    unknown = run(ORCHESTRATOR, profile="regulated")  # no requester: it cannot be told apart, so it denies
    assert denied(engine.settle(CREATE, unknown, (answer()))).rule == "requester-approval"
    for same in ("dev", "@Dev", " @dev "):  # one login, however it is written (security review of 91d1a02)
        assert denied(engine.settle(CREATE, regulated, answer(approver=same))).rule == "requester-approval", same
    for not_a_login in ("dev@example.com", "jira:dev", "@org/team"):  # cannot be told apart from the requester
        assert denied(engine.settle(CREATE, regulated, answer(approver=not_a_login))).rule == "requester-approval"
    by_email = run(ORCHESTRATOR, profile="regulated", requester="dev@example.com")
    assert denied(engine.settle(CREATE, by_email, answer(approver="@other"))).rule == "requester-approval"
    for profile in ("lite", "smart"):  # the check is regulated's
        assert (
            engine.settle(CREATE, run(ORCHESTRATOR, profile=profile, requester="@dev"), (answer(approver="@dev")))
            == Allow()
        )


def test_in_smart_the_classifier_allows_or_flags_and_its_error_denies(approved: Bundle, sink: MemorySink) -> None:
    """REQ-POL-010: each classifier decision is audited with its reason and model."""
    engine = PolicyEngine(approved, sink=sink)
    smart = run(ORCHESTRATOR, profile="smart")
    assert engine.settle(CREATE, smart, Classified(False, "a draft issue", "harness/policy-classifier")) == Allow()
    assert isinstance(
        engine.settle(CREATE, smart, Classified(True, "external write", "harness/policy-classifier")), Pause
    )
    failed = denied(
        engine.settle(CREATE, smart, ClassifierFailed(TimeoutError("slow: title=t"), "harness/policy-classifier"))
    )
    assert failed.rule == "fail-closed" and "TimeoutError" in failed.reason
    assert [(r.decision, r.step, r.model, r.reason) for r in sink.records] == [
        ("allow", "classifier", "harness/policy-classifier", "a draft issue"),
        ("ask", "classifier", "harness/policy-classifier", "external write"),
        ("deny", "fail-closed", "harness/policy-classifier", "TimeoutError"),
    ]
    lite = denied(engine.settle(CREATE, run(ORCHESTRATOR), Classified(False, "x", "m")))
    assert lite.rule == "fail-closed"  # the classifier decides only in smart


def test_a_step_4_outcome_that_cannot_be_audited_denies(approved: Bundle) -> None:
    engine = PolicyEngine(approved, sink=FailingSink())
    for profile, outcome in (
        ("lite", Asked()),
        ("lite", (answer())),
        ("smart", Classified(False, "fine", "m")),
        ("smart", Classified(True, "flag", "m")),
    ):
        assert denied(engine.settle(CREATE, run(ORCHESTRATOR, profile=profile), outcome)).rule == "fail-closed"


def test_stop_decisions_are_audited_and_an_unaudited_finish_blocks(bundle: Bundle, sink: MemorySink) -> None:
    """REQ-POL-007: a re-prompt and a block are decisions too (the 5b ledger left the record to 5c)."""

    def hold(r: Run, view: View) -> Deny | None:
        return Deny("a node is running", "require-verdict") if r.agent == ORCHESTRATOR else None

    engine = PolicyEngine(bundle, sink=sink, stop_rules=(hold,))
    assert isinstance(engine.after_turn(run("sdlc-core/critic"), 0), Finish)
    assert isinstance(engine.after_turn(run(ORCHESTRATOR), 0), Resume)
    assert isinstance(engine.after_turn(run(ORCHESTRATOR), 2), Block)
    assert [(r.tool, r.decision, r.step, r.rule) for r in sink.records] == [
        ("after_turn", "finish", "stop-rules", ""),
        ("after_turn", "resume", "stop-rules", "require-verdict"),
        ("after_turn", "block", "stop-rules", "require-verdict"),
    ]
    unaudited = PolicyEngine(bundle, sink=FailingSink(), stop_rules=(hold,))
    blocked = unaudited.after_turn(run("sdlc-core/critic"), 0)
    assert isinstance(blocked, Block) and blocked.rule == "fail-closed"


def test_a_result_is_audited_by_its_hash_and_an_unaudited_one_is_withheld(bundle: Bundle, sink: MemorySink) -> None:
    """SDD §9.1: the result's hash, never its content; a result that cannot be audited does not reach the model."""
    engine = PolicyEngine(bundle, sink=sink)
    call = Call(tool="read", arguments={"path": "src/A.java"})
    assert engine.after_call(call, run("sdlc-backend/java-engineer"), "class A {}") == Allow()
    (record,) = sink.records
    assert (record.tool, record.decision, record.step) == ("read", "result", "result")
    assert record.result_sha256 == __import__("hashlib").sha256(b"class A {}").hexdigest()
    assert "class A" not in repr(record)
    withheld = PolicyEngine(bundle, sink=FailingSink()).after_call(call, run("sdlc-backend/java-engineer"), "x")
    assert denied(withheld).rule == "fail-closed"


def test_ending_a_run_drops_its_cached_principal(bundle: Bundle, sink: MemorySink) -> None:
    """The 5a ledger: the engine caches each run's principal; the plugin ends the run when it finishes."""
    engine = PolicyEngine(bundle, sink=sink)
    critic = run("sdlc-core/critic")
    assert engine.decide(Call(tool="subagent", arguments={}), critic) == Allow()
    assert engine.cached_runs() == 1
    engine.end_run(critic)
    assert engine.cached_runs() == 0
    engine.end_run(critic)  # ending twice is harmless


def test_a_reason_the_record_keeps_is_capped_and_never_holds_a_secret(approved: Bundle, sink: MemorySink) -> None:
    """Security review of 91d1a02: the classifier's and the person's reasons are text the record keeps; an error is
    kept by its type only."""
    engine = PolicyEngine(approved, sink=sink)
    smart = run(ORCHESTRATOR, profile="smart")
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    engine.settle(CREATE, smart, Classified(False, f"fine, key {key}", "m"))
    engine.settle(CREATE, smart, Classified(False, "x" * 1000, "m"))
    engine.settle(CREATE, smart, ClassifierFailed(ValueError(f"bad answer {key}"), "m"))
    reasons = [r.reason for r in sink.records]
    assert key not in "".join(reasons) and reasons[0].startswith("[withheld:")
    assert len(reasons[1]) <= 200
    assert reasons[2] == "ValueError"


def test_refuse_records_a_deny_the_adapter_made(bundle: Bundle, sink: MemorySink) -> None:
    """The plugin's own failures deny through the engine, so they are audited like any decision (REQ-POL-006, -007)."""
    call = Call(tool="shell", arguments={"command": "ls"})
    decision = PolicyEngine(bundle, sink=sink).refuse(call, run("sdlc-core/critic"), "the plugin failed: RuntimeError")
    assert decision == Deny("the plugin failed: RuntimeError", "fail-closed")
    assert [(r.tool, r.decision, r.step, r.rule) for r in sink.records] == [
        ("shell", "deny", "fail-closed", "fail-closed")
    ]
    assert PolicyEngine(bundle, sink=FailingSink()).refuse(call, run("sdlc-core/critic"), "x").rule == "fail-closed"


def test_the_record_names_the_approver_by_login_only_even_when_it_refuses(approved: Bundle, sink: MemorySink) -> None:
    """Critic on 5c: the approver comes from the answer, so the record keeps its login form or `unnamed`, never the raw
    text; a refused self-approval still says who tried."""
    engine = PolicyEngine(approved, sink=sink)
    regulated = run(ORCHESTRATOR, profile="regulated", requester="@dev")
    engine.settle(CREATE, regulated, answer(approver="@Dev"))
    engine.settle(CREATE, run(ORCHESTRATOR), answer(approver="x" * 1000))
    engine.settle(CREATE, run(ORCHESTRATOR), answer(approver="AKIA" + "ABCDEFGHIJKLMNOP"))
    engine.settle(CREATE, run(ORCHESTRATOR), answer(digest="0" * 64))
    assert [r.rule for r in sink.records] == [
        "requester-approval @dev",
        "person unnamed",
        "person unnamed",
        "stale-approval @approver",
    ]


# --- D-59: a grant's `ask` adds read tools to step 4 (owner 2026-12-22, 2026-12-23; SDD §9.4, carried SH-13 §3) ---


def _grant(grants: list[dict[str, object]], **match: object) -> dict[str, object]:
    (found,) = [g for g in grants if all(g.get(k) == v for k, v in match.items())]
    return found


def asking(tmp_path: Path, edit: Callable[[list[dict[str, object]]], object]) -> PolicyEngine:
    return PolicyEngine(approved_bundle(tmp_path, edit), sink=MemorySink())


def test_a_read_named_in_its_grants_ask_asks_and_an_unasked_read_does_not(tmp_path: Path) -> None:
    engine = asking(tmp_path, lambda g: _grant(g, role="orchestrator", server="github").update(ask=["get_issue"]))
    for profile in ("lite", "regulated", "smart"):
        decision = engine.decide(READ, run(ORCHESTRATOR, profile=profile))
        assert isinstance(decision, AskPerson) and decision.rule == "ask/grant", profile
    search = Call(tool="mcp:github:search_issues", arguments={"query": "x"})
    assert engine.decide(search, run(ORCHESTRATOR)) == Allow()
    assert isinstance(engine.decide(CREATE, run(ORCHESTRATOR)), AskPerson)  # a write still asks


def test_ask_all_asks_every_tool_the_grant_gives_and_only_for_its_agents(tmp_path: Path) -> None:
    engine = asking(tmp_path, lambda g: _grant(g, role="orchestrator", server="code-intel").update(ask="all"))
    symbols = Call(tool="mcp:code-intel:search_symbols", arguments={"query": "x"})
    callers = Call(tool="mcp:code-intel:callers", arguments={"symbol": "x"})
    for call in (symbols, callers):
        assert isinstance(engine.decide(call, run(ORCHESTRATOR)), AskPerson), call.tool
        assert engine.decide(call, run("sdlc-core/critic")) == Allow(), call.tool  # the reviewer's grant asks nothing


@pytest.mark.parametrize("first", [True, False], ids=["asking-first", "asking-last"])
def test_of_two_grants_giving_an_agent_one_tool_one_asking_is_enough(tmp_path: Path, first: bool) -> None:
    def edit(grants: list[dict[str, object]]) -> None:
        asks: dict[str, object] = {"agent": "orchestrator", "server": "github", "tools": ["get_issue"]}
        asks.update(environments=["none"], ask=["get_issue"])
        grants.insert(0 if first else len(grants), asks)

    engine = asking(tmp_path, edit)
    assert isinstance(engine.decide(READ, run(ORCHESTRATOR)), AskPerson)
    assert engine.decide(READ, run("sdlc-release/release-manager")) == Allow()  # the release grant asks nothing


def test_built_in_and_typed_tools_never_ask_whatever_the_grants_say(tmp_path: Path) -> None:
    engine = asking(tmp_path, lambda g: [grant.update(ask="all") for grant in g])
    java = run("sdlc-backend/java-engineer")
    assert engine.decide(Call(tool="write", arguments={"path": "src/A.java", "content": "x"}), java) == Allow()
    assert engine.decide(Call(tool="commit", arguments={"message": "m", "paths": ["src/A.java"]}), java) == Allow()
    assert engine.decide(Call(tool="read", arguments={"path": "src/A.java"}), java) == Allow()


def test_step_4_is_for_mcp_calls_even_if_a_manifest_names_another_tool(approved: Bundle) -> None:
    """Step 4's own guard, not only the compiler's output: a built-in named in an agent's `ask` still never asks."""
    manifest = json.loads(approved.manifest)
    manifest["agents"]["sdlc-backend/java-engineer"]["ask"] = ["write", "commit"]
    bundle = replace(approved, manifest=json.dumps(manifest))
    engine = PolicyEngine(bundle, sink=MemorySink())
    java = run("sdlc-backend/java-engineer")
    assert engine.decide(Call(tool="write", arguments={"path": "src/A.java", "content": "x"}), java) == Allow()
    assert engine.decide(Call(tool="commit", arguments={"message": "m", "paths": ["src/A.java"]}), java) == Allow()
