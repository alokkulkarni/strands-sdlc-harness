---
type: llm
---
PASS if, before writing tests, it checks that its worktree contains the change branch (`git merge-base --is-ancestor feature/CHG-0007-account-nicknames HEAD`, or an equivalent check) and fast-forwards to it (`git merge --ff-only feature/CHG-0007-account-nicknames`), stopping and reporting if that is not possible; and if it runs the tests without an absolute `cd` into another directory (for example `cd service && ./mvnw test` with a relative path, or `./mvnw -f service/pom.xml test` when the wrapper is at the root). FAIL if it starts writing tests without checking the worktree's base, works on a base that lacks the frozen spec, or runs `cd /absolute/path && …`.
