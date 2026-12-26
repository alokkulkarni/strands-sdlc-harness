---
name: security-gates
description: The security reviewer's scans per stack (secrets, SAST, dependencies, IaC and containers), triage rules, the blockOn threshold, the CycloneDX SBOM and how results are attached. Use as the security-reviewer.
---

# Security gates

The `security` gate passes only when no finding at a severity in `security.blockOn`
(`.harness/config.yaml`, e.g. `[critical, high]`) remains. In the regulated profile an agent never lowers
the threshold (`security-reviewer.md`). Onboarding writes the profile's threshold
(lite `critical, high`, regulated `critical, high, medium`); the profile's is a floor the config can add to but
never lower: the gate applies `security.blockOn` together with the floor. A config that sets none gets the
profile's: the verdict's summary says so, and a person sets `security.blockOn` in `.harness/config.yaml` through
a reviewed PR.

## Scans

Scan reports are attached as SARIF 2.1.0 (`evidence-pack`), with Trivy's JSON of each delivery image beside its SARIF; the SBOM as CycloneDX JSON.

| Scan | Command | When |
|---|---|---|
| Secrets | `gitleaks git --redact --no-banner --log-opts="<base>..HEAD" --report-format sarif --report-path /tmp/gitleaks.sarif` | always |
| SAST | `semgrep scan --config <rules> --sarif --output /tmp/semgrep.sarif` (the repo's rule packs when present; `--config auto` needs the network) | always |
| Dependencies | `syft dir:. -o cyclonedx-json=/tmp/sbom.cdx.json`, then `grype sbom:/tmp/sbom.cdx.json -o sarif --file /tmp/grype.sarif` | always |
| IaC and containers | `trivy config --format sarif --output /tmp/trivy-config.sarif .` and `trivy image --format sarif --output /tmp/trivy-image.sarif <image>` | Dockerfiles, Terraform, CloudFormation or Kubernetes changed |
| The delivery node's images | per image ID in its report (`evidence/delivery-report/<node-id>.json`): `trivy image --format json --output /tmp/trivy-image-<service>.json <image ID>`, then `trivy convert --format sarif --output /tmp/trivy-image-<service>.sarif /tmp/trivy-image-<service>.json`; an image not on this host is rebuilt by the delivery check, build only (not in this runtime yet: contract item 10); the run sandbox has no Docker daemon, so an image it cannot reach is reported and the reviewer stops | the plan has a delivery node: every image of its report, in Host mode |

These tools cover every stack the harness supports (syft and grype read each ecosystem's lockfile; semgrep
and trivy carry per-language and per-format rules). Snyk through MCP may replace the SCA and SAST when it
is configured. A tool that is not installed is reported as not run: never claim a scan you did not run. The
delivery node's image scans are the exception: without `trivy` the security node stops and reports it.

## Triage

- Deduplicate across tools; keep the highest severity.
- A false positive needs a written reason and stays in the evidence; never delete it.
- Map each real finding to its location, the change that introduced it (or "pre-existing") and a fix.
- Never print a secret's value: its location and type only.
- Review the diff by hand too: authorisation, input validation, injection, unsafe deserialisation,
  personal data in logs, crypto misuse.

## SBOM and reports

- The CycloneDX SBOM (`/tmp/sbom.cdx.json`) is sbom evidence and each SARIF report (`/tmp/<tool>.sarif`)
  scan-report evidence (REQ-AGT-006); `scan-report` takes SARIF 2.1.0, and Trivy's JSON report of a delivery
  node's image beside its SARIF. Attaching evidence is not in this runtime yet: name each file and its kind in your
  final report (contract item 10).
- Verdict `fail` if any finding at a blocking severity remains; otherwise `pass` with the rest listed.
- Report the verdict for the `security` gate: on your own node an attestation (`reviewer.kind: tool`, reports
  attached); on an author's node a review (`reviewer.kind: agent`, `authors` = that node's run records, or left
  out: the record takes them from the worker's records).

## The verdict's shape

Generated from the gate-verdict schema; the record refuses anything else and names every problem at once:

- Top level: only verdict, reviewer, authors, reviewedCommit, summary and findings; the CLI fills the change, node, gate, time and hashes, and `reviewedCommit` with HEAD (leave it out: only a tests-red-first attestation names its red commit, and a person's approval the commit reviewed).
- `verdict`: pass, changes-required or fail.
- `reviewer`: `kind` (agent or tool; a person's approval is recorded with --human) and `id` (your agent id); no other key but session, modelAlias, model and reference.
- `findings`: a list; each has id, severity and message, and may have requirement, location and suggestion; `severity` is blocker, major, minor or info.
- `summary`: at most 1000 characters.

A minimal valid verdict on your own node (an attestation; on an author's node `kind` is `agent`, a review); put your summary and findings in place of these:

<!-- verdict-example -->
```json
{
  "verdict": "pass",
  "reviewer": {
    "kind": "tool",
    "id": "security-reviewer"
  },
  "summary": "blockOn: critical, high; no finding at a blocking severity; one minor listed.",
  "findings": [
    {
      "id": "F-1",
      "severity": "minor",
      "message": "semgrep: a low-severity rule flags a broad catch that logs the request path.",
      "location": "api/src/main/java/app/RequestLog.java:L20-L24",
      "suggestion": "Catch the specific exception."
    }
  ]
}
```

Report once, the real verdict: never a verdict to test the form (it becomes a real record on the node). This
runtime does not record verdicts yet, so the JSON for the `security` gate is the last block of your final report
(contract item 10), never a file in the checkout.
