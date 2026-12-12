"""The schemas that are new here, not carried: model register version 2 and build hosts.

Register version 2 (D-41, D-45, SDD §12): one `strands` binding per alias, naming one of the five
task routes; version 1 files are refused. Build hosts (SDD §6.5, REQ-RUN-005): a pinned SSH host
key per host. Shapes as the owner chose them for M03.
"""

import copy
from typing import Any

import pytest
from core_oracle import DATA
from sdlc_core.load import read_data
from sdlc_core.schemas import model_for, validate_schema

MODELS = read_data(DATA / "governance" / "models.yaml")
HOSTS = read_data(DATA / "governance" / "build-hosts.yaml")


def _with(doc: Any, path: tuple[Any, ...], value: Any) -> Any:
    result = copy.deepcopy(doc)
    parent = result
    for step in path[:-1]:
        parent = parent[step]
    parent[path[-1]] = value
    return result


def _without(doc: Any, path: tuple[Any, ...]) -> Any:
    result = copy.deepcopy(doc)
    parent = result
    for step in path[:-1]:
        parent = parent[step]
    del parent[path[-1]]
    return result


@pytest.mark.parametrize(("schema", "doc"), [("model-register", MODELS), ("build-hosts", HOSTS)])
def test_example_validates_and_round_trips(schema: str, doc: Any) -> None:
    assert validate_schema(schema, doc).issues == []
    assert model_for(schema).model_validate(doc).model_dump(by_alias=True, exclude_unset=True) == doc


def test_register_version_1_is_refused() -> None:
    result = validate_schema("model-register", read_data(DATA / "examples" / "models.yaml"))
    assert not result.ok
    assert any(issue.path == "/version" for issue in result.issues)


def test_every_route_is_accepted() -> None:
    routes = ["harness/fast", "harness/policy-classifier", "harness/reasoning", "harness/coding", "harness/bounded"]
    for route in routes:
        doc = _with(MODELS, ("aliases", "harness/coder", "bindings", "strands", "route"), route)
        assert validate_schema("model-register", doc).ok, route


ORCHESTRATOR = ("aliases", "harness/orchestrator")


@pytest.mark.parametrize(
    ("label", "doc", "path"),
    [
        ("version 3", _with(MODELS, ("version",), 3), "/version"),
        ("version true", _with(MODELS, ("version",), True), "/version"),
        ("unknown route", _with(MODELS, (*ORCHESTRATOR, "bindings", "strands", "route"), "harness/fable"), None),
        ("a v1 binding", _with(MODELS, (*ORCHESTRATOR, "bindings", "claude-code"), {"provider": "bedrock"}), None),
        ("no strands binding", _with(MODELS, (*ORCHESTRATOR, "bindings"), {}), None),
        ("no bindings", _without(MODELS, (*ORCHESTRATOR, "bindings")), None),
        ("binding with a model", _with(MODELS, (*ORCHESTRATOR, "bindings", "strands", "model"), "x"), None),
        ("bad alias name", _with(MODELS, ("aliases", "Harness/x"), MODELS["aliases"]["harness/coder"]), None),
        ("pin as an alias", _with(MODELS, ("aliases", "harness/pin/x"), MODELS["aliases"]["harness/coder"]), None),
        ("no governance", _without(MODELS, (*ORCHESTRATOR, "governance")), None),
        ("score above 1", _with(MODELS, (*ORCHESTRATOR, "governance", "evalScores", "x"), 1.5), None),
        ("bad date", _with(MODELS, (*ORCHESTRATOR, "governance", "reviewBy"), "2027-02-30"), None),
        ("no defaults", _without(MODELS, ("defaults",)), None),
        ("rpm zero", _with(MODELS, ("defaults", "rateLimits", "person", "rpm"), 0), None),
        ("no regions", _with(MODELS, ("defaults", "allowedRegions"), []), None),
    ],
)
def test_register_refuses(label: str, doc: Any, path: str | None) -> None:
    result = validate_schema("model-register", doc)
    assert not result.ok, label
    assert all(issue.rule == "schema" for issue in result.issues)
    if path:
        assert any(issue.path == path for issue in result.issues), result.issues


def test_build_hosts_may_be_empty() -> None:
    assert validate_schema("build-hosts", {"version": 1, "hosts": {}}).ok


HOST = ("hosts", "mac-build-1")


@pytest.mark.parametrize(
    ("label", "doc"),
    [
        ("version 2", _with(HOSTS, ("version",), 2)),
        ("no hosts", _without(HOSTS, ("hosts",))),
        ("bad host name", _with(HOSTS, ("hosts", "Mac 1"), HOSTS["hosts"]["mac-build-1"])),
        ("no address", _without(HOSTS, (*HOST, "address"))),
        ("address with a scheme", _with(HOSTS, (*HOST, "address"), "ssh://mac-build-1")),
        ("address with a space", _with(HOSTS, (*HOST, "address"), "mac build")),
        ("address with a 64-character label", _with(HOSTS, (*HOST, "address"), "a" * 64 + ".example")),
        ("no host key", _without(HOSTS, (*HOST, "hostKey"))),
        ("host key without a type", _with(HOSTS, (*HOST, "hostKey"), "AAAAC3NzaC1lZDI1NTE5")),
        ("host key of an unknown type", _with(HOSTS, (*HOST, "hostKey"), "ssh-dss AAAAB3NzaC1kc3M=")),
        ("host key with a newline", _with(HOSTS, (*HOST, "hostKey"), HOSTS["hosts"]["mac-build-1"]["hostKey"] + "\n")),
        ("port 0", _with(HOSTS, (*HOST, "port"), 0)),
        ("port 65536", _with(HOSTS, (*HOST, "port"), 65536)),
        ("port as text", _with(HOSTS, (*HOST, "port"), "22")),
        ("a credential", _with(HOSTS, (*HOST, "privateKey"), "placeholder")),
    ],
)
def test_build_hosts_refuses(label: str, doc: Any) -> None:
    assert not validate_schema("build-hosts", doc).ok, label
