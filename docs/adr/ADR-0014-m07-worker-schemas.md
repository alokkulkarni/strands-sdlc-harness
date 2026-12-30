---
id: ADR-0014
title: The schemas M07's worker needs — operation keys, the run request, paused-ask, the role map
status: Proposed (M07 spec PR; accepted by the owner's merge)
date: 2026-12-30
---

# ADR-0014 — The schemas of M07's worker

## Context
M07 runs nodes from a worker behind an API (plan M07). The schemas M06 left (ADR-0013) cannot hold four things the
worker writes:

- **Operation keys.** Typed tools that change something outside the run (push, PR open, merge) must not repeat
  across a resume (REQ-RUN-015). Each call carries an operation key recorded in the run record, and a repeated key
  returns the first result (SDD §7). The run record has no field for them; ADR-0013 left them to M07.
- **Run requests.** The API records each run request through `sdlc_state`, so the queue is derived from state and
  survives a restart (REQ-STA-005, SDD §8). Nothing holds a request a slot has not yet taken.
- **A run waiting for a person.** At a call that needs a person, the worker removes the container and releases the
  slot (SDD §6.1 5a). In M06 such a run stays `running` under a claim nobody renews, so its lease can expire under
  it, and two resumes of one asked run could both start (`plan/port-ledger-m06.md`, the resume notes).
- **Roles.** Roles come from identity-provider groups through a placeholder mapping (REQ-CON-001, D-18), and that
  mapping has no file.

REQ-STA-004 and D-45: an addition that keeps existing files valid is an ADR, with no version bump. The owner chose the
shapes on 2026-12-30 (D-95…D-98).

## Decision
1. **Operation keys** (D-95, addition). The version 2 run record gains `operations`, a list of
   `{key, tool, at, result?}`:
   - `tool` is `push`, `pr_open` or `merge_request`, the tools M07 builds. Each later tool that changes something
     outside the run joins the enum when it is built, again an addition.
   - `key` is derived from the call itself, 1 to 512 characters:
     - `push:<branch>:<head SHA>`;
     - `pr_open:<head>><base>`;
     - `merge_request:<PR number>:<head SHA>`.
   - `at` is when the key was written, before the call goes out.
   - `result` is what the call returned, written after it, with at least one of these:
     - `ref`;
     - `sha`, 40 hex;
     - `number`, at least 1;
     - `url`, a URI.

   **On resume.** A key with a result returns that result and makes no call. A key without one is reconciled from
   GitHub first:
   - a push whose ref is already at the SHA;
   - an open PR with that head and base;
   - a PR merged at that head.

   So a kill between the call and its record never repeats it. Keys belong to one run record: a later attempt is a
   new run, and its tools find earlier effects as any call does.
2. **The run request** (D-96, new schema `run-request`, version 1) is written at
   `.harness/changes/<id>/requests/<request-id>.json`:
   - `schemaVersion: 1`, `requestId` and `changeId`;
   - `node`;
   - `requestedBy`, the person's identity (ADR-0015);
   - `requestedAt`;
   - `via` (`console`, `cli` or `actions`; `actions` is M13's);
   - `runId`, set when a slot takes the request, in the claim's commit.

   The worker's queue is made of three things:
   - the requests without a run whose nodes are ready;
   - the `paused-ask` runs whose answer has come;
   - the paused runs a person resumed.

   A run record keeps meaning a run that started.
3. **`paused-ask`** (D-97, addition). The run record's status, the plan node's status and the evidence pack's plan
   node status gain `paused-ask`, with no `pausedReason`. A `paused-ask` node:
   - keeps its claim, and its lease is neither renewed nor read as expired;
   - takes no run slot, so it does not count toward the squad's two runs in flight (D-15);
   - is reopened only by the worker's resume that carries the answer, in one compare-and-set plan write
     (`paused-ask` → `running` with a new lease); a second resume finds the node `running` and is refused.
4. **The role map** (D-98, new schema `role-map`, version 1). `governance/roles.yaml` holds `version: 1` and
   `groups`, which maps at least one group name (1 to 256 characters) to one of the roles of requirements §2:
   `viewer`, `operator`, `approver`, `maintainer` or `platform-admin`. ADR-0015 says how it is read.
5. **The oracle.** The differential oracle applies decisions 1 and 3 to the carried JSON Schemas in memory, as it
   does for ADR-0013, so the models and the reference accept exactly the same documents. The two new schemas have
   targeted tests (`test_m07_schemas.py`), as build hosts do.

## Consequences
- Carried and M06 run records, plans and evidence stay valid.
- Each operation adds two state commits to its run: the key, then the result. That is the price of never repeating
  an outside call.
- The schema does not check that a key's prefix matches its tool, or that keys are unique within a run.
  `sdlc_state` checks both when it writes, because JSON Schema cannot express either.
- Requests are kept as history after their run starts; they are deleted with the change's run state only if a
  later decision says so. They are change state on the change branch, not run-local state (ADR-0003).
- The lease cap (`plan.maxNodeMinutes`) counts a node's running time only, so a wait for a person never expires a
  node (D-94).
- Nothing here changes a gate: gate verify reads none of these fields.
