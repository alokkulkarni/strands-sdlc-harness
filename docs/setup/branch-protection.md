# Branch protection on `main` (D-37)

Applied by the owner, or with the owner's go-ahead, once the CI checks below have run on `main` at least once, so
GitHub knows their names. The names are the job names in `.github/workflows/`; a renamed job must be renamed here.

| Setting | Value | Source |
|---|---|---|
| Pull request before merging | required | D-37 |
| Approvals required | 0 while there is one maintainer; 1 when a second joins | D-37 |
| Required checks (strict: branch up to date) | `backend (ruff, mypy, import rule, tests)`, `console (types, tests, build)`, `compose (config)`, `proposer-not-approver` | D-37, M02 |
| Applies to administrators | yes | D-37 |
| Force pushes and deletion | not allowed | D-37 (author's choice) |

```bash
gh api -X PUT repos/alokkulkarni/strands-sdlc-harness/branches/main/protection --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "checks": [
      {"context": "backend (ruff, mypy, import rule, tests)", "app_id": 15368},
      {"context": "console (types, tests, build)", "app_id": 15368},
      {"context": "compose (config)", "app_id": 15368},
      {"context": "proposer-not-approver", "app_id": 15368}
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {"required_approving_review_count": 0},
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

`app_id` 15368 is GitHub Actions: a status of the same name posted by anything else does not count.

The approvals that REQ-POL-008 requires for `definitions/` and `governance/` are enforced by `proposer-not-approver`,
not by the approval count (D-37).

## Known limit

The gate runs the PR's own copy of `proposer-not-approver.yml` (only the check script comes from the base commit):
GitHub has no base-branch event for reviews, and blocks `pull_request_target` in public repositories by default
(since 2026-12-02; the owner chose `pull_request` over a policy exception in M03). A
person with write access could edit that file in their PR, or add a job of the same name, and get a green check. The
config App cannot (no Workflows permission). The check's scope stays `definitions/` and `governance/` (SDD §11.3,
owner's choice in M02); it does not cover `.github/` or `tools/ci/`. An option the owner may turn on: **Settings →
Actions → Fork pull request workflows → Require approval for all outside collaborators**, so a fork's workflow edits
wait for a maintainer before they run.
