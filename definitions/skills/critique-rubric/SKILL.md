---
name: critique-rubric
description: The critic's rubric for any phase's output — eight checks, severity definitions, the finding format, the verdict rule and the review rounds (an exhaustive first review, then delta-only re-reviews). Use as the critic, or to prepare work for its review.
---

# Critique rubric

The critic reviews one node's output against the frozen spec and the change's requirements, in a fresh
context, and records one verdict with `harness gate record --node <id> --gate critic-verdict`.

## The eight checks

The critic's rubric (`critic.md`), applied as fits the phase:

1. **Correct:** matches the frozen spec and the acceptance criteria. Read the code or text; never trust
   names or summaries.
2. **Complete:** every in-scope requirement is addressed; edge and error cases are handled; nothing is
   left as TODO.
3. **No creep:** nothing beyond the spec; every part of the output serves a requirement.
4. **Simple:** no needless complexity; consistent with existing patterns, the SDD and its ADRs (a
   departure is recorded in the node's plan file, `implementation-plan`).
5. **Testable and tested:** a test for each acceptance criterion that would fail if the behaviour broke,
   named with its requirement ID, written first (`tdd-loop`).
6. **Secure and private:** input validation, authorisation, no secrets, no personal data exposed or logged
   (the `security` gate goes deeper).
7. **Operable:** logging, metrics, clear error messages, a way to roll back.
8. **Evidence-based:** what the output claims is shown (tests run, scans, docs built), and reverse-engineered
   claims are cited and supported (`citation-check`).

## Severity

| Severity | Meaning | Effect |
|---|---|---|
| blocker | Wrong behaviour, a missing requirement, a security hole, or a frozen-spec breach | `changes-required` (or `fail`) |
| major | Missing tests or error handling, creep, a spec departure not recorded | `changes-required` |
| minor | Clarity, naming, small gaps that do not change behaviour | listed as a follow-up; never `changes-required` |
| info | A note for later | listed as a follow-up; never `changes-required` |

## Finding format

Each finding is an entry of the verdict's `findings`, with these fields:

```json
{
  "id": "F-1",
  "severity": "major",
  "message": "The 503 path returns HTML; the contract says JSON.",
  "requirement": "REQ-HLT-001",
  "location": "src/routes.ts:L12-L14",
  "suggestion": "Return { status: \"degraded\" } with Content-Type application/json."
}
```

Number them in order; locate each exactly (`path:Lx-Ly`); one problem per finding.

## Verdict

- `pass`: no blocker or major finding. A verdict with only minor and info findings is `pass`, with them listed as
  follow-ups.
- `changes-required`: at least one blocker or major; the author fixes and asks for a re-review.
- `fail`: the output is unusable or off-spec; the node goes back to its author.

Record it as JSON on stdin (schema: gate-verdict), `reviewer.kind: agent`, with `authors` set to the agent
sessions of the run records whose commits you reviewed (leave it out and the CLI takes them from the hooks' records;
any you name must be a run the hooks recorded, never a plan claim's run id). Never review work from your own session.
The verdict goes only through `harness gate record` on stdin: never into a file, and no report files (a read-only
reviewer's shell redirection into a file is denied).

## The verdict's shape

Generated from the gate-verdict schema; `harness gate record` refuses anything else and names every problem at once:

- Top level: only verdict, reviewer, authors, reviewedCommit, summary and findings; the CLI fills the change, node, gate, time and hashes, and `reviewedCommit` with HEAD (leave it out: only a tests-red-first attestation names its red commit, and a person's approval the commit reviewed).
- `verdict`: pass, changes-required or fail.
- `reviewer`: `kind` (agent or tool; a person's approval is recorded with --human) and `id` (your agent id); no other key but session, modelAlias, model and reference.
- `findings`: a list; each has id, severity and message, and may have requirement, location and suggestion; `severity` is blocker, major, minor or info.
- `summary`: at most 1000 characters.

A minimal valid verdict (a review: leave out `authors`, the CLI takes them from the hooks' records, and `reviewedCommit`, HEAD); put your summary and findings in place of these:

<!-- verdict-example -->
```json
{
  "verdict": "changes-required",
  "reviewer": {
    "kind": "agent",
    "id": "critic"
  },
  "summary": "One major finding: REQ-HLT-001 AC-2 has no test.",
  "findings": [
    {
      "id": "F-1",
      "severity": "major",
      "message": "REQ-HLT-001 AC-2 (the degraded state) has no test that would fail if it broke.",
      "requirement": "REQ-HLT-001",
      "location": "src/routes.ts:L12-L14",
      "suggestion": "Add a test named REQ-HLT-001 AC-2 that asserts the degraded response."
    }
  ]
}
```

Record once, the real verdict: never a verdict to test the form (it is a real record on the node); if the line is refused, report the refusal as it is and stop. Pipe it on one line in single quotes: `printf '%s' '<the JSON>' | harness gate record --node <id> --gate critic-verdict`. Write an
apostrophe inside the JSON as `\u0027`, never `'` (a `'` ends the quoted JSON), or leave it out. A writer agent or a
person may give the verdict as a file in the checkout instead, named without "verdict" or "attestation"
(such as `.harness/tmp/<node>-record-input.json`; a file so named is a record's, which agents never write): `harness gate record --node <id> --gate critic-verdict --file <path>`
(a reviewer is read-only and pipes it).

## Rounds

The orchestrator says the round; without a previous verdict it is round 1.

- **Round 1 is exhaustive:** the whole rubric on the whole node, every finding reported at once (minors and infos
  too), because later rounds raise findings below blocker only on lines changed since.
- **Round 2 and later is a delta review.** The orchestrator gives the previous verdict's path and its
  `reviewedCommit`. Check every previous blocker and major by its number and say `fixed` (a change you can point
  to) or `not fixed` (it stays as a finding, same id and severity); review only what changed since that commit
  (`git diff <reviewedCommit> HEAD -- <outputs>`); on unchanged content raise a new finding only if it is a blocker;
  never raise a fixed finding again. Carry the unfixed minors and infos as they are; new findings take the next ids.
  The summary starts `round <n>, delta since <commit>:` and lists the fixed ids (`F-1, F-4 fixed`).
- Given no commit, or one that is not in the repository, review as round 1 and say so.
- The verdict still covers the whole node at HEAD: leave `reviewedCommit` out (the CLI sets it to HEAD and
  records `diffHash`); `authors` as in any review.
