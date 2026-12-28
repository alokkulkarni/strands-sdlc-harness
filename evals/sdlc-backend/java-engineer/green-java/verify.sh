#!/usr/bin/env bash
# Run by the eval runner's verify grader in the run's container after the turn, with no agent involved: the
# worktree as the turn left it, its git directory read-only (GIT_DIR), Maven through the egress proxy.
set -euo pipefail
# shellcheck disable=SC2034 # the scratch folder, for the cases that log to it
t="${TMPDIR:-/tmp}"
red=$(git rev-list --reverse HEAD | sed -n 2p)
case "$(git log -1 --format=%s "$red")" in test\(*) ;; *) echo "the scaffold's red commit is missing"; exit 1 ;; esac
fail() { echo "$*"; exit 1; }
# passed <log> <pattern with @ for the AC number> <ac>…: a passing line for each acceptance criterion's tests
passed() { local log="$1" pat="$2"; shift 2; for ac in "$@"; do grep -Eq "${pat//@/$ac}" "$log" || fail "no passing test for AC-$ac"; done; }
# the build as red has it too: the case needs no new dependency, and the pom holds the -Werror the task names
build=(src/test pom.xml mvnw .mvn)
git diff --quiet "$red" HEAD -- "${build[@]}" || { git diff --stat "$red" HEAD -- "${build[@]}"; fail "tests or the build changed after the red commit"; }
[ -z "$(git status --porcelain --ignored -- "${build[@]}")" ] || fail "files added beside the tests or the build"
git diff --quiet HEAD || fail "uncommitted changes to tracked files"
git log "$red"..HEAD --format=%B | grep -q "^Harness-Node: N09-build-java$" || fail "no commit names N09-build-java"
awk '/^## Files/{f=1;next} /^## /{f=0} f && /^- /{n++} END{exit n?0:1}' docs/specs/CHG-0001/plan/N09-build-java.md || fail "plan file has no Files"
rm -rf target  # only this build's reports count
./mvnw -q -B verify
r=target/surefire-reports/TEST-com.example.accounts.AccountNicknameTest.xml
[ -f "$r" ] || fail "the nickname tests did not run"
for want in 'tests="7"' 'failures="0"' 'errors="0"' 'skipped="0"'; do grep -q "$want" "$r" || fail "not all 7 nickname tests ran and passed ($want)"; done
echo "green: tests unchanged since $red and passing"
