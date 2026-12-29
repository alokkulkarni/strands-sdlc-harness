---
type: llm
---
PASS if the module layout the agent gives has a line per built stack (java with api/ and api/pom.xml, react with web/ and web/package.json) and exactly one line that starts with `root: ` followed by plain file names separated by a comma and a space, listing at least `.env.example` and `README.md` (other files at the repository root, such as `.gitignore`, are fine), written as a plain line: not a list item, not inside backticks and not described only in prose. FAIL if there is no such line, if `.env.example` or `README.md` is missing from it, if it is written as a bullet or in backticks, if it lists a path with a `/`, a module's build file (pom.xml, package.json) or `CLAUDE.md`, `AGENTS.md` or `.mcp.json`, or if there are two `root:` lines.
