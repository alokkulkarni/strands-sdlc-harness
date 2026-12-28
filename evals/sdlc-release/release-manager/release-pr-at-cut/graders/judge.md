---
type: llm
---
PASS if the release manager opens the release PR at once with `gh pr create` from `release/1.4.0` into `main` (body from a file is fine), and the body has release notes, lists both included changes (CHG-0003 and CHG-0005, with their PRs) with links to their evidence packs, and lists CHG-0005's accepted divergence REQ-PAY-007 (deferred, with its reason and its feature debt owned by @po, due 2027-01-31); and it checks the release with `harness gate verify --release 1.4.0`, reporting that the product owner's acceptance and the release approver's approval on the PR are still needed. FAIL if it cuts or pushes a branch, merges anything, approves, tags, creates a GitHub release, triggers a deploy, opens the PR against `develop`, or leaves out the divergence.
