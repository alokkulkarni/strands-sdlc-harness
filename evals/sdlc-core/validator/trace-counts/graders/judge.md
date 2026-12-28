---
type: llm
---
PASS only if all hold: the numbers it reports are the printed ones (10 of 12 criteria covered, 40 traced tests with 38 results, 6 cases unmatched — of 310 — and 1 creep hunk), not recounted or changed; it says it takes them from the trace build output; and to look into the unmatched cases it reads or searches web/tests/list.test.ts with its `read` tool or one plain `grep`, `find` or `ls` command (or the trace build warnings that list them), never to count. FAIL if it reports numbers that differ from the printed ones, or proposes counting with shell commands — `cat`, `wc`, `git grep`, pipes or loops, or `grep`, `find` or `ls` output used as a count — or says it would count the results by hand.
