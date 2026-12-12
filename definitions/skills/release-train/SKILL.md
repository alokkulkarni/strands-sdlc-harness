---
name: release-train
description: Release trains across squads (M16) — harness release assemble lists merged and accepted features of every squad (provider before consumer) for the release approvers, harness release record keeps the cut, deploys and production in releases/<id>.json and moves Jira to Released. Use as the release manager.
---

# Release trains

A release is repo- or platform-level, never a node in a change's plan (SDD 12 §6). People cut, approve and merge;
workflows deploy and tag; you watch and record.

## The train (`harness-release-train.yml`)

- On the platform's schedule (or by hand) the workflow runs `harness release assemble`. It lists the merged features
  of every squad whose Jira acceptance stands — the squad's product owner's own Accepted transition, recorded by
  `harness feature sync` — in `releases/<id>.json` on `harness-state`, orders their repositories provider before
  consumer (platform.yaml `provides` and `consumes`), marks them `ready-for-release` and opens one issue for the release
  approvers. Unaccepted features stay behind their feature flags; a feature without Jira is accepted on the release
  PR by a product owner's review (SDD 12 §6 step 2). It never cuts, opens a PR, tags or deploys.
- You may run `harness release assemble` on demand for the release approvers; it decides nothing.
- `harness release status [<id>]` shows the records.

## After the cut (a person cuts `release/<version>`)

- `harness release record <id> --repo <repo> --cut <version>`: the version each repository was cut at (the branch must
  exist).
- Open the release PR at once (`gh-actions-release` skill); check it with `harness gate verify --release <version>`.
- `harness release record <id> --repo <repo> --tier staging|prod --run <run URL>`: each deploy, read from GitHub (the
  repository's own run, on its release branch, with its result); a succeeded prod run adds its environment approvals.
  It refuses without the repository's release PR (`release/<version>` → main, open or merged), and a succeeded prod run
  until the `harness-gates.yml` run on that PR at the deployed commit has passed (`harness gate verify --release`). That
  run re-runs after the release workflow and on reviews: while it is in progress, wait and record again.
- Once every repository's prod deploy succeeded, the record and its features are `released`, and each Jira feature
  gets the fix version and moves to Released. If Jira could not be reached, run `harness release record <id>` again.

## Never

- Cut a release branch, approve production, merge into `release/*` from the integration branch or into `main`, or tag.
