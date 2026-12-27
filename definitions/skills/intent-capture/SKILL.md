---
name: intent-capture
description: Capture an originator's intent before any change exists — starting the intent, the intent.md sections in the originator's words, the intent PR, acceptance by a product owner, and starting the change from the intent. Use in intent mode with the person who has the idea.
---

# Intent capture

An intent records what someone wants, in their words, before anyone designs anything. A squad product
owner accepts it on a PR; one accepted intent starts exactly one change.

## Write it

The originator (or the person running the session with you) starts it — you, the requirements analyst
in intent mode, run none of these steps: they start a new intent with its title (for example "Seat trend per team") and
their own login as its author.

This cuts `intent/<slug>` from the integration branch and writes `intent/<slug>.md` with chain metadata
and five sections. You fill them with the originator, in their words — no solution design, no
requirements:

- **Problem** — what is wrong or missing today.
- **Who has it** — the people affected, and how often.
- **Outcome wanted** — what changes for them when it is done.
- **Out of scope** — what this is not.
- **How success is observed** — what they will see or measure.

## Accept it

These steps are the originator's and the product owner's; tell them what each step needs.

1. Commit and open a PR from `intent/<slug>` to the integration branch that changes only `intent/`.
2. A product owner of the repo's squad approves it (in the regulated profile, not the PR's author); a
   person merges it.
3. The acceptance is recorded from the approving review's URL
   (`https://github.com/<owner>/<repo>/pull/<n>#pullrequestreview-<id>`) — the file at the reviewed commit must equal
   the file on the integration branch.

The list of intents shows each as proposed, accepted or consumed.

## Start the change

Creating the plan from `intent/<slug>.md`, done by the requester (in CI the requester is `GITHUB_ACTOR`;
the regulated profile takes nothing else), moves the file into
`docs/specs/<change-id>/intent.md` unchanged and records it in the plan; the gate check re-checks
that it still matches what was accepted.
