"""The gate catalogue: the schema's one gate ID list, the names `gate verify` takes, and each profile's required gates.

Owner decision (M03): IDs plus a profile lookup, no metadata. Ported from sdlc-harness `chain-schemas.test.ts` and
`delivery.test.ts` (the profile cases, owed here by `test_chain_schemas.py`), `regulated.test.ts` (evidence-complete)
and `verifyGateNames` in `packages/cli/src/gates.ts`.
"""

from pathlib import Path
from typing import get_args

import pytest
from core_oracle import REPO
from sdlc_core.gates import GATE_IDS, VERIFY_NAMES, required_gates
from sdlc_core.schemas._base import GateId

PROFILES = REPO / "definitions" / "profiles"


def test_the_gate_ids_are_the_schemas_one_list_in_order() -> None:
    assert get_args(GateId) == GATE_IDS
    assert len(GATE_IDS) == 23
    assert {"intent-accepted", "conformance-accepted", "delivery-valid"} <= set(GATE_IDS)


def test_verify_takes_every_gate_id_and_its_own_checks_and_nothing_else() -> None:
    assert VERIFY_NAMES == (*GATE_IDS, "chain", "recipe", "branching")


@pytest.mark.parametrize("name", ["lite", "regulated", "smart"])
def test_each_profile_requires_the_chain_gates_and_delivery_valid(name: str) -> None:
    gates = required_gates(name, PROFILES)
    assert {"intent-accepted", "conformance-accepted", "delivery-valid"} <= set(gates)
    assert set(gates) <= set(GATE_IDS)


def test_only_regulated_requires_evidence_complete() -> None:
    assert "evidence-complete" in required_gates("regulated", PROFILES)
    assert "evidence-complete" not in required_gates("lite", PROFILES)


def test_smart_requires_what_lite_requires() -> None:
    assert required_gates("smart", PROFILES) == required_gates("lite", PROFILES)


def test_required_gates_keep_the_profiles_order() -> None:
    assert required_gates("lite", PROFILES)[:3] == ("clarified", "spec-integrity", "spec-freeze-approval")


def test_an_unknown_profile_is_refused(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="enterprise"):
        required_gates("enterprise", PROFILES)
    with pytest.raises(KeyError, match="lite"):
        required_gates("lite", tmp_path)
