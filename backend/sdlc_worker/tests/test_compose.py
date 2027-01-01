"""One composer for a node's run (SDD §6.1 steps 2-4, §6.2, §6.7, §12; advisor 2026-12-24): the run's model choice
gives the record's `model`, the gateway's model and its max_tokens, the tally's chain; the policy bundle's hash, the
definitions commit and the Strands version complete the start record's fields; the agent definition gives the
instructions, skills, read-only and limits (plan.json's raised ones overriding them). A resume composes from the
record's model, never a new route choice (D-55)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from local_sandbox import NotASandboxLocalEnvironment
from policy_bundles import approved_bundle
from scratch import IDENTITY, git
from sdlc_core.definitions import load_agent, load_skills
from sdlc_core.load import parse_frontmatter, read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import Run
from sdlc_runtime.build import EXTRACTOR
from sdlc_runtime.plugin import Limits
from sdlc_runtime.routes import ECONOMY, chains, max_tokens_for, model_of, prices, route_for
from sdlc_runtime.wiring import Readers
from sdlc_worker.compose import Definitions, Gateway, Identity, compose
from sdlc_worker.run import Prepared, Started
from test_plan_claim import edit, plan

pytestmark = pytest.mark.usefixtures("no_actor")

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
ANALYST = load_agent(ROOT / "definitions/agents/sdlc-core/requirements-analyst.md")
SKILLS = load_skills(ROOT / "definitions/skills")
CONTRACT = parse_frontmatter((ROOT / "definitions/agents/_contract.md").read_text())[1].strip()  # D-73
NODE = "N02-requirements"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


def composed(repo: Path, tmp_path: Path, bundle: Bundle, register: Model = REGISTER, **over: Any) -> Any:
    return compose(
        repo,
        NODE,
        definitions=Definitions(ANALYST, SKILLS, commit="a" * 40, contract=CONTRACT),
        gateway=Gateway("http://gateway.test", register, RULES),
        bundle=bundle,
        identity=over.pop("identity", Identity(squad="core", profile="lite", requester="@dev")),
        volume=tmp_path / "volume",
        memory_root=tmp_path / "memory",
        repository="org/app",
        squad_session_id="SQS-core-01JZ0000000000000000000000",
        readers=Readers(changes=lambda: repo / ".harness" / "changes"),
        prompt="Write the requirements.",
        **over,
    )


def started(
    setup: Any,
    tmp_path: Path,
    node: dict[str, Any],
    *,
    git: Any = None,
    engine: Any = None,
    volume: Path | None = None,
    code_intel: Callable[[], dict[str, Any]] | None = None,
) -> Started:
    run = setup.run("run-1", "feature/CHG-0001-statements--N02-requirements")
    prepared = Prepared(tmp_path / "worktree", NotASandboxLocalEnvironment(), git=git, code_intel=code_intel)
    records = hooks(volume or tmp_path / "volume")
    engine = engine or cast(Any, object())
    return Started(run, node, prepared, "key-run-1", engine, cast(Any, None), setup.fields, records, Direct())


class FakeGit:
    """The worker's git port: runs the check it is given, as the workspace does under the freeze, and hands its push's
    move to the record before anything is sent."""

    def __init__(self) -> None:
        self.committed: list[tuple[list[str], str]] = []
        self.move, self.pushes = ("a" * 40, "b" * 40), 0

    def commit(self, paths: Any, message: str, *, check: Callable[[], None]) -> str:
        check()
        self.committed.append((list(paths), message))
        return "c" * 40

    def push(self, record: Callable[[str, str], None]) -> Any:
        from sdlc_worker.run import Pushed

        record(*self.move)
        self.pushes += 1
        return Pushed("feature/x", *self.move)

    def push_key(self) -> str:
        return f"push:feature/x:{self.move[0]}"

    def landed(self) -> str | None:
        self.reconciled = getattr(self, "reconciled", 0) + 1
        return None


class Direct:
    """The run's keyed calls, recorded: each call's tool and key, sent straight through."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.reconciles: list[Callable[[], Any]] = []

    def call(self, tool: str, key: str, send: Callable[[], Any], reconcile: Callable[[], Any]) -> Any:
        self.calls.append((tool, key))
        self.reconciles.append(reconcile)
        return send()


class FakeEngine:
    def __init__(self, decision: Any) -> None:
        self.decision, self.calls = decision, list[Any]()

    def decide(self, call: Any, run: Any) -> Any:
        self.calls.append((call, run))
        return self.decision


def names(agent: Any) -> set[str]:
    return {getattr(t, "tool_name", None) or t.__name__ for t in agent.tools}


def stepping_down() -> Model:
    """harness/analyst bound to harness/coding, opted in and scored for economy: its run steps down at 80%."""
    data = read_data(ROOT / "governance/models.yaml")
    alias = data["aliases"]["harness/analyst"]
    alias["bindings"]["strands"] = {"route": "harness/coding", "stepDown": True}
    alias["governance"]["evalScores"]["economy"] = 1.0
    return Model.model_validate(data)


def spent(repo: Path, usd: float, budget: float = 100.0) -> None:
    edit(repo, lambda p: p.update(spentUsd=usd, budgetUsd=budget))


def test_a_new_runs_fields_chain_and_prices_come_from_its_one_route_choice(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    setup = composed(repo, tmp_path, bundle)
    choice = route_for("harness/analyst", REGISTER, spent=0.0, budget=plan(repo).get("budgetUsd"))
    assert setup.fields == {
        "model": model_of(choice),
        "definitionsCommit": "a" * 40,
        "strandsVersion": "1.69.0",
        "policyBundle": bundle.hash,
        "traceId": plan(repo)["trace"]["traceId"],  # D-70: the change's trace
    }
    assert setup.chain == chains(RULES)[str(choice.route)]
    assert setup.prices == prices(RULES)
    assert setup.run_budget is None and setup.prompt == "Write the requirements."  # no node or config budget


def test_a_runs_budget_is_its_nodes_else_the_configs_per_run_budget(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """SDD §6.7, owner 2026-12-24: the node's budgetUsd, else `.harness/config.yaml` budgets.perRunUsd."""
    repo = change()
    config = repo / ".harness/config.yaml"
    config.write_text(config.read_text() + "budgets:\n  perRunUsd: 3.0\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: a per-run budget (fixture)")
    assert composed(repo, tmp_path, bundle).run_budget == 3.0
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == NODE).update(budgetUsd=2.0))
    assert composed(repo, tmp_path, bundle).run_budget == 2.0


def test_the_run_identity_is_the_definitions_agent_on_the_plans_change_and_node(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    run = composed(repo, tmp_path, bundle).run("run-1", "feature/x")
    assert run == Run(
        "run-1",
        "sdlc-core/requirements-analyst",
        "core",
        "lite",
        "feature/x",
        trace_id=plan(repo)["trace"]["traceId"],  # D-70: the change's trace
        change_id="CHG-0001",
        node_id=NODE,
        requester="@dev",
    )


def test_the_agent_is_built_on_the_routes_gateway_model_with_the_definitions_instructions_skills_and_limits(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    setup = composed(repo, tmp_path, bundle)
    route = setup.fields["model"]["route"]
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}))
    assert agent.model.get_config()["model_id"] == f"litellm_proxy/{route}" and agent.alias == route  # proxy mode
    assert agent.model.get_config()["params"] == {"max_tokens": max_tokens_for(route, RULES)}
    assert agent.extractor.get_config()["model_id"] == f"litellm_proxy/{EXTRACTOR}"
    assert agent.extractor.get_config()["params"] == {"max_tokens": max_tokens_for(EXTRACTOR, RULES)}
    assert agent.instructions == f"{CONTRACT}\n\n{ANALYST.prompt.strip()}"  # the contract first (D-73)
    assert [s.name for s in agent.skills] == ANALYST.definition["skills"]
    assert agent.limits == Limits(100, 300) and agent.read_only is False
    assert agent.session_id == "run-1" and agent.repository == "org/app"
    assert (
        agent.model.tags
        == agent.extractor.tags
        == {  # REQ-MDL-003: the gateway's logs name the run's change
            "x-harness-run-id": "run-1",
            "x-harness-agent-id": f"{ANALYST.plugin}/{ANALYST.id}",
            "x-harness-change-id": "CHG-0001",
            "x-harness-node-id": NODE,
            "x-harness-squad": "core",
        }
    )


def test_limits_a_person_raised_on_the_node_override_its_agents_each_on_its_own(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    setup = composed(repo, tmp_path, bundle)
    agent = setup.agent(started(setup, tmp_path, {"id": NODE, "limits": {"maxTurns": 150}}))
    assert agent.limits == Limits(150, 300)


def test_a_new_run_past_80_percent_steps_down_and_every_part_follows_the_economy_route(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    spent(repo, 85.0)
    setup = composed(repo, tmp_path, bundle, stepping_down())
    assert setup.fields["model"] == {"alias": "harness/analyst", "route": ECONOMY}
    assert setup.chain == chains(RULES)[ECONOMY]
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}))
    assert agent.model.get_config()["model_id"] == f"litellm_proxy/{ECONOMY}" and agent.alias == ECONOMY


def test_a_resume_composes_from_its_records_model_whatever_the_plan_spent_since(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The exit row "raising the node's limits resumes it" meeting the economy rule (advisor 2026-12-24)."""
    repo = change()
    spent(repo, 90.0)
    recorded = {"alias": "harness/analyst", "route": "harness/coding"}
    setup = composed(repo, tmp_path, bundle, stepping_down(), model=recorded)
    assert setup.fields["model"] == recorded
    assert setup.chain == chains(RULES)["harness/coding"]


def test_a_pinned_run_runs_on_its_pins_model_at_its_aliass_max_tokens(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-24: the alias's own route sets a pinned run's max_tokens (harness/analyst: harness/reasoning)."""
    repo = change()
    pin = "harness/pin/claude-opus-5-5"
    setup = composed(repo, tmp_path, bundle, model={"alias": "harness/analyst", "pin": pin})
    assert setup.fields["model"] == {"alias": "harness/analyst", "pin": pin}
    assert setup.chain == [RULES["pins"][pin]]
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}))
    assert agent.model.get_config()["model_id"] == f"litellm_proxy/{pin}" and agent.alias == pin
    assert agent.model.get_config()["params"] == {"max_tokens": max_tokens_for("harness/reasoning", RULES)}


def test_definitions_for_another_agent_than_the_nodes_are_refused(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    from sdlc_state.errors import RefusedError

    repo = change()
    with pytest.raises(RefusedError, match="N02-requirements runs requirements-analyst, not spec-author"):
        compose(
            repo,
            NODE,
            definitions=Definitions(
                load_agent(ROOT / "definitions/agents/sdlc-core/spec-author.md"), SKILLS, "a" * 40, contract=CONTRACT
            ),
            gateway=Gateway("http://gateway.test", REGISTER, RULES),
            bundle=bundle,
            identity=Identity(squad="core", profile="lite", requester="@dev"),
            volume=tmp_path / "volume",
            memory_root=tmp_path / "memory",
            repository="org/app",
            squad_session_id="SQS-core-01JZ0000000000000000000000",
            readers=Readers(),
            prompt="Write the spec.",
        )


def test_every_agent_gets_plan_status_and_a_writer_node_commit_and_push(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """SDD §7: `plan_status` all, `commit` and `push` writer nodes (carried D-48's writer: an output outside the
    change's state)."""
    repo = change()
    setup = composed(repo, tmp_path, bundle)
    assert names(setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit()))) == {
        "plan_status",
        "commit",
        "push",
    }
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == NODE).update(outputs=[".harness/changes/CHG-0001/x"]))
    reader = composed(repo, tmp_path, bundle)
    assert names(reader.agent(started(reader, tmp_path, {"id": NODE}, git=FakeGit()))) == {"plan_status"}


def test_a_writer_without_the_workers_git_gets_no_commit_or_push(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    setup = composed(change(), tmp_path, bundle)
    assert names(setup.agent(started(setup, tmp_path, {"id": NODE}))) == {"plan_status"}


def test_the_commit_tools_git_decides_the_same_call_again_under_the_freeze(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Security review of 8f10dc8: the port's check is the engine's decision on this commit, for this run; anything
    but Allow refuses."""
    from sdlc_policy.engine import Allow, AskPerson, Call, Deny
    from sdlc_worker.compose import Decided

    setup = composed(change(), tmp_path, bundle)
    run = setup.run("run-1", "feature/x")
    git, engine = FakeGit(), FakeEngine(Allow())
    decided = Decided(git, cast(Any, engine), run, hooks(tmp_path), Direct())
    assert decided.commit(["docs/a.md"], "docs: a") == "c" * 40 and decided.push() == "feature/x"
    assert engine.calls == [(Call("commit", {"paths": ["docs/a.md"], "message": "docs: a"}), run)]
    for refusal in (Deny("deny-secrets: an access key", rule="deny-secrets"), AskPerson("a person decides", "ask")):
        engine.decision = refusal
        with pytest.raises(ValueError, match=r"deny-secrets|a person decides"):  # the workspace makes it a ToolError
            Decided(FakeGit(), cast(Any, engine), run, hooks(tmp_path), Direct()).commit(["docs/a.md"], "docs: a")


def hooks(volume: Path) -> Any:
    from sdlc_state.hook_records import HookRecords

    return HookRecords.on_volume(
        volume, squad_session_id="SQS-core-01JZ0000000000000000000000", change_id="CHG-0001", agent="x", run_id="run-1"
    )


def moves(volume: Path) -> list[tuple[str, str]]:
    path = volume / "changes" / "CHG-0001" / "sessions" / "commits" / "CHG-0001" / "run-1.jsonl"
    return [(m["from"], m["to"]) for m in map(json.loads, path.read_text().splitlines())] if path.exists() else []


def test_a_push_records_the_move_it_made_for_the_review_readers(tmp_path: Path) -> None:
    """Owner decision 115, review-authors.test.ts:88: from the fetched tip to what was pushed; a push that sent
    nothing records nothing."""
    from sdlc_policy.engine import Allow
    from sdlc_worker.compose import Decided

    git = FakeGit()
    decided = Decided(git, cast(Any, FakeEngine(Allow())), cast(Any, None), hooks(tmp_path), Direct())
    assert decided.push() == "feature/x"
    assert moves(tmp_path) == [("a" * 40, "b" * 40)]
    git.move = ("b" * 40, "b" * 40)
    decided.push()
    assert moves(tmp_path) == [("a" * 40, "b" * 40)] and git.pushes == 2


def test_a_push_whose_record_cannot_be_written_fails_the_tool_call_and_sends_nothing(tmp_path: Path) -> None:
    """Owner 2026-12-24: a record not written fails the tool call. It is written before the push sends anything
    (security review of 7fc6a1f), so a retry after the failure still records the move: a push that had already
    landed would find nothing left to move and leave its commits to no run."""
    from sdlc_policy.engine import Allow
    from sdlc_tools import ToolError
    from sdlc_worker.compose import Decided

    (tmp_path / "changes").write_text("not a directory\n")
    git = FakeGit()
    decided = Decided(git, cast(Any, FakeEngine(Allow())), cast(Any, None), hooks(tmp_path), Direct())
    with pytest.raises(ToolError, match="did not push: its commit record could not be written"):
        decided.push()
    assert git.pushes == 0
    (tmp_path / "changes").unlink()
    assert decided.push() == "feature/x"
    assert moves(tmp_path) == [("a" * 40, "b" * 40)] and git.pushes == 1


def test_the_push_tool_records_into_the_runs_own_hook_records(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The run writes its records once it is prepared; its push tool appends its moves to those same records, never to
    records it builds again from the definition (advisor review of the hook records)."""
    setup = composed(change(), tmp_path, bundle)
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit(), volume=tmp_path / "the-runs"))
    push = next(t for t in agent.tools if getattr(t, "tool_name", None) == "push")
    assert push._tool_func({"toolUseId": "t1", "input": {}})["status"] == "success"
    assert moves(tmp_path / "the-runs") == [("a" * 40, "b" * 40)] and moves(tmp_path / "volume") == []


def test_web_fetch_is_given_to_an_agent_that_lists_it_only_with_the_web_proxy(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """§9.6, S-16: the worker's own fetch through the egress proxy's web route; its summarizer on harness/bounded,
    tallied (owner 2026-12-24). Without the proxy the tool is left out: nothing else reaches the web."""
    from sdlc_runtime.web import WebProxy

    repo = change()
    without = composed(repo, tmp_path, bundle)
    assert "web_fetch" not in names(without.agent(started(without, tmp_path, {"id": NODE}, git=FakeGit())))
    proxy = WebProxy("http://egress-proxy:3129", "worker", "a-test-password")
    setup = composed(repo, tmp_path, bundle, web=proxy)
    assert "web_fetch" in names(setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit())))


def test_a_readers_context_has_no_git_to_use() -> None:
    from sdlc_tools import ToolError
    from sdlc_worker.compose import _NoGit

    with pytest.raises(ToolError, match="commits nothing"):
        _NoGit().commit(["a.md"], "docs: a")
    with pytest.raises(ToolError, match="pushes nothing"):
        _NoGit().push()


def test_the_checkouts_plan_reader_reads_the_plan_as_it_is_now(change: Callable[..., Path], tmp_path: Path) -> None:
    """Advisor 2026-12-24: deny-default-branch reads the node's lease against now, so the plan is read on every
    decision from the person's checkout, which the heartbeat renews; a snapshot would deny once the first lease
    ran out. The change records come from the checkout too, never the worktree."""
    from sdlc_worker.compose import checkout_readers

    repo = change()
    readers = checkout_readers(repo)
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == NODE).update(budgetUsd=2.0))  # a later write
    plan_now = readers.plan()
    assert plan_now is not None
    assert next(n for n in plan_now["nodes"] if n["id"] == NODE)["budgetUsd"] == 2.0
    assert readers.changes() == repo / ".harness" / "changes"
    assert checkout_readers(tmp_path / "nowhere").plan() is None  # unreadable: what needs it denies


SPEC_AUTHOR = load_agent(ROOT / "definitions/agents/sdlc-core/spec-author.md")
CRITIC = load_agent(ROOT / "definitions/agents/sdlc-core/critic.md")
SERVER = {"command": "docker", "args": ["exec", "-i", "sdlc-run-run-1", "harness-code-intel-mcp"], "env": {}}


class Graphs:
    """The workspace's code-intel: counts the graphs it built, then gives the server's entry (or raises)."""

    def __init__(self, error: Exception | None = None) -> None:
        self.built, self.error = 0, error

    def __call__(self) -> dict[str, Any]:
        self.built += 1
        if self.error is not None:
            raise self.error
        return dict(SERVER)


def as_agent(repo: Path, tmp_path: Path, bundle: Bundle, agent: Any, *, retarget: bool = True, **over: Any) -> Any:
    """The node run by `agent` in place of the analyst (`retarget`: the plan is edited to say so)."""
    if retarget:
        edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == NODE).update(agent=agent.id))
    fields: dict[str, Any] = {
        "definitions": Definitions(agent, SKILLS, commit="a" * 40, contract=CONTRACT),
        "gateway": Gateway("http://gateway.test", REGISTER, RULES),
        "bundle": bundle,
        "identity": Identity(squad="core", profile="lite", requester="@dev"),
        "volume": tmp_path / "volume",
        "memory_root": tmp_path / "memory",
        "repository": "org/app",
        "squad_session_id": "SQS-core-01JZ0000000000000000000000",
        "readers": Readers(changes=lambda: repo / ".harness" / "changes"),
        "prompt": "Write the specification.",
    }
    return compose(repo, NODE, **(fields | over))


def test_a_writable_run_granted_code_intel_builds_its_graph_then_gets_its_granted_tools_and_no_others(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """SDD §6.8 (owner 2026-12-25): the server's tools reach the model only as the bundle grants them (the client
    lists no others), each named as the engine's `mcp:<server>:<tool>`, mapped forward from the grant (a tool's name
    may hold `_`). A server that does not start raises at load (the owner: a required server's failure fails the
    run), never Strands' skip."""
    import re

    from sdlc_policy.compile import mcp_tools

    setup = as_agent(change(), tmp_path, bundle, SPEC_AUTHOR)
    graphs = Graphs()
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit(), code_intel=graphs))
    tools = [name.removeprefix("mcp:code-intel:") for name in mcp_tools(bundle, "sdlc-core/spec-author")]
    assert tools and graphs.built == 1
    assert agent.mcp_servers == {
        "code-intel": SERVER
        | {"continue_on_error": False, "tool_filters": {"allowed": [f"^{re.escape(t)}$" for t in tools]}}
    }
    assert agent.tool_names == {f"code-intel_{t}": f"mcp:code-intel:{t}" for t in tools}


def test_a_resumed_run_builds_its_graph_again(change: Callable[..., Path], tmp_path: Path, bundle: Bundle) -> None:
    """A resume is a new process on the kept worktree (§6.1 5a): its server and graph are started again."""
    repo = change()
    setup = as_agent(repo, tmp_path, bundle, SPEC_AUTHOR)
    resumed = as_agent(repo, tmp_path, bundle, SPEC_AUTHOR, retarget=False, model=setup.fields["model"])
    graphs = Graphs()
    agent = resumed.agent(started(resumed, tmp_path, {"id": NODE}, git=FakeGit(), code_intel=graphs))
    assert graphs.built == 1 and set(agent.mcp_servers or {}) == {"code-intel"}


def test_a_read_only_run_gets_no_code_intel_and_builds_no_graph(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Writable runs only in M06 (owner 2026-12-25), whatever the grant: the critic is granted code-intel."""
    setup = as_agent(change(), tmp_path, bundle, CRITIC)
    graphs = Graphs()
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}, code_intel=graphs))
    assert (graphs.built, agent.mcp_servers, dict(agent.tool_names)) == (0, None, {})


def test_a_run_under_a_bundle_granting_no_code_intel_builds_no_graph(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    """This repository's own bundle: code-intel is still proposed (REQ-MCP-006), so no tool of it is granted."""
    from sdlc_policy.compile import compile_bundle

    setup = as_agent(change(), tmp_path, compile_bundle(ROOT), SPEC_AUTHOR)
    graphs = Graphs()
    agent = setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit(), code_intel=graphs))
    assert (graphs.built, agent.mcp_servers, dict(agent.tool_names)) == (0, None, {})


def test_a_graph_that_cannot_be_built_fails_the_runs_start(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The owner (2026-12-25): a required server's failure fails the run, before its first turn."""
    from sdlc_worker.container import DockerError

    setup = as_agent(change(), tmp_path, bundle, SPEC_AUTHOR)
    graphs = Graphs(DockerError("docker exec failed (1): extract"))
    with pytest.raises(DockerError):
        setup.agent(started(setup, tmp_path, {"id": NODE}, git=FakeGit(), code_intel=graphs))


def test_a_push_goes_out_under_its_operation_key_and_its_result_names_the_pushed_head(tmp_path: Path) -> None:
    """REQ-RUN-015: the key is the git port's (the branch and the run's head before the fetch and rebase); the result
    is the ref and the commit pushed; its reconcile is the port's landed check."""
    from sdlc_policy.engine import Allow
    from sdlc_worker.compose import Decided

    git, keyed = FakeGit(), Direct()
    decided = Decided(git, cast(Any, FakeEngine(Allow())), cast(Any, None), hooks(tmp_path), keyed)
    assert decided.push() == "feature/x"
    assert keyed.calls == [("push", "push:feature/x:" + "a" * 40)] and git.pushes == 1
    assert keyed.reconciles[0]() is None and git.reconciled == 1


def test_a_pushs_result_is_the_ref_and_sha_and_a_landed_reconcile_names_the_remote_head(tmp_path: Path) -> None:
    from sdlc_policy.engine import Allow
    from sdlc_worker.compose import Decided

    class Landed(FakeGit):
        def landed(self) -> str | None:
            return "e" * 40

    results: list[Any] = []

    class Keep(Direct):
        def call(self, tool: str, key: str, send: Callable[[], Any], reconcile: Callable[[], Any]) -> Any:
            results.extend([send(), reconcile()])
            return results[0]

    decided = Decided(Landed(), cast(Any, FakeEngine(Allow())), cast(Any, None), hooks(tmp_path), Keep())
    decided.push()
    assert results == [
        {"ref": "refs/heads/feature/x", "sha": "b" * 40},
        {"ref": "refs/heads/feature/x", "sha": "e" * 40},
    ]


def test_the_runs_key_grant_is_its_squad_the_gateway_names_its_calls_use_and_the_containers_wall_time(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """SDD §12: the key is limited to the run's route (its step-down or pin instead, D-55, D-28), `harness/bounded`
    for its memory extractor and web summarizer, and in the smart profile `harness/policy-classifier`; it lives the
    container's wall time (ADR-0015 decision 7), 7200 s by default. Each name is the one its call asks the gateway."""
    from sdlc_worker.run import Grant

    repo = change()
    choice = route_for("harness/analyst", REGISTER, spent=0.0, budget=plan(repo).get("budgetUsd"))
    core = Identity(squad="core", profile="lite", requester="@dev", platform="payments")
    lite = composed(repo, tmp_path, bundle, identity=core)
    models = tuple(sorted({str(choice.route), "harness/bounded"}))
    assert lite.grant == Grant(squad="payments/core", models=models, minutes=120)
    smart_id = Identity(squad="core", profile="smart", requester="@dev", platform="payments")
    smart = composed(repo, tmp_path, bundle, identity=smart_id)
    assert "harness/policy-classifier" in smart.grant.models
    pin = "harness/pin/claude-opus-5-5"
    pinned = composed(repo, tmp_path, bundle, model={"alias": "harness/analyst", "pin": pin}, key_minutes=30)
    assert pinned.grant.models == ("harness/bounded", pin) and pinned.grant.minutes == 30
    spent(repo, 85.0)
    economy = composed(repo, tmp_path, bundle, stepping_down())
    assert economy.grant.models == tuple(sorted({ECONOMY, "harness/bounded"}))
    agent = economy.agent(started(economy, tmp_path, {"id": NODE}))
    assert agent.model.get_config()["model_id"].removeprefix("litellm_proxy/") in economy.grant.models


def test_every_grant_compose_makes_is_minted_by_the_broker_over_the_teams_the_render_makes(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The names join (advisor 2027-01-01): the sample platform's squads rendered with the real register and rules,
    that teams.json loaded into the broker, and compose's grant minted through BrokerKeys, for a routed alias, a pin,
    the smart profile and a step-down. The grant's squad is the team's alias, `<platform>/<squad>`."""
    import threading

    from ruamel.yaml import YAML
    from sdlc_worker.broker import make_server
    from sdlc_worker.broker_keys import BrokerKeys
    from sdlc_worker.gateway_config import render
    from sdlc_worker.run import KeyAsk
    from test_broker import CREDENTIAL, Gateway, broker_for

    squads = [
        YAML(typ="safe").load(p.read_text()) for p in sorted((ROOT / "fixtures/sample-platform/squads").iterdir())
    ]
    teams = {"teams": render(REGISTER, RULES, squads=squads).teams}
    server = make_server(broker_for(Gateway(), ceiling=10.0, teams=teams), "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = BrokerKeys(f"http://127.0.0.1:{server.server_address[1]}", CREDENTIAL)
    accounts = Identity(squad="accounts", profile="lite", requester="@dev", platform="payments")
    smart = Identity(squad="accounts", profile="smart", requester="@dev", platform="payments")
    repo = change()
    pin = {"alias": "harness/analyst", "pin": "harness/pin/claude-opus-5-5"}
    grants = [
        composed(repo, tmp_path, bundle, identity=accounts).grant,
        composed(repo, tmp_path, bundle, identity=accounts, model=pin).grant,
        composed(repo, tmp_path, bundle, identity=smart).grant,
    ]
    spent(repo, 85.0)
    grants.append(composed(repo, tmp_path, bundle, stepping_down(), identity=accounts).grant)
    try:
        for grant in grants:
            assert grant.squad == "payments/accounts"
            ask = KeyAsk("run-1", grant.squad, grant.models, grant.mcp, 1.0, 0.0, grant.minutes, {})
            assert client.mint(ask).startswith("sk-"), grant
    finally:
        server.shutdown()
        server.server_close()
    assert composed(repo, tmp_path, bundle).grant.squad == ""  # no platform: no team, so the broker refuses
