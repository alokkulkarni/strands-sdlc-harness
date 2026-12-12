---
name: attestation
description: Named human approvals in the regulated profile — who may approve each human gate, how the approval is read from GitHub and recorded, and why the CLI re-reads it at record, freeze and verify. Use as the orchestrator or release manager when a person's decision is needed (spec freeze, SME, PR approval, parallel run, production release, divergences).
---

# Attestation (regulated profile)

In the regulated profile a person's decision counts only when GitHub shows it: an approving review on the
change's pull request, or an environment approval on an Actions run. The CLI reads the review itself
(`GET /repos/{o}/{r}/pulls/{n}/reviews/{id}`): its author must be the approver you name, its state
`APPROVED`, its commit the commit you record — on the change's own PR in this repository (an approval on another
PR, a fork's, or a run of another branch does not count). `harness gate record --human`,
`harness freeze` and every `harness gate verify` (CI's too) read it again, so a review dismissed later, or a
verdict edited by hand, fails. Nothing you write in a verdict is taken as identity (SDD 10 §5, REQ-GOV-002).

## Who approves what

| Gate | Approver (from the squad's `gateOwners` on the base branch, D-35) | Not |
|------|------------------------------------------------------------------|-----|
| `spec-freeze-approval` | a product owner or tech lead | the requester |
| `pr-approval` | a tech lead (also required by branch protection) | the requester, the last pusher |
| `sme-rule-confirmation`, `sme-plan-approval`, `parallel-run-approval` | an SME | the requester |
| `cross-squad-approval` | the other squad's tech lead | the requester |
| `intent-accepted` | a product owner | the intent PR's author |
| `conformance-accepted` (a row not `met`) | a product owner and a tech lead, two people | the requester |
| `prod-release-approval` | a listed release approver, on the `prod` environment | a requester of an included change |

The requester is the one recorded on the state branch when the change was planned, never `feature.json`.
`harness approvals list` shows the decisions waiting on the person running it.

## Recording an approval

1. Ask the approvers for a review of the exact commit (`git rev-parse HEAD`) on the change's PR, once the
   gate node waits there (it exists and its parents are complete, committed); in a headless run, stop with the
   PR's link. One review counts for one gate node only: a second gate (a later cross-squad approval) needs a new
   review of a head where that gate waits (DEV-099). Never record a reply in the session, a comment, the PR's merge, or
   a review GitHub does not show; agents cannot write reviews (`deny-agent-approval`).
2. Read it: `gh api repos/<owner>/<repo>/pulls/<n>/reviews/<id>` gives `user.login`, `state` and `commit_id`.
3. Hand the recording to the orchestrator in a fresh context (`/attest <review URL>`; `/freeze` for the spec
   freeze): it runs `harness gate record --node <node> --gate <gate> --human --ref <review URL>` with
   `{"verdict":"pass","reviewer":{"id":"@<login>"},"reviewedCommit":"<commit_id>","findings":[]}` on stdin,
   then `harness plan complete <node>`.

A refusal names what GitHub showed instead (`is by @x, not @y`, `is COMMENTED, not an approval`, `covers
<commit>, not the recorded reviewed commit`, `cannot read the review … on GitHub`, `was not yet waiting`, `is
already recorded for <node>`): get a new review, never
edit the verdict. The regulated profile also refuses `github.enforcement: harness-fallback`
(`harness gate verify` fails): branch protection from `.github/harness/branch-protection.json` must hold.

## Evidence

Every human verdict becomes an entry of `approvals[]` in `evidence.json`; `evidence-complete` fails a pack
with no approval, or with one that no recorded human verdict backs.
