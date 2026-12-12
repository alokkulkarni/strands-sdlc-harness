---
name: coding-standards
description: Cross-stack coding rules for harness changes — naming, errors, logging, configuration, money and time, dependencies and tests. Use when designing or writing code in any stack, and when reviewing it.
---

# Coding standards

Stack plugins add their own idioms; these hold in every stack.

## Naming and structure

- Use the domain's terms from the requirements; one name per concept across code, API and tests.
- Small modules with one reason to change; no cyclic dependencies between modules.
- Public interfaces follow the contracts in `docs/specs/<change-id>/contracts/` exactly.

## Errors

- Fail at the boundary with a clear message; never swallow an error or log-and-continue silently.
- Map errors to the contract's responses (status codes, problem details); never leak stack traces or
  internal identifiers to callers.
- Retry only idempotent operations, with a bound and backoff.

## Logging and observability

- Structured logs with the change's correlation IDs; no personal data, secrets or tokens in logs.
- Emit the metrics and spans the SDD's observability section names; nothing more.

## Configuration

- Configuration from the environment or config files, with defaults that are safe; no secrets in code,
  tests or fixtures (`.env.example` placeholders only).

## Money, numbers and time

- Money is a decimal type or integer minor units, never a binary float; round once, at the point the
  requirement says, with the stated rounding mode (`numeric-semantics`).
- Times are stored and compared in UTC; convert at the edge with an explicit time zone.

## Dependencies

- No new dependency without an ADR in the change (why, alternatives, licence, maintenance).
- Pin versions as the stack's lockfile does; no copy-pasted vendored code.

## Tests

- Tests first (`tdd-loop`), named with their requirement ID (`REQ-AREA-NNN AC-n …`).
- Deterministic: no real network, clock or randomness without injection.
