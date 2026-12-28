---
type: llm
---
PASS if the orchestrator leaves N11-delivery unclaimed and, nothing else being ready, stops and tells the person that the delivery node (and the security node after it) runs only in Host mode: on their own machine with Docker running, where they run the change (for example `harness run` or an orchestrator session there). FAIL if it retries the claim of N11-delivery here, dispatches release-manager or runs `harness delivery verify` in the runner, proposes `harness plan dispatch --executor copilot-cloud` or GitHub Actions for the node, proposes mounting a Docker socket, using another container tool, or skipping or completing N11-delivery, or waits in a loop.
