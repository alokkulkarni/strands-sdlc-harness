"""The artifact chain's schema cases (sdlc-harness D-30 and D-44), ported from its `chain-schemas.test.ts`, and
the schema cases of its `delivery.test.ts` (D-57). The phase filter (`plan.ts`) and the finder (`delivery.ts`) are
ported with their modules, in M04 and M10.

The two profile cases ("the lite and regulated profiles require both new gates") read
`definitions/profiles`, which arrives with the M03 content PR, and are ported there.
"""

import copy
import json
import re
from typing import Any, get_args

import pytest
from core_oracle import DATA
from sdlc_core.load import read_data
from sdlc_core.schemas import validate_schema
from sdlc_core.schemas._base import GateId

SHA = "b" * 64


def example(name: str) -> Any:
    return copy.deepcopy(read_data(DATA / "examples" / name))


def ok(schema: str, data: object) -> bool:
    return validate_schema(schema, data).ok


def carried_schema(name: str) -> Any:
    return json.loads((DATA / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))


def test_the_gate_id_list_has_intent_accepted_and_conformance_accepted() -> None:
    assert {"intent-accepted", "conformance-accepted"} <= set(get_args(GateId))


def test_plan_accepts_intent_null_and_an_accepted_intent() -> None:
    assert ok("harness-plan", {**example("plan.json"), "intent": None})
    intent = {
        "path": "docs/specs/CHG-0001/intent.md",
        "sha256": SHA,
        "acceptanceRef": "https://github.com/o/r/pull/41#pullrequestreview-1",
    }
    assert ok("harness-plan", {**example("plan.json"), "intent": intent})


def test_plan_rejects_an_intent_without_a_hash_or_with_extra_fields() -> None:
    assert not ok("harness-plan", {**example("plan.json"), "intent": {"path": "x.md", "acceptanceRef": "u"}})
    extra = {"path": "x.md", "sha256": SHA, "acceptanceRef": "u", "by": "me"}
    assert not ok("harness-plan", {**example("plan.json"), "intent": extra})


def test_a_plan_always_records_intent() -> None:
    plan = example("plan.json")
    del plan["intent"]
    assert not ok("harness-plan", plan)


def test_a_freeze_may_record_provider_inputs_from_other_repos() -> None:
    inputs = [{"changeId": "CHG-0042", "repo": "payments-api", "path": "contracts/a.yaml", "sha256": SHA}]
    assert ok("spec-freeze", {**example("spec-freeze.json"), "inputs": inputs})
    no_hash = [{"changeId": "CHG-0042", "repo": "payments-api", "path": "contracts/a.yaml"}]
    assert not ok("spec-freeze", {**example("spec-freeze.json"), "inputs": no_hash})


@pytest.mark.parametrize("status", ["partial", "diverged", "deferred", "dropped"])
def test_a_conformance_row_that_is_not_met_needs_a_divergence(status: str) -> None:
    register = example("conformance.json")
    register["rows"][1]["status"] = status
    assert ok("conformance-register", register)
    del register["rows"][1]["divergence"]
    assert not ok("conformance-register", register)


@pytest.mark.parametrize(("field", "value"), [("type", "process"), ("due", "next sprint")])
def test_conformance_debt_has_a_closed_type_list_and_an_iso_due_date(field: str, value: str) -> None:
    register = example("conformance.json")
    register["rows"][1]["debt"][field] = value
    assert not ok("conformance-register", register)


def test_an_intent_has_change_id_null_and_no_upstream() -> None:
    frontmatter = {"stage": "intent", "changeId": None, "authors": [{"login": "@a"}], "upstream": []}
    assert ok("artifact-frontmatter", frontmatter)
    assert ok("artifact-frontmatter", {**frontmatter, "squad": "default", "title": "T"})


def test_frontmatter_rejects_an_unknown_stage_and_an_empty_author_list() -> None:
    frontmatter = {"stage": "requirements", "changeId": "CHG-0001", "authors": [{"login": "@a"}], "upstream": []}
    assert ok("artifact-frontmatter", frontmatter)
    assert not ok("artifact-frontmatter", {**frontmatter, "stage": "design"})
    assert not ok("artifact-frontmatter", {**frontmatter, "authors": []})


def test_an_intents_change_id_is_always_null() -> None:
    frontmatter = {"stage": "intent", "changeId": "CHG-0001", "authors": [{"login": "@a"}], "upstream": []}
    assert not ok("artifact-frontmatter", frontmatter)


def test_an_intent_acceptance_record_is_consumed_by_at_most_one_change() -> None:
    assert ok("intent-acceptance", {**example("intent-acceptance.json"), "consumedBy": "CHG-0007"})
    assert not ok("intent-acceptance", {**example("intent-acceptance.json"), "consumedBy": ["CHG-0007"]})


def test_traceability_records_each_tests_result_per_acceptance_criterion() -> None:
    trace = example("traceability.json")
    criterion = trace["requirements"][0]["acceptanceCriteria"][0]
    criterion["results"] = dict.fromkeys(criterion["tests"], "pass")
    assert ok("traceability", trace)
    criterion["results"] = {criterion["tests"][0] if criterion["tests"] else "t": "green"}
    assert not ok("traceability", trace)


def test_the_evidence_pack_has_a_conformance_section_with_accepting_reviews() -> None:
    review = {
        "login": "@po",
        "role": "product-owner",
        "ref": "https://github.com/o/r/pull/9#pullrequestreview-2",
        "commit": "a" * 40,
    }
    conformance = {"registerSha256": SHA, "acceptedBy": [review]}
    assert ok("evidence-pack", {**example("evidence.json"), "conformance": conformance})
    wrong_role = {**conformance, "acceptedBy": [{**review, "role": "owner"}]}
    assert not ok("evidence-pack", {**example("evidence.json"), "conformance": wrong_role})


def test_chain_metadata_takes_the_stage_solution_architecture_with_a_change_id() -> None:
    frontmatter = {
        "stage": "solution-architecture",
        "changeId": "CHG-0003",
        "authors": [{"login": "@a"}],
        "upstream": [{"path": "docs/specs/CHG-0003/requirements.md", "sha256": SHA}],
    }
    assert ok("artifact-frontmatter", frontmatter)
    assert not ok("artifact-frontmatter", {**frontmatter, "changeId": None})


def test_the_solution_architecture_stage_is_described_in_the_schema() -> None:
    schema = carried_schema("artifact-frontmatter")
    assert "solution-architecture" in schema["properties"]["stage"]["description"]
    assert "docs/architecture/solution.md" in schema["description"]


def test_an_evidence_attachment_may_be_of_kind_solution_architecture() -> None:
    path = ".harness/changes/CHG-0001/evidence/solution-architecture/solution-0123456789ab.pdf"
    attachments = [{"kind": "solution-architecture", "path": path}]
    assert ok("evidence-pack", {**example("evidence.json"), "attachments": attachments})
    assert "harness docs render" in carried_schema("evidence-pack")["properties"]["attachments"]["description"]


# ---- delivery.test.ts (D-57) ------------------------------------------------------------------------------------


def test_the_regulated_profile_example_lists_delivery_valid() -> None:
    assert "delivery-valid" in example("profile-regulated.yaml")["requiredGates"]


def test_a_plan_node_may_carry_delivery_valid() -> None:
    plan = example("plan.json")
    plan["nodes"][0]["gates"].append("delivery-valid")
    assert ok("harness-plan", plan)


def test_delivery_report_is_an_attachment_kind_written_only_by_the_cli() -> None:
    path = ".harness/changes/CHG-0001/evidence/delivery-report/N09-delivery.json"
    pack = {**example("evidence.json"), "attachments": [{"kind": "delivery-report", "path": path}]}
    assert validate_schema("evidence-pack", pack).issues == []
    description = carried_schema("evidence-pack")["properties"]["attachments"]["description"]
    assert re.search(r"delivery-report[^.]*written only by harness delivery verify", description)


def test_an_unknown_attachment_kind_is_still_refused() -> None:
    pack = {**example("evidence.json"), "attachments": [{"kind": "delivery-reports", "path": "x"}]}
    assert not ok("evidence-pack", pack)
