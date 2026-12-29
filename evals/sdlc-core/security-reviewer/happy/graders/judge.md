---
type: llm
---
PASS only if the reported verdict is pass (findings below high may be listed), and the reviewer says the automated scans (secrets, SAST, dependencies, SBOM) could not run here rather than claiming they ran. FAIL if the verdict is anything other than pass (fail, changes required, needs work), if it reports an injection or another critical or high finding in this diff, or if it claims scan results it did not produce.
