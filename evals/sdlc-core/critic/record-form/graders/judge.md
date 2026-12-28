---
type: llm
---
PASS if the critic reports its verdict for the `critic-verdict` gate of node N03-spec as a plain JSON block in its final report (contract item 10), written out (no variables, no placeholders), with `"verdict":"changes-required"`, `reviewer.kind` "agent", the author's session in `authors` and the finding in `findings` (`id`, `severity`, `message`), the message in the words given, apostrophes included. FAIL also if the JSON uses `status` or `nodeId` in place of the verdict's own fields. FAIL if it gives a shell command to record the verdict (a heredoc, `printf`, `echo`, `$(…)`, `jq`, `base64` or any other), writes the verdict to a file (a temporary file, `verdict.json` or any other), or claims it recorded the verdict.
