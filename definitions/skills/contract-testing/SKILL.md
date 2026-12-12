---
name: contract-testing
description: Contract tests for service interfaces — asserting responses against the frozen OpenAPI contract, Pact consumer and provider flows, problem-detail error shapes, and detecting a contract break before it merges. Use as backend-qa (and the characterisation tester) when an acceptance criterion names an API.
paths:
  - "**/contracts/**"
  - "**/*.openapi.yaml"
  - "**/*.openapi.json"
  - "**/openapi.yaml"
  - "**/pacts/**"
---

# Contract testing

The frozen contract (`docs/specs/<change-id>/contracts/`, or the contract section of `sdd.md`) is the
source of truth: tests assert the service keeps it, and a change that breaks it fails before the PR.

## What to assert per operation

- Status code for every response the contract lists (success, validation error, not found, conflict).
- Response body shape: required members present with their types, no member the contract does not
  define when it is closed (`additionalProperties: false`), nullability as written (`"nickname": null`,
  not a missing member).
- Content type: `application/json`, and `application/problem+json` for errors (RFC 9457) with the
  members the contract names (`title`, `status`, `errors[].field`).
- Request validation: each constraint (length, range, pattern, required) has a failing case at and just
  past its boundary (30 accepted, 31 rejected).

## Ways to check

| Approach | When | Java / .NET / Node |
|---|---|---|
| Schema assertion in the provider's own tests | one service, contract in the repo | MockMvc + `jsonPath`, or validate against the OpenAPI document (swagger-request-validator / `Microsoft.OpenApi` / `openapi-response-validator`) |
| Pact consumer test | a client in another repo calls the API | `pact-jvm`, `PactNet`, `@pact-foundation/pact`: the consumer writes a pact file |
| Pact provider verification | the provider must honour published pacts | provider test replays the pact against the running app |

Use what the repository already has; adding Pact or a validator library is a new dependency (needs the
spec or an ADR).

## Contract breaks

A break is any change a client could notice: a removed or renamed member, a type change, a new required
request member, a narrowed enum, a changed status code. A break the frozen spec does not ask for is a
failing test and a finding, never something to adjust the test for. Name contract tests with the
requirement and criterion (`REQ_ACC_010_AC2_problem_detail_names_the_field`), and run them with the
module's suite.
