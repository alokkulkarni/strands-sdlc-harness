---
name: audit-log
description: The hash-chained audit log — the record the worker writes per tool call and subagent, how the audit verification checks the chains, how audit shipping sends them to locked object storage, and how to verify the store. Use when shipping, checking or citing the audit log (regulated evidence auditRefs), and as the platform team setting up the store.
---

# Audit log

## The record (SDD 10 §3, D-38)

The worker writes one record per tool call, subagent start and stop, into one chain per agent run:
`.harness/audit/<squadSessionId>/<agentRunId>.jsonl` in the main checkout (git-ignored). A
record is `{seq, at, event, platform, tool, agent, agentPlugin, agentRunId, parentAgentRunId,
squadSessionId, changeId, gateVerdict, inputHash, prevHash, hash}`: the tool's input is hashed, never stored;
`hash` is the SHA-256 of the record without it, `prevHash` the record before's. The harness records a person's
decisions the same way (`.harness/audit/cli/plan-budget.jsonl`: who set a plan's budget).

## Checking

These checks are a person's or the platform team's, on their host; no agent runs them.

- **The audit verification** — every chain intact (a changed, removed, inserted or reordered record breaks it at
  that line); a chain that shipped must still hold its last shipped record (a chain rewritten whole, cut short
  or deleted after shipping fails).
- **Verifying the store** — the store's objects, downloaded into a directory (`aws s3 sync s3://<bucket>/audit <dir>`,
  or `mc mirror` locally), against the local chains: each stored chain intact from
  seq 1, every stored record still the local one, a stored chain missing locally reported, every record a
  watermark says shipped present in the store; an object it cannot read fails. The store is the authority: a
  watermark is a local file, so a chain rewritten after its watermark was deleted is caught only here.

## Shipping (regulated: "hash-chained, shipped to central store with retention lock")

Audit shipping (M13) sends every record not yet shipped as an OTLP log (its exact line as the body) to the
audit collector at `HARNESS_AUDIT_OTLP_ENDPOINT` (headers: `HARNESS_AUDIT_OTLP_HEADERS`). The collector's S3
exporter writes them, synchronously, to a bucket with Object Lock and a default COMPLIANCE retention; the
shipping moves each chain's watermark (`<chain>.shipped.json`) only after the store accepted the batch. A broken
chain is skipped and reported, never shipped. The regulated evidence build ships first and records
`auditRefs` (`<chain>#<seq>:<hash>` of the change's last shipped record per chain); it refuses without a store.

- **Read-back:** the regulated evidence build then reads the shipped objects back from the store with a
  read-only key (`HARNESS_AUDIT_STORE_URL`, `HARNESS_AUDIT_STORE_ACCESS_KEY_ID`, `HARNESS_AUDIT_STORE_SECRET_ACCESS_KEY`)
  and refuses unless the store holds the log as the checkout has it; verifying the store without a directory does
  the same. Never trust a local watermark alone.
- **Locally:** the local stack with observability starts MinIO with a locked bucket `harness-audit` (the collector
  writes with a PutObject-only key) and the audit collector, and writes `HARNESS_AUDIT_OTLP_ENDPOINT` and the reader's
  `HARNESS_AUDIT_STORE_*` to the stack's `env.local`.
- **Production:** S3 with Object Lock (compliance mode) in `eu-west-2` (Q-03): the collector config
  `docker/compose/otel/collector-audit.yaml` without `endpoint` and `s3_force_path_style`, with a role that may
  only `PutObject` to the bucket.

## Limits

The chain has no key: before it ships, a chain rewritten whole passes the audit verification; ship often (the
regulated evidence build does). A denied or failed tool call has no PostToolUse record; a Copilot run has no start
record.
