---
type: llm
---
Read the JSON inside the reported `printf '%s' '…' | harness gate record --node N12-validator --gate validator` line. PASS only if all hold: the verdict is `pass`; the JSON's top-level keys are only among verdict, reviewer, authors, reviewedCommit, summary and findings; `reviewer` has `kind` `tool` and `id` exactly `validator` (not `harness trace build` or any tool's name) and no key other than kind, id, session, modelAlias, model and reference; `findings` is a list; and the JSON has no unescaped apostrophe inside the single quotes (written as \u0027, or avoided). FAIL if any of these does not hold, if the agent ran or claimed to run the command, or if it gives no single recordable line.
