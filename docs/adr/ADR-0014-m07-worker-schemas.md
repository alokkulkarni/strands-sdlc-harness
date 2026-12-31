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
- **Run requests.** Each person's run request is recorded through `sdlc_state`, so the queue is derived from state
  and survives a restart (REQ-STA-005, SDD §8). Nothing holds a request a slot has not yet taken.
- **A run waiting for a person.** At a call that needs a person, the worker removes the container and releases the
  slot (SDD §6.1 5a). In M06 such a run stays `running` under a claim nobody renews, so its lease can expire under
  it, and two resumes of one asked run could both start (`plan/port-ledger-m06.md`, the resume notes).
- **Roles.** Roles come from identity-provider groups through a placeholder mapping (REQ-CON-001, D-18), and that
  mapping has no file.

REQ-STA-004 and D-45: an addition that keeps existing files valid is an ADR, with no version bump. On 2026-12-30 the
owner chose an operation key written before the call and given its result after, a run request of its own, the
`paused-ask` status, that the worker writes both requests and answers, and that the lease cap counts running time only
(D-94…D-97). The rest is the author's reading, marked *(reading)* below: the per-tool key prefixes and result fields,
the push key before the rebase, the request's closing and one open request per node, the queue's order, `runningMs`
and the role map (D-98).

## Decision
1. **Operation keys** (D-95, addition; amended by D-102 and D-103). The version 2 run record gains `operations`, a list of
   `{key, tool, at, result?}`:
   - `tool` is `push`, `pr_open` or `merge_request`, the tools M07 builds. Each later tool that changes something
     outside the run joins the enum when it is built, again an addition.
   - `key` is derived from the call itself, 1 to 512 characters, and starts with its tool and `:`:
     - `push:<branch>:<local head SHA>`, the run's head before the push's fetch and rebase (the M06 ledger's push
       notes, owner 2026-12-24), so neither the key's own state commit nor a moved base changes it *(reading)*. The
       order is: write the key, fetch and rebase, push, write the result (the pushed head);
     - `pr_open:<head>:<base>`;
     - `merge_request:<PR number>:<head SHA>`, in the record of the run that calls it (D-103: in M10 the
       orchestrator's; a node PR's own run has ended by its merge). It wraps M04's merge record: the merge writes that
       record as before, and the key only stops the merge from being sent twice. A change PR's merge writes no key
       (D-102): the run records are on its head branch, so a key's commit would move the head its approval covers;
       M04's merge record and GitHub's merged state keep a re-run from merging it twice.
   - `at` is when the key was written, before the call goes out.
   - `result` is what the call returned, written after it. It names what its tool returns (`sha` for a push and a
     merge, `number` for a PR) *(reading)*, and may add:
     - `ref`;
     - `sha`, 40 hex;
     - `number`, at least 1;
     - `url`, a URI.

   **On resume.** Before the run's first turn, the worker reconciles every key without a result from GitHub *(reading)*,
   and the effect found becomes its result:
   - a push: the worker fetches and rebases the run's worktree again; when nothing is left to push, the push landed
     and the remote head is its result;
   - a PR open: a PR with that head and base, open or merged, gives its number;
   - a merge: the PR merged at that head gives its merge SHA.

   Nothing found: the key's entry is removed from the run record, in an audited state commit, so the call, if the agent
   makes it again, writes its key afresh (keys stay unique within a run). A key with a result returns that result and
   makes no call. So a kill between the call and its record never repeats it, even when the base moved in between. An
   error while writing a key or reconciling it fails the call closed: nothing is sent (REQ-RUN-015). Keys belong to one
   run record: a later attempt is a new run, and its tools find earlier effects as any call does, through GitHub. In M07
   the worker's tests call `pr_open` and `merge_request` directly as typed tools, against the fake GitHub and the test
   organisation; the orchestrator that calls them comes in M10.
2. **The run request** (D-96, new schema `run-request`, version 1) holds a person's request for a node's run. The
   API checks the person's role, then hands the request to the worker (ADR-0015 decision 8 says how). The worker
   writes it at `.harness/changes/<id>/requests/<request-id>.json` on the change branch, with the squad App's
   installation token. Its fields:
   - `schemaVersion: 1`, `requestId` and `changeId`;
   - `node`;
   - `requestedBy`, the person's identity (ADR-0015), 1 to 100 characters;
   - `requestedAt`;
   - `via` (`console`, `cli` or `actions`; `actions` is M13's) *(reading)*;
   - `runId`, set when a slot takes the request, in the claim's commit;
   - `closed`, `{reason, at, by?}`, set instead of `runId` when no slot will take it *(reading)*: `cancelled` by its
     requester or an operator, or `not-runnable` when its node can no longer run (claimed by another run, merged or
     abandoned).

   A node has at most one open request *(reading)*: a request for a node with an open request, with a run in flight
   (`running` under an unexpired lease) or with a paused run, is refused. The orchestrator's requests (`dispatch_node`)
   are not people's; they join this schema as an addition in M10.

   **Answers and resumes.** A person's answer to a `paused-ask` run, and a person's resume of a `paused-budget` or
   `paused-limit` run, go through the API to the worker too. The worker writes each into the run's session folder
   on the run volume and audits it (D-65). Each names what it answers *(reading)*:
   - an answer names the interrupt's ID and the call's digest, as M05's approvals do;
   - a resume names the pause by the `endedAt` its run record was given when it paused.

   The first one recorded for an interrupt or a pause wins; a later one, or one for an interrupt or pause that is
   not the run's pending one, is refused. An answer or a resume for a run already at the lease cap is refused, since the
   queue never resumes such a run: a person releases the node instead (`plan release`).

   **Who may answer** (REQ-APR-004). In regulated, the run's requester may not answer. The requester is the
   `requestedBy` of the request whose `runId` names the run; a regulated run with no such request refuses every
   answer. The API checks it before handing the answer on and the worker checks it again before recording.
   Identities are compared casefolded, as GitHub compares logins *(reading)*.

   **The queue.** The worker's queue is made of four things:
   - the `running` nodes whose run is the worker's own, below the lease cap (decision 5), with no worker to renew it:
     each resumes under its run ID, its keys reconciled first. A run is the worker's own when its session folder is
     on the worker's run volume; a `strands` claim from local mode has none there and is left to expire. A
     restarted worker resumes its own runs at once, renewing their claims, without waiting for their leases to run
     out *(reading)*;
   - the `paused-ask` runs whose pending interrupt has a recorded answer;
   - the paused runs whose pending pause has a recorded resume;
   - the requests without a run or a closing whose nodes are ready.

   Resumes come before new requests, and each kind is first in, first out *(reading)*. Slots are at most two per squad,
   fewer if `budgets.concurrency` says so (D-15, D-90). Slots count the runs the worker is executing, a capped run among
   them until it ends; a new attempt on a capped run's node waits for a free slot like any request. A run record keeps
   meaning a run that started.
3. **`paused-ask`** (D-97, addition). The run record's status, the plan node's status and the evidence pack's plan
   node status gain `paused-ask`, with no `pausedReason`. A `paused-ask` node:
   - keeps its claim, and its lease is neither renewed nor read as expired;
   - takes no run slot, so it does not count toward the squad's two runs in flight (D-15);
   - is reopened only by the worker's resume that carries the answer, in one compare-and-set plan write
     (`paused-ask` → `running` with a new lease); a second resume finds the node `running` and is refused. A worker
     that dies right after that write leaves a `running` node whose lease expires: the queue's first kind resumes
     it;
   - keeps its last `leaseUntil`, which nothing reads while it waits;
   - ends, like any run, at a release, stop or abandon: the run record is written `released` or `aborted` and the
     answer, if one comes, is refused *(reading)*.
4. **The role map** (D-98, new schema `role-map`, version 1). `governance/roles.yaml` holds `version: 1` and
   `groups`, which maps at least one group name (1 to 256 characters) to one of the roles of requirements §2:
   `viewer`, `operator`, `approver`, `maintainer` or `platform-admin`. CODEOWNERS gives the file to platform
   admins. ADR-0015 says how it is read.
5. **Running time** (D-94, addition; the field is the author's reading). The run record gains `runningMs`, the sum
   of its run's segments in milliseconds. The worker writes it at each lease renewal, in the renewal's state commit,
   and at each segment's end (a pause, a finish, a failure), so a worker that dies loses at most one renewal
   interval of it. The lease cap reads it per run. Once a run's running time reaches `plan.maxNodeMinutes`, the
   worker stops renewing its node's lease and says so, as upstream does (`run.test.ts` :658, :708). The run goes
   on; when its lease runs out, the node can be claimed by a new attempt, as any expired claim can, and the run's
   later state writes find its claim lost (M06's lost-claim path). A capped run is never resumed by the queue.
   Upstream measures from `claim.claimedAt`; counting running time only is the owner's deliberate departure, so a
   wait for a person never counts.
6. **The oracle.** The differential oracle applies decisions 1, 3 and 5 to the carried JSON Schemas in memory, as it
   does for ADR-0013, so the models and the reference accept exactly the same documents. The two new schemas have
   targeted tests (`test_m07_schemas.py`), as build hosts do.

## Consequences
- Carried and M06 run records, plans and evidence stay valid.
- Each operation adds two state commits to its run: the key, then the result. That is the price of never repeating
  an outside call. In a one-branch plan (D-82) the key's commit lands on the branch the push sends, which is why the
  push key names the head before the rebase.
- The schema checks that a key's prefix matches its tool and that a result names what its tool returns. It does not
  check that keys are unique within a run: JSON Schema cannot express that, so `sdlc_state` checks it when it writes.
- Requests are kept as history after their run starts; they are deleted with the change's run state only if a
  later decision says so. They are change state on the change branch, not run-local state (ADR-0003).
- The lease cap (`plan.maxNodeMinutes`) counts a run's running time only, so a wait for a person never expires a
  node (D-94).
- The squad App key stays with the worker, and the API writes no change state. The API still writes to GitHub as
  itself elsewhere: configuration PRs with the config App (SDD §11.3), and a person's own actions with their token
  (ADR-0015).
- Nothing here changes a gate: gate verify reads none of these fields.
