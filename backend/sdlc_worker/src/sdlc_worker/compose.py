"""One composer for a node's run (SDD §6.1 steps 2-4, §6.2, §6.7, §12): everything `run_node` and `resume_node` are
given, from the plan, the node's agent definition, the model register and the router's rules.

The run's model choice is made once: `route_for` for a new run (the economy step-down at 80% of the plan's budget,
D-55), the record's `model` for a resume (a running node keeps its model). That one choice gives the record's `model`,
the gateway model and its max_tokens, the tally's chain, and the route the run's spend is tallied under, so they never
drift apart; only the record's alias differs from the route after a step-down. The start record's other fields are
the definitions commit, the Strands version and the policy bundle's hash (REQ-RUN-002). The agent's instructions,
skills, read-only and limits come from its definition (§6.2), the limits a person raised on the node each overriding
its agent's (REQ-RUN-017). The memory extractor runs on `harness/bounded` (owner 2026-12-23) at its own max_tokens.
A pinned run runs on its pin's model at its alias's own route's max_tokens, and a run's budget is its node's
`budgetUsd`, else `.harness/config.yaml` `budgets.perRunUsd` (owner 2026-12-24).

Typed tools (§7): `plan_status` for every agent, `commit` and `push` for a writer node (carried D-48), through the
worker's git, whose commit runs the engine's decision on the same call again while the sandbox is frozen (`Decided`,
§6.6); a writer without the worker's git gets neither. `web_fetch` goes to an agent whose definition lists `WebFetch`
when the worker holds the egress proxy's web route (§9.6, S-16), its summarizer on `harness/bounded`, tallied.

The instructions are the shared contract, then the agent's prompt (D-73); code-intel is the one per-run MCP server
(§6.8, D-74). Not yet: the node's inputs in the instructions (REQ-RUN-014)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.definitions import LoadedAgent, LoadedSkill
from sdlc_core.plan import is_writer_node
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle, mcp_tools
from sdlc_policy.engine import Allow, Call, PolicyEngine, Run
from sdlc_runtime.build import EXTRACTOR, STRANDS_VERSION, NodeAgent, skill_of
from sdlc_runtime.gateway import GatewayModel
from sdlc_runtime.plugin import Limits
from sdlc_runtime.routes import Routed, choice_of, max_tokens_for, prices, route_for, routed
from sdlc_runtime.tally import Tallied, Tally
from sdlc_runtime.typed import as_strands_tool
from sdlc_runtime.web import WebProxy, make_web_fetch
from sdlc_runtime.wiring import Readers
from sdlc_state.change_trace import trace_id_of
from sdlc_state.errors import RefusedError
from sdlc_state.hook_records import HookRecords
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from sdlc_tools import Context, ToolError, typed_tools_for

from sdlc_worker.container import Limits as ContainerLimits
from sdlc_worker.operations import Keyed, pushed
from sdlc_worker.run import CheckedGit, Grant, Setup, Started

SUMMARIZER = "harness/bounded"  # the web_fetch summarizer's alias (owner 2026-12-24)
CLASSIFIER = "harness/policy-classifier"  # the smart profile's policy classifier (SDD §12; M12 builds it)
KEY_MINUTES = ContainerLimits().wall_seconds // 60  # a run key lives the container's wall time (ADR-0015 decision 7)
CODE_INTEL = "code-intel"  # the per-run MCP server (SDD §6.8), by its registry key: its tools' prefix


@dataclass(frozen=True)
class Definitions:
    """The node's agent definition, every skill (the agent's are taken by name), the commit they were read at, and the
    shared contract prepended to the agent's prompt (D-73)."""

    agent: LoadedAgent
    skills: Sequence[LoadedSkill]
    commit: str
    contract: str


@dataclass(frozen=True)
class Gateway:
    """The model gateway: its address, the model register and the router's rules (`governance/`)."""

    base_url: str
    register: Model
    rules: Mapping[str, Any]


@dataclass(frozen=True)
class Identity:
    """Who the run is for (M07 makes the identity real)."""

    squad: str
    profile: str
    requester: str
    platform: str = ""  # the squad file's platform: the run key's team is `<platform>/<squad>` (ADR-0015 decision 7)


class Decided:
    """The typed tools' git: the worker's, whose commit is checked under the freeze by the engine's decision on the
    same call for this run; anything but Allow refuses (security review of 8f10dc8). Each push's move goes in the
    run's hook records (owner decision 115); a record that cannot be written fails the call (owner 2026-12-24). Each
    push goes out under its operation key (REQ-RUN-015, ADR-0014 decision 1): the git's, from the run's head before
    the fetch and rebase; its result the commit pushed; its reconcile the git's landed check."""

    def __init__(self, git: CheckedGit, engine: PolicyEngine, run: Run, hooks: HookRecords, operations: Keyed) -> None:
        self.git, self.engine, self.run, self.hooks, self.operations = git, engine, run, hooks, operations

    def commit(self, paths: Sequence[str], message: str) -> str:
        def check() -> None:
            decision = self.engine.decide(Call("commit", {"paths": list(paths), "message": message}), self.run)
            if not isinstance(decision, Allow):
                raise ValueError(getattr(decision, "reason", "not allowed"))

        return self.git.commit(paths, message, check=check)

    def push(self) -> str:
        key = self.git.push_key()
        branch = key.split(":", 2)[1]  # a ref name holds no ':' (git check-ref-format)

        def send() -> Mapping[str, Any]:
            done = self.git.push(self._record)
            return pushed(done.branch, done.to)

        def reconcile() -> Mapping[str, Any] | None:
            sha = self.git.landed()
            return None if sha is None else pushed(branch, sha)

        result = self.operations.call("push", key, send, reconcile)
        return str(result["ref"]).removeprefix("refs/heads/")

    def _record(self, start: str, to: str) -> None:
        """Written before the push sends anything: a push that had landed would leave its retry nothing to move."""
        if start == to:  # a push that sends nothing moves nothing
            return
        try:
            self.hooks.moved(start, to)
        except (OSError, ValueError) as error:
            raise ToolError(f"did not push: its commit record could not be written: {error}") from None


class _NoGit:
    """A reader's context: it is granted no git tool."""

    def commit(self, paths: Sequence[str], message: str) -> str:
        raise ToolError("this run commits nothing")

    def push(self) -> str:
        raise ToolError("this run pushes nothing")


def compose(
    root: Path | str,
    node_id: str,
    *,
    definitions: Definitions,
    gateway: Gateway,
    bundle: Bundle,
    identity: Identity,
    volume: Path,
    memory_root: Path,
    repository: str,
    squad_session_id: str,
    readers: Readers,
    prompt: str,
    change: str | None = None,
    model: Mapping[str, Any] | None = None,
    web: WebProxy | None = None,
    models: Callable[[str, int], Any] | None = None,
    key_minutes: int = KEY_MINUTES,
) -> Setup:
    """The setup of `node_id`'s run; `model` is the record's on a resume, `web` the egress proxy's web route. `models`
    gives the model for a gateway alias and its max_tokens in place of the gateway's (a test's scripted model).
    `key_minutes`: the run key's life, the run container's wall time."""
    a = active_plan(root, change)
    node = by_id(a.plan, node_id)
    agent = definitions.agent
    if node.get("agent") != agent.id:
        raise RefusedError(f"{node_id} runs {node.get('agent')}, not {agent.id}")
    choice = (
        choice_of(model)
        if model is not None
        else route_for(
            agent.definition["model"],
            gateway.register,
            spent=float(a.plan.get("spentUsd", 0.0)),
            budget=a.plan.get("budgetUsd"),
        )
    )
    route = routed(choice, gateway.rules, gateway.register)
    agent_id = f"{agent.plugin}/{agent.id}"
    defined = agent.definition["limits"]

    trace = trace_id_of(a.plan, a.change_id)  # D-70: the plan's, else the one the claim's write backfills
    graph_tools = [
        t.removeprefix(f"mcp:{CODE_INTEL}:") for t in mcp_tools(bundle, agent_id) if t.startswith(f"mcp:{CODE_INTEL}:")
    ]
    read_only = bool(agent.definition.get("readOnly"))

    def per_run_servers(started: Started) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """SDD §6.8: code-intel for a writable run granted its tools (owner 2026-12-25: none for read-only runs in
        M06). The model sees only the granted tools, each named as the engine's (mapped forward: a tool's name may
        hold `_`); a server that does not start raises at load, never Strands' skip (owner: it fails the run)."""
        start = started.prepared.code_intel
        if not graph_tools or start is None or read_only:
            return None, {}
        allowed = [f"^{re.escape(t)}$" for t in graph_tools]
        server = {**start(), "continue_on_error": False, "tool_filters": {"allowed": allowed}}
        return {CODE_INTEL: server}, {f"{CODE_INTEL}_{t}": f"mcp:{CODE_INTEL}:{t}" for t in graph_tools}

    def run(run_id: str, branch: str) -> Run:
        return Run(
            run_id,
            agent_id,
            identity.squad,
            identity.profile,
            branch,
            trace_id=trace,
            change_id=a.change_id,
            node_id=node_id,
            requester=identity.requester,
        )

    def built(started: Started) -> NodeAgent:
        raised = started.node.get("limits") or {}
        servers, tool_names = per_run_servers(started)
        return node_agent(
            definitions,
            gateway,
            route,
            run=started.run,
            engine=started.engine,
            sandbox=started.prepared.sandbox,
            key=started.key,
            volume=volume,
            memory_root=memory_root,
            repository=repository,
            limits=Limits(
                raised.get("maxTurns", defined["maxTurns"]), raised.get("maxToolCalls", defined["maxToolCalls"])
            ),
            tally=started.tally,
            tools=lambda on_gateway: tools(started, on_gateway),
            models=models,
            mcp_servers=servers,
            tool_names=tool_names,
        )

    writer = is_writer_node(a.plan, node)

    def tools(started: Started, on_gateway: Callable[[str, int], Any]) -> list[Any]:
        git = started.prepared.git
        granted = ["plan_status", *(["commit", "push"] if writer and git is not None else [])]
        context = Context(
            Path(root),
            a.change_id,
            Decided(git, started.engine, started.run, started.hooks, started.operations) if git else _NoGit(),
        )
        given = [as_strands_tool(typed, context) for typed in typed_tools_for(granted)]
        if web is not None and "WebFetch" in (agent.definition.get("tools") or []):
            summarizer = on_gateway(SUMMARIZER, max_tokens_for(SUMMARIZER, gateway.rules))
            tallied = Tallied(summarizer, started.tally, started.run, SUMMARIZER)
            given.append(make_web_fetch(proxy=web, summarizer=tallied, engine=started.engine, run=started.run))
        return given

    return Setup(
        run=run,
        fields={
            "model": route.model,
            "definitionsCommit": definitions.commit,
            "strandsVersion": STRANDS_VERSION,
            "policyBundle": bundle.hash,
            "traceId": trace,  # the record's spanId is derived from it with the run ID (run_records)
        },
        chain=route.chain,
        run_budget=_run_budget(Path(root), node),
        volume=volume,
        squad_session_id=squad_session_id,
        readers=readers,
        agent=built,
        prompt=prompt,
        prices=prices(gateway.rules),
        grant=Grant(
            squad=f"{identity.platform}/{identity.squad}" if identity.platform else "",  # none: the broker refuses
            models=tuple(
                sorted({route.name, EXTRACTOR, SUMMARIZER, *([CLASSIFIER] if identity.profile == "smart" else [])})
            ),
            minutes=key_minutes,
        ),
    )


def checkout_readers(root: Path | str, change: str | None = None) -> Readers:
    """What the policy reads from the person's checkout (SDD §9.3): the change's plan, read again at every decision
    (deny-default-branch reads the node's lease, which the heartbeat renews, against now), and its change records,
    never the worktree's. A plan that cannot be read is None: what needs it denies. The squad file, platform and
    verdicts come with MCP and the reviewers' runs; until then what needs them denies."""

    def plan() -> Mapping[str, Any] | None:
        try:
            return active_plan(root, change).plan
        except Exception:  # fail closed (rule 21): the rules that need the plan deny
            return None

    return Readers(plan=plan, changes=lambda: Path(root) / ".harness" / "changes")


def _run_budget(root: Path, node: Mapping[str, Any]) -> float | None:
    if node.get("budgetUsd") is not None:
        return float(node["budgetUsd"])
    per_run = (load_config(root).get("budgets") or {}).get("perRunUsd")
    return None if per_run is None else float(per_run)


def node_agent(
    definitions: Definitions,
    gateway: Gateway,
    route: Routed,
    *,
    run: Run,
    engine: PolicyEngine,
    sandbox: Any,
    key: str,
    volume: Path,
    memory_root: Path,
    repository: str,
    limits: Limits,
    tally: Tally | None,
    tools: Callable[[Callable[[str, int], Any]], list[Any]] = lambda _: [],
    models: Callable[[str, int], Any] | None = None,
    mcp_servers: Mapping[str, Any] | None = None,
    tool_names: Mapping[str, str] | None = None,
    delegates: Mapping[str, Callable[[], NodeAgent]] | None = None,
    session_id: str | None = None,
    extractor: str = EXTRACTOR,
    bind: Callable[[Any], None] | None = None,
) -> NodeAgent:
    """`definitions.agent` as one run's agent on `route`, from no plan: a node's (`compose`) or an eval's. `tools`
    makes its typed tools from the gateway's models; `extractor` is the gateway name the memory extractor is asked
    for (a pin's, in an eval), at `harness/bounded`'s max_tokens. The session is the run's unless `session_id`."""
    agent = definitions.agent
    agent_id = f"{agent.plugin}/{agent.id}"
    by_name = {skill.name: skill for skill in definitions.skills}

    def on_gateway(name: str, max_tokens: int) -> Any:
        if models is not None:
            return models(name, max_tokens)
        return GatewayModel(
            name,
            base_url=gateway.base_url,
            key=key,
            run_id=run.run_id,
            agent_id=agent_id,
            max_tokens=max_tokens,
            change_id=run.change_id,
            node_id=run.node_id,
            squad=run.squad,
        )

    return NodeAgent(
        model=on_gateway(route.name, route.max_tokens),
        instructions=f"{definitions.contract}\n\n{agent.prompt.strip()}",
        engine=engine,
        run=run,
        alias=route.name,
        sandbox=sandbox,
        session_id=session_id or run.run_id,
        session_dir=volume / "sessions",
        memory_root=memory_root,
        repository=repository,
        extractor=on_gateway(extractor, max_tokens_for(EXTRACTOR, gateway.rules)),
        limits=limits,
        read_only=bool(agent.definition.get("readOnly")),
        mcp_servers=mcp_servers,
        tool_names=dict(tool_names or {}),
        skills=[skill_of(by_name[name]) for name in agent.definition.get("skills") or []],
        tally=tally,
        tools=tools(on_gateway),
        delegates=delegates,
        bind=bind,
    )
