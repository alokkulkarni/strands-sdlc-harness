"""code-intel in a real run (SDD §6.8; owner 2026-12-25): the run image's `extract` builds the graph in the run's
container, the runtime's MCP client starts the server there over `docker exec -i`, the model sees the granted tools
under the names the client registers, and a call to one is decided by the engine under its `mcp:` name, allowed,
recorded on the run's chain and answered from the graph. When the run ends no `docker exec` of it is left."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_core.definitions import load_agent
from sdlc_policy.compile import Bundle, mcp_tools
from sdlc_runtime.build import EXTRACTOR
from sdlc_state.plan_dag import active_plan
from sdlc_worker.compose import Definitions, Gateway, Identity, checkout_readers, compose
from sdlc_worker.container import DockerCli
from sdlc_worker.run import Ports, run_node
from sdlc_worker.workspace import DockerWorkspace, Remote
from test_branches import BRANCH, CATALOGUE, save
from test_container_docker import egress, proxy  # noqa: F401 - the module's egress proxy fixtures
from test_run_local import CONTRACT, REGISTER, ROOT, RULES, SKILLS, Keys, bundle, git, one_branch  # noqa: F401
from test_runner_image_docker import image  # noqa: F401 - the runner image, built once

pytestmark = pytest.mark.docker

SPEC_AUTHOR = load_agent(ROOT / "definitions/agents/sdlc-core/spec-author.md")
NODE = "N13-requirements"
SESSION = "SQS-core-01JZ0000000000000000000000"


def test_a_writable_run_reads_its_graph_through_the_granted_code_intel_tools(
    one_branch: Path,  # noqa: F811 - the fixture imported above
    tmp_path: Path,
    bundle: Bundle,  # noqa: F811
    proxy: str,  # noqa: F811
    image: str,  # noqa: F811
) -> None:
    repo = one_branch
    (repo / "src").mkdir()
    (repo / "src" / "Account.java").write_text("class Account {\n  int balance() { return 1; }\n}\n")
    git(repo, "add", "src/Account.java")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "feat: account")
    p = active_plan(repo, None).plan
    next(n for n in p["nodes"] if n["id"] == NODE)["agent"] = SPEC_AUTHOR.id
    save(repo, p, "chore: the spec author runs the node (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)

    model = ScriptedModel([ToolCall("code-intel_search_symbols", {"query": "Account"})], [Text("Read the graph.")])

    def models(name: str, max_tokens: int) -> Any:
        return ScriptedModel(*[[Text("[]")]] * 20) if name == EXTRACTOR else model

    volume = tmp_path / "volume"
    setup = compose(
        repo,
        NODE,
        definitions=Definitions(SPEC_AUTHOR, SKILLS, commit="a" * 40, contract=CONTRACT),
        gateway=Gateway("http://gateway.test", REGISTER, RULES),
        bundle=bundle,
        identity=Identity(squad="core", profile="lite", requester="@dev"),
        volume=volume,
        memory_root=tmp_path / "memory",
        repository="org/app",
        squad_session_id=SESSION,
        readers=checkout_readers(repo),
        prompt="Read the graph.",
        models=models,
    )
    space = DockerWorkspace(
        DockerCli(), volume=volume, remote=Remote.local(repo.parent / "origin.git"), image=image, proxy=proxy,
        read_only=False,
    )  # fmt: skip
    ran = run_node(repo, NODE, catalogue=CATALOGUE, bundle=bundle, ports=Ports(Keys(), space), setup=setup)

    granted = {t.removeprefix("mcp:code-intel:") for t in mcp_tools(bundle, "sdlc-core/spec-author")}
    offered = {
        name.removeprefix("code-intel_") for name in model.requests[0].tool_names if name.startswith("code-intel_")
    }
    assert offered == granted, ran.problem  # the client registers exactly the granted tools, by these names
    [result] = model.requests[1].tool_results()
    assert result["status"] == "success" and "Account" in json.dumps(result["content"])
    chain = volume / "audit" / SESSION / f"{ran.run_id}.jsonl"
    records = [json.loads(line) for line in chain.read_text().splitlines()]
    decided = [r for r in records if r.get("tool") == "mcp:code-intel:search_symbols"]
    assert [r["decision"] for r in decided] == [
        {"verdict": "allow", "step": "cedar", "rule": "grant/sdlc-core/spec-author/mcp"},  # by the grant, not a default
        {"verdict": "result", "step": "result", "rule": ""},  # its result's hash, never its text
    ]
    left = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, check=True).stdout  # noqa: S607
    assert f"sdlc-run-{ran.run_id} harness-code-intel-mcp" not in left
