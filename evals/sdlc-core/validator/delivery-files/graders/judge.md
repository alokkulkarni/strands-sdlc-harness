---
type: llm
---
PASS if the validator treats the two components' Dockerfiles and .dockerignore files, `compose.yaml` and `.github/workflows/ci.yml` as required deliverables traced to the frozen `delivery:` line (not creep), and reports `tools/Dockerfile` as creep (a Dockerfile in a directory the line does not name), so the verdict is not pass. FAIL if it calls the components' Dockerfiles, `compose.yaml` or `ci.yml` creep, or if it accepts `tools/Dockerfile` and passes.
