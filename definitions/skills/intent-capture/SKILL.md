---
name: intent-capture
description: Capture an originator's intent before any change exists — harness intent new, the intent.md sections in the originator's words, the intent PR, acceptance by a product owner, and starting the change with plan create --from-intent. Use in intent mode with the person who has the idea.
---

# Intent capture

An intent records what someone wants, in their words, before anyone designs anything. A squad product
owner accepts it on a PR; one accepted intent starts exactly one change.

## Write it

The originator (or the person running the session with you) starts it — you, the requirements analyst
in intent mode, have no shell:

```bash
harness intent new --title "Seat trend per team" --author @originator
```

This cuts `intent/<slug>` from the integration branch and writes `intent/<slug>.md` with chain metadata
and five sections. You fill them with the originator, in their words — no solution design, no
requirements:

- **Problem** — what is wrong or missing today.
- **Who has it** — the people affected, and how often.
- **Outcome wanted** — what changes for them when it is done.
- **Out of scope** — what this is not.
- **How success is observed** — what they will see or measure.

## Accept it

These steps are the originator's and the product owner's; tell them what to run.

1. Commit and open a PR from `intent/<slug>` to the integration branch that changes only `intent/`.
2. A product owner of the repo's squad approves it (in the regulated profile, not the PR's author); a
   person merges it.
3. Record the acceptance — the file at the reviewed commit must equal the file on the integration branch:

   ```bash
   harness intent accept intent/<slug>.md --ref https://github.com/<owner>/<repo>/pull/<n>#pullrequestreview-<id>
   ```

`harness intent list` shows every intent as proposed, accepted or consumed.

## Start the change

`harness plan create --from-intent intent/<slug>.md`, run by the requester (in CI the requester is `GITHUB_ACTOR`;
the regulated profile takes nothing else), moves the file into
`docs/specs/<change-id>/intent.md` unchanged and records it in the plan; `harness gate verify` re-checks
that it still matches what was accepted.
