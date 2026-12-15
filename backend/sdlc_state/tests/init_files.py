"""What sdlc-harness `21adf8c`'s `harness init` writes in single-team mode, shared by this folder's tests."""

from __future__ import annotations

import json

# What sdlc-harness `21adf8c`'s `harness init` writes (single-team mode), as a probe of its built CLI printed it.
CONFIG = """\
version: 1
profile: {profile}
marketplace:
  repo: alokkulkarni/sdlc-harness
  channel: stable
platform:
  repo: local
plugins:
  - sdlc-core
  - sdlc-design
  - sdlc-docs
{governance}  - sdlc-modernise
  - sdlc-quality
  - sdlc-release
  - sdlc-reverse
stacks: []
executors:
  - claude-code
  - claude-code-headless
  - copilot-ide
  - copilot-cli
  - copilot-cloud
git:
  integrationBranch: develop
  releaseBranchPrefix: release/
  protectedBranches:
    - main
    - develop
    - release/*
  stateBranch: harness-state
plan:
  leaseMinutes: 60
security:
  blockOn:
    - critical
    - high
{medium}approvers:
  specFreeze:
    - "@po"
  smeRules:
    - "@sme"
  smePlan:
    - "@sme"
  prApproval:
    - "@tl"
  prodRelease:
    - "@rel"
  crossSquad:
    - "@tl"
"""
PLATFORM = """\
version: 1
id: origin
name: origin (single-team)
profile: {profile}
repos:
  - name: origin
    url: ../origin.git
    stacks:
      - other
squads:
  - squads/default.yaml
sharedTeams:
  release:
    agents:
      - release-manager
    instances: 1
    approvers:
      - "@rel"
stateBranch: harness-state
"""
SQUAD = """\
id: default
platform: origin
name: Default squad
roster:
  lead:
    agents: [orchestrator]
    instances: 1
  analyst:
    agents: [requirements-analyst, spec-author]
    instances: 1
  designer:
    agents: [ux-designer, drawio-architect]
    instances: 1
  tester:
    agents: [backend-qa, web-qa, mobile-qa]
    instances: 2
  documenter:
    agents: [okf-documenter]
    instances: 1
  reviewer:
    agents: [critic, validator, security-reviewer]
    instances: 2
  brownfield:
    agents: [characterisation-tester, dependency-analyst, migration-planner, repo-cartographer, rules-extractor,
      ui-reverse-engineer, upgrade-engineer]
    instances: 1
gateOwners:
{owners}
owns:
  - repo: origin
    paths:
      - "**"
wipLimit: 2
"""
# init's --approvers: productOwners = specFreeze; techLeads = specFreeze + prApproval; smes = smeRules + smePlan.
FULL = {"productOwners": ["@po"], "techLeads": ["@po", "@tl"], "smes": ["@sme"]}
NO_SMES = {"productOwners": ["@po"], "techLeads": ["@po"]}


def owners_yaml(owners: dict[str, list[str]]) -> str:
    return "\n".join(f"  {k}: [{', '.join(json.dumps(p) for p in v)}]" for k, v in owners.items())
