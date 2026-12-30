"""The schemas M07 adds, not carried: the run request (D-96) and the role map (D-98), ADR-0014 and ADR-0015.

A run request (`.harness/changes/<id>/requests/<request-id>.json`, REQ-STA-005) is what the worker records when a
person asks the API for a node's run, so the queue survives a restart; it names the run once a slot takes it, or is
closed with a reason. The role map (`governance/roles.yaml`, REQ-CON-001) maps the identity provider's groups to the
roles of requirements §2. The owner chose a run request of its own on 2026-12-30 (D-96); its closing and the role map
are the author's reading (D-96, D-98).
"""

import copy
from typing import Any

import pytest
from core_oracle import DATA
from sdlc_core.load import read_data
from sdlc_core.schemas import model_for, validate_schema

REQUEST = read_data(DATA / "runs" / "request.json")
ROLES = read_data(DATA / "governance" / "roles.yaml")
AT = "2026-12-30T10:01:00.000Z"


def _changed(doc: dict[str, Any], **fields: Any) -> dict[str, Any]:
    result = copy.deepcopy(doc)
    for name, value in fields.items():
        if value is ...:
            del result[name]
        else:
            result[name] = value
    return result


@pytest.mark.parametrize(("schema", "doc"), [("run-request", REQUEST), ("role-map", ROLES)])
def test_example_validates_and_round_trips(schema: str, doc: Any) -> None:
    assert validate_schema(schema, doc).issues == []
    assert model_for(schema).model_validate(doc).model_dump(by_alias=True, exclude_unset=True) == doc


def test_a_request_no_slot_has_taken_names_no_run() -> None:
    assert validate_schema("run-request", _changed(REQUEST, runId=...)).ok


def test_a_requester_may_be_100_characters() -> None:
    assert validate_schema("run-request", _changed(REQUEST, requestedBy="a" * 100)).ok


@pytest.mark.parametrize(
    "closed",
    [
        {"reason": "cancelled", "at": AT, "by": "dev-bob"},
        {"reason": "not-runnable", "at": AT},
    ],
)
def test_a_request_no_slot_took_is_closed_with_a_reason(closed: dict[str, str]) -> None:
    assert validate_schema("run-request", _changed(REQUEST, runId=..., closed=closed)).issues == []


@pytest.mark.parametrize("via", ["console", "cli", "actions"])
def test_a_request_names_its_entry_point(via: str) -> None:
    assert validate_schema("run-request", _changed(REQUEST, via=via)).ok


@pytest.mark.parametrize(
    ("label", "fields"),
    [
        ("version 2", {"schemaVersion": 2}),
        ("version as a boolean", {"schemaVersion": True}),
        ("no request ID", {"requestId": ...}),
        ("a request ID with a slash", {"requestId": "req/1"}),
        ("a malformed change ID", {"changeId": "CHG-1"}),
        ("no node", {"node": ...}),
        ("an empty node", {"node": ""}),
        ("no requester", {"requestedBy": ...}),
        ("an empty requester", {"requestedBy": ""}),
        ("a malformed time", {"requestedAt": "today"}),
        ("an unknown entry point", {"via": "slack"}),
        ("no entry point", {"via": ...}),
        ("a null run", {"runId": None}),
        ("a run ID with a space", {"runId": "run 1"}),
        ("an unknown field", {"priority": 1}),
        ("a requester of 101 characters", {"requestedBy": "a" * 101}),
        ("taken and closed", {"closed": {"reason": "cancelled", "at": AT}}),
        ("an unknown closing reason", {"runId": ..., "closed": {"reason": "lost", "at": AT}}),
        ("a closing with no time", {"runId": ..., "closed": {"reason": "cancelled"}}),
        ("an empty closer", {"runId": ..., "closed": {"reason": "cancelled", "at": AT, "by": ""}}),
        ("a cancelling with no canceller", {"runId": ..., "closed": {"reason": "cancelled", "at": AT}}),
    ],
)
def test_a_run_request_refuses(label: str, fields: dict[str, Any]) -> None:
    assert not validate_schema("run-request", _changed(REQUEST, **fields)).ok, label


def test_a_group_name_may_be_256_characters() -> None:
    assert validate_schema("role-map", {"version": 1, "groups": {"g" * 256: "viewer"}}).ok


@pytest.mark.parametrize("role", ["viewer", "operator", "approver", "maintainer", "platform-admin"])
def test_every_role_of_requirements_section_2_can_be_mapped(role: str) -> None:
    assert validate_schema("role-map", {"version": 1, "groups": {"team": role}}).ok


@pytest.mark.parametrize(
    ("label", "doc"),
    [
        ("version 2", {**ROLES, "version": 2}),
        ("no groups", {"version": 1}),
        ("no group mapped", {"version": 1, "groups": {}}),
        ("an unknown role", {"version": 1, "groups": {"team": "admin"}}),
        ("an empty group name", {"version": 1, "groups": {"": "viewer"}}),
        ("a group name of 257 characters", {"version": 1, "groups": {"g" * 257: "viewer"}}),
        ("a group mapped to two roles", {"version": 1, "groups": {"team": ["viewer", "operator"]}}),
        ("an unknown field", {**ROLES, "people": {"alok": "operator"}}),
    ],
)
def test_a_role_map_refuses(label: str, doc: Any) -> None:
    assert not validate_schema("role-map", doc).ok, label


def test_the_repositorys_role_map_maps_a_placeholder_group_to_every_role() -> None:
    """D-18, D-98: `governance/roles.yaml` holds placeholder groups until an identity provider is chosen."""
    from core_oracle import REPO

    roles = read_data(REPO / "governance" / "roles.yaml")
    assert validate_schema("role-map", roles).issues == []
    every_role = ["viewer", "operator", "approver", "maintainer", "platform-admin"]
    assert sorted(roles["groups"].values()) == sorted(every_role)
