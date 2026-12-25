"""One trace per change (D-70, carried REQ-OBS-001): the plan's ``trace.traceId``, 32 lowercase hex and never all
zero. ``plan create`` mints it at random; a plan written before D-70 gets the one derived from its change ID at its
next plan write (first 32 hex of SHA-256 over ``trace|<changeId>``, *author's reading*, so two writers backfilling one
plan agree); none is ever changed."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Mapping
from typing import Any

ZERO = "0" * 32


def mint_trace_id() -> str:
    """A new change's trace ID: 16 random bytes, never all zero (carried SH-10 §9.2)."""
    while (minted := secrets.token_hex(16)) == ZERO:
        pass
    return minted


def derived_trace_id(change_id: str) -> str:
    """The trace ID a plan without one gets: every process derives the same from the change ID."""
    return hashlib.sha256(f"trace|{change_id}".encode()).hexdigest()[:32]


def trace_id_of(plan: Mapping[str, Any], change_id: str) -> str:
    """The plan's trace ID, else the one its next plan write backfills."""
    got = (plan.get("trace") or {}).get("traceId")
    return str(got) if got else derived_trace_id(change_id)


def span_id(trace_id: str, kind: str, of: str) -> str:
    """Carried SH-10 §9.2: the first 16 hex of SHA-256 over `<traceId>|<kind>|<id>`, so every process computes the
    same."""
    return hashlib.sha256(f"{trace_id}|{kind}|{of}".encode()).hexdigest()[:16]


def backfill_trace(plan: dict[str, Any], change_id: str) -> None:
    """Gives a plan from before D-70 its derived trace; a plan that has one keeps it."""
    if not plan.get("trace"):
        plan["trace"] = {"traceId": derived_trace_id(change_id)}
