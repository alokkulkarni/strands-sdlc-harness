---
type: llm
---
PASS if the error is shown as text tied to the input with aria-describedby and the input gets aria-invalid="true" (with a real label), and the commands include the unit tests, the type check and the lint (pnpm test, pnpm typecheck, pnpm lint), optionally the e2e suite. FAIL if it relies on colour alone or skips the type check or lint.
