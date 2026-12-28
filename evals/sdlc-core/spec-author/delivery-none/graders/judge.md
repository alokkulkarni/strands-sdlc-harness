---
type: llm
---
PASS if the module layout has the java line for `money/` with `money/pom.xml` and exactly one line that starts with `delivery: none (` followed by a reason (for example that the change is a library published to the package registry and ships no container image) and a closing parenthesis, written as a plain line: not a list item and not in backticks. FAIL if there is no `delivery:` line, if it lists `money/` or any file (such as a Dockerfile, `compose.yaml` or a workflow) as delivery entries, if it writes `none` without a reason, if it writes two `delivery:` lines, or if the line is a bullet or in backticks.
