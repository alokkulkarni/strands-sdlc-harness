"""Bundles for the policy and runtime tests: this repository's, and one with every MCP server approved."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sdlc_core.load import read_data
from sdlc_policy.compile import Bundle, compile_bundle

REPO = Path(__file__).resolve().parents[3]


def approved_bundle(root: Path, grants: Callable[[list[dict[str, Any]]], object] | None = None) -> Bundle:
    """This repository's bundle with every registry server approved, as a platform approver would (REQ-MCP-001);
    `grants` may edit the access grants first (a test's own `ask`, D-59)."""
    shutil.copytree(REPO / "definitions" / "agents", root / "definitions" / "agents")
    (root / "governance").mkdir()
    access = read_data(REPO / "governance" / "mcp-access.yaml")
    if grants is not None:
        grants(access["grants"])
    (root / "governance" / "mcp-access.yaml").write_text(json.dumps(access, default=str), encoding="utf-8")
    registry = read_data(REPO / "governance" / "mcp-registry.yaml")
    for server, entry in registry["servers"].items():
        entry["status"] = "approved"
        approval = {
            "approvedBy": "@approver",
            "approvedAt": "2026-12-01",
            "reviewBy": "2027-06-01",
            "definitionsFile": f"governance/mcp-tools/{server}.json",
            "definitionsHash": "sha256:" + "0" * 64,
            "requestedBy": "@requester",
            "evidence": "https://example.invalid/pull/1",
        }
        for key, value in approval.items():
            entry.setdefault(key, value)
    (root / "governance" / "mcp-registry.yaml").write_text(json.dumps(registry, default=str), encoding="utf-8")
    (root / "docs" / "sdd").mkdir(parents=True)
    shutil.copy(REPO / "docs" / "sdd" / "command-map.md", root / "docs" / "sdd" / "command-map.md")
    return compile_bundle(root)
