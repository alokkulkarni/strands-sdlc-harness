---
name: mcp-registry-entry
description: Draft an MCP registry entry and access-policy grants for a new or changed server — server.json identity, hosting, pin, tools with risk classes, snapshot and hash, identity modes, scope dimensions, status proposed — and the checks the registry validation runs. Use as mcp-engineer when registering a server.
---

# Registry entries and grants (SDD 13 §2–3, §8; REQ-MCP-001, 002, 006)

The registry (`governance/mcp-registry.yaml`) and the access policy (`governance/mcp-access.yaml`) belong to the
platform team. You propose; a platform approver who is not the requester approves. Never set `status: approved`,
`approvedBy` or `approvedAt` yourself.

## The entry

```yaml
  feature-flags:                       # registry ID: lower case, digits, hyphens
    description: Internal feature-flag service — read flags, propose changes
    serverJson: { name: <org>/mcp-feature-flags, version: 0.1.0,
                  packages: [{ registryType: oci, identifier: <registry>/mcp-feature-flags, version: 0.1.0,
                               transport: { type: streamable-http } }] }
    source: internal                   # published | internal | harness
    hosting: gateway-hosted            # gateway-hosted | remote-via-gateway | local-stdio
    pin: sha256:<image-digest>         # exact version or image digest; the release step fills the digest
    tools:                             # every tool, each with a risk class
      - { name: get_flag, risk: read }
      - { name: propose_flag_change, risk: write }
    definitionsFile: governance/mcp-tools/feature-flags.json   # the snapshot (npm run snapshot)
    definitionsHash: sha256:<sha256 of that file>
    identity: { interactive: person-oauth, headless: squad-service-account }
    scopeDimensions: []                # what squads may narrow: projects, confluenceSpaces, repos, accounts, subscriptions
    dataClassifications: [internal]
    environments: [dev, test]          # never prod
    owner: "@<owning team or person>"
    requestedBy: "@<who asked for the server>"
    evidence: governance/mcp-evidence/feature-flags/evidence.json   # the evidence pack, committed for review
    status: proposed
```

Write the snapshot with `npm run snapshot --prefix <server> > <server>/tools.snapshot.json` from the worktree root, copy it to
`governance/mcp-tools/<id>.json` in the registry's checkout with `read` and `write`, and hash that file with `node`
(`node -e "…createHash('sha256')…"`).

Rules the registry validation checks: exact pins (no `latest` or ranges); every tool has a risk class; the snapshot
lists exactly the entry's tools and passes the description lint; a local server with credentials (`env`) states a
`localException`; an approved entry has approver, dates, a matching snapshot hash, an evidence pack with passing
security and critic verdicts and an SBOM, a signed-image digest when gateway-hosted, and an approver who is not the
requester.

## Grants

Default deny. Grant only what the request asks for, to the role or agent that needs it:

```yaml
  - { agent: release-manager, server: feature-flags, tools: [get_flag], environments: [dev, test] }
```

- Never `destructive` tools (validation fails); never `prod`.
- `tools: all-read` only when every read tool is wanted.
- No grant wider than the request: if it names one agent and two read tools, the grant names exactly those.

## Checks before the PR

The registry validation (whole registry and policy), the tool-description lint on `governance/mcp-tools/<id>.json`,
and the effective tools of each granted agent in its squad are the platform's MCP registry tools, which this runtime
does not have yet: report each as not run (contract item 10).
