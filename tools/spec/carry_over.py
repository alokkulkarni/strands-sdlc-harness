"""Write docs/requirements/carry-over.md from sdlc-harness's requirements and the dispositions below.

Usage: python3 tools/spec/carry_over.py <path to an sdlc-harness clone> <source commit> > docs/requirements/carry-over.md
The requirements are read with `git show <commit>:docs/requirements/requirements.md`, so the output depends only on
the commit. Every sdlc-harness requirement must have a disposition here; the script fails on one that does not.
"""
from __future__ import annotations

import re
import subprocess
import sys

K, C, W = "Kept", "Changed", "Withdrawn"

# id -> (disposition, in v1?, adaptation note)
DISPOSITIONS: dict[str, tuple[str, str, str]] = {
    **{f"REQ-ORC-{n:03d}": (K, "v1", "") for n in range(1, 16)},
    "REQ-ORC-005": (C, "v1", "Worktrees live inside each node run's sandbox; one run per node (REQ-RUN-008)."),
    "REQ-ORC-006": (C, "v1", "Any entry point (console, CLI, Actions) resumes from `.harness/` and the run's session snapshot (REQ-RUN-009)."),
    "REQ-ORC-009": (C, "v1", "In v1 (D-19). Each repository's nodes run in their own sandbox and git directory; the coordination repository holds the change state (SDD §6.10). Repositories with git submodules are allowed: declared submodules are cloned by the worker into its own git directory and never entered by git in the worktree; undeclared gitlinks and nested repositories are still refused (D-26). A submodule is declared in the repository's `.gitmodules` (D-36)."),
    "REQ-ORC-008": (C, "v1", "Agents open PRs with the `pr_open` typed tool, never `gh`; policy, not a hook, denies commit and push on protected branches."),
    "REQ-ORC-012": (K, "v1", "Started from the console (REQ-CON-004) or the CLI."),
    "REQ-ORC-015": (C, "v1", "The delivery node's check runs in the delivery sandbox (P-06; see REQ-AGT-014)."),
    **{f"REQ-AGT-{n:03d}": (K, "v1", "") for n in range(1, 15)},
    "REQ-AGT-001": (C, "v1", "The roster carries over; each agent runs as a Strands harness agent per node."),
    "REQ-AGT-002": (C, "v1", "Defined once in `definitions/` and loaded directly by the runtime; no generated platform files."),
    "REQ-AGT-003": (C, "v1", "Least privilege is compiled into the policy bundle (REQ-POL-002)."),
    "REQ-AGT-008": (C, "v1", "Swift and iOS run on the macOS build host (REQ-RUN-005, D-17)."),
    "REQ-AGT-014": (C, "v1", "`delivery verify` runs as a typed tool in a separate delivery sandbox (P-06), never on a person's host, the worker host or the run sandbox."),
    "REQ-PLT-001": (W, "—", "Claude Code withdrawn (D-01); entry points are REQ-RUN-011."),
    "REQ-PLT-002": (W, "—", "GitHub Copilot withdrawn (D-01); entry points are REQ-RUN-011."),
    "REQ-PLT-003": (W, "—", "One runtime; no capability matrix."),
    "REQ-PLT-004": (W, "—", "No generated platform artefacts; compiled policy is covered by REQ-POL-002."),
    "REQ-PLT-005": (W, "—", "Node dispatch is REQ-RUN-008."),
    "REQ-PLT-006": (W, "—", "Hooks replaced by the policy plugin (REQ-POL-001, REQ-POL-003)."),
    "REQ-PLT-007": (C, "v1", "Compose and the runner image carry over; the devcontainer is withdrawn."),
    "REQ-MDL-001": (C, "v1", "One `strands` binding per alias in `governance/models.yaml`, naming a router task route (D-32); a person overrides per run or per agent only with a `harness/pin/<model>` alias the profile and run key allow, audited (D-28)."),
    "REQ-MDL-002": (C, "v1", "Amazon Bedrock and the Anthropic API through the gateway; the Anthropic API by pin only, through the AgentCore router's Anthropic target, never in a fallback chain (D-29); Copilot-hosted models withdrawn."),
    "REQ-MDL-003": (C, "v1", "All model traffic goes through the gateway, with no exception. The gateway is LiteLLM with the AgentCore model router behind it, which picks the model per task route with fallback (D-27)."),
    "REQ-MDL-004": (C, "v1", "Chains live in the AgentCore router's task-route rules, not in `models.yaml`: a chain change is a change for every alias bound to that route, with their evals (D-32). A PR changing a route's rule triggers those aliases' evals and needs a platform approver, as a `models.yaml` change does (D-35)."),
    "REQ-MDL-005": (W, "—", "No traffic outside the gateway remains."),
    "REQ-MDL-006": (K, "v1", ""),
    **{f"REQ-RE-{n:03d}": (K, "v1", "") for n in range(1, 11)},
    **{f"REQ-MIG-{n:03d}": (K, "v1", "") for n in range(1, 9)},
    **{f"REQ-DOC-{n:03d}": (K, "v1", "") for n in range(1, 5)},
    "REQ-DST-001": (W, "—", "No plugin marketplace."),
    "REQ-DST-002": (W, "—", "No plugin manifests."),
    "REQ-DST-003": (C, "v1", "Semantic versions and `stable`/`next` channels for the Python packages, the console and the images."),
    "REQ-DST-004": (C, "v1", "`sdlc init` writes `.harness/config.yaml`, `AGENTS.md` (≤60 lines), workflows and CODEOWNERS; no Claude Code or Copilot files; it refuses a repository without branch protection (P-05) unless it is private and the profile is lite or smart, where it records harness enforcement (D-21)."),
    "REQ-DST-005": (W, "—", "Replaced by console roles (REQ-CON-001) and gateway controls."),
    "REQ-DST-006": (K, "v1", ""),
    **{f"REQ-GOV-{n:03d}": (K, "v1", "") for n in range(1, 11)},
    "REQ-GOV-005": (C, "v1", "Agents' PRs are authored by the squad GitHub App, so the lite rule that the PR author's \"Approved\" comment counts is withdrawn: every approval is a person's review, enforced by branch protection (P-05), or by `merge_request` on a repository without it (D-21)."),
    "REQ-GOV-008": (C, "v1", "Kept for repositories without branch protection (private repositories, D-21) in the lite and smart profiles; agents merge only through `merge_request` (REQ-APR-005). The regulated profile refuses such a repository."),
    "REQ-GOV-001": (C, "v1", "Three profiles — lite, regulated and smart (D-20) — as configuration in `definitions/profiles/`, not an overlay plugin."),
    "REQ-GOV-003": (C, "v1", "Evidence also names the definitions commit, the Strands version and the policy bundle hash."),
    "REQ-GOV-004": (C, "v1", "Written by the policy plugin and the worker (REQ-POL-007)."),
    "REQ-SEC-001": (C, "v1", "The policy plugin denies secret patterns in writes."),
    "REQ-SEC-002": (K, "v1", ""),
    "REQ-SEC-003": (C, "v1", "One container per run (REQ-RUN-004); credentials stay outside it (REQ-RUN-007)."),
    "REQ-SEC-004": (C, "v1", "No long-lived token exception remains (the Copilot cloud agent is withdrawn)."),
    "REQ-SEC-005": (C, "v1", "Enforced by the policy bundle and the gateway."),
    "REQ-SEC-006": (C, "v1", "Covers `web_search` and `web_fetch` results, MCP results, file contents and memory entries, all on by default (D-13); see REQ-POL-009."),
    "REQ-QA-001": (C, "v1", "≥85% line and branch coverage for every Python package and the console."),
    "REQ-QA-002": (C, "v1", "Golden tests for the compiled policy bundle and every built agent configuration."),
    "REQ-QA-003": (C, "v1", "Our own eval runner on Strands replaces `claude plugin eval`; the thresholds carry over."),
    "REQ-QA-004": (K, "v1", ""),
    "REQ-QA-005": (W, "—", "No Copilot parity."),
    "REQ-QA-006": (C, "v1", "Agents keep the models resolved through the `strands` bindings."),
    "REQ-QA-007": (K, "v1", ""),
    "REQ-QA-008": (K, "v1", ""),
    **{f"REQ-SQD-{n:03d}": (C, "v1", "One squad in v1 (D-08).") for n in range(1, 11)},
    "REQ-SQD-002": (K, "later", "Platforms of several squads after v1 (D-08)."),
    "REQ-SQD-008": (K, "later", "Shared release team after v1 (D-08)."),
    "REQ-SQD-009": (C, "v1", "A console view (REQ-CON-010) replaces the static page."),
    "REQ-SQD-010": (C, "v1", "The console replaces in-editor squad work."),
    "REQ-MCP-001": (K, "v1", ""),
    "REQ-MCP-002": (K, "v1", ""),
    "REQ-MCP-003": (C, "v1", "The worker gives each agent only its granted servers, all through the gateway."),
    "REQ-MCP-004": (C, "v1", "The runtime computes each agent's MCP tools (grant ∩ definition); no client rendering."),
    "REQ-MCP-005": (C, "v1", "Agents act with the squad identity; a person's own identity is used only for that person's console actions."),
    "REQ-MCP-006": (K, "later", "Needs a platform-engineering squad: after v1 (D-08). In v1 the platform team proposes registry entries through the console (REQ-CON-007)."),
    "REQ-MCP-007": (K, "v1", ""),
    "REQ-MCP-008": (K, "later", ""),
    "REQ-OBS-001": (K, "v1", ""),
    "REQ-OBS-002": (C, "v1", "Records written by the policy plugin and the worker."),
    "REQ-OBS-003": (C, "v1", "The opt-in content folder lives on the run volume, never on a person's machine; only platform-admins can read it, and the console never shows it to other roles."),
    "REQ-OBS-004": (C, "v1", "`sdlc audit trace` and the console trace view (REQ-CON-010)."),
    "REQ-OBS-005": (K, "v1", ""),
    **{f"NFR-{n:03d}": (K, "v1", "") for n in range(1, 12)},
    "NFR-002": (C, "v1", "OpenTelemetry from the worker, runtime, policy plugin and gateway."),
    "NFR-004": (C, "v1", "The per-run budget is enforced by the runtime (REQ-RUN-013)."),
    "NFR-005": (C, "v1", "`sdlc init` onboarding in under 10 minutes."),
    "NFR-006": (C, "v1", "Agent descriptions ≤300 characters; generated `AGENTS.md` ≤60 lines; detail lives in skills."),
    "NFR-007": (C, "v1", "Single source; compiled artefacts (policy bundle) marked and checked for drift."),
    "NFR-008": (C, "v1", "Default unchanged; named exceptions: Anthropic API pins (D-29) and Claude Fable 5.2 through Bedrock's global profile, in pins and chains (D-30). The `harness/bounded` models run in-Region in the source Region `eu-west-2` (D-41), within the default. A test over the router rules refuses any other non-EU model."),
    "NFR-009": (C, "v1", "Applies to the console too (REQ-CON-011)."),
}

# Acceptance that replaces the carried acceptance (Changed rows whose carried acceptance tests a withdrawn mechanism).
ACCEPTANCE_HERE: dict[str, str] = {
    "REQ-ORC-005": "Two coder nodes on different stacks run concurrently, each in its own sandbox and worktree on its node branch, and merge into their phase branch through approved PRs without conflicting writes.",
    "REQ-ORC-006": "A run stopped in the console resumes from the CLI or an Actions entry point, and vice versa, with no loss of state.",
    "REQ-ORC-008": "`sdlc plan create` refuses to branch from `main`; policy denies `commit` and `push` on `main`, the integration branch and `release/*`; agent PRs target the recorded base and `merge_request` refuses any other target; the PR body carries the evidence summary and links to the frozen spec.",
    "REQ-AGT-002": "Every agent and skill loads from `definitions/` alone; each run record names the definitions commit; CI fails a definition that does not validate.",
    "REQ-AGT-003": "The built configurations of critic and validator have no `write` or `edit` tool and a read-only worktree mount; an edit attempt is denied by policy.",
    "REQ-PLT-007": "`docker compose up` brings up console, API, worker, gateway, egress proxy and OpenTelemetry collector; a node run starts from the runner image.",
    "REQ-MDL-001": "No agent definition contains a provider model ID; the runtime resolves aliases from the register's `strands` bindings.",
    "REQ-MDL-002": "Register validation accepts Bedrock and Anthropic bindings routed through the gateway and rejects any other route.",
    "REQ-MDL-003": "Every model call of a smoke run appears in the gateway logs with agent, change, node and run; the worker has no route to a provider endpoint.",
    "REQ-DST-003": "A tagged release publishes the packages and images under `stable`; CI installs exact versions.",
    "REQ-DST-004": "`sdlc init` on an empty repository writes all files in one PR; a second run is idempotent; it stops, naming the missing setting, when branch protection or CODEOWNERS is absent, except on a private repository in the lite or smart profile, where it records harness enforcement.",
    "REQ-GOV-004": "Tampering with one record breaks chain verification; a tool call the policy denies and a tool call that fails each leave a record.",
    "REQ-GOV-005": "A PR with green checks and no person's approving review of its head commit cannot merge, in every profile; `merge_request` never auto-merges.",
    "REQ-SEC-001": "A seeded secret is blocked by policy on `write`, `edit` and `commit`, and by CI.",
    "REQ-SEC-003": "Egress to a non-allowlisted host fails inside a run sandbox, also with the proxy variables removed.",
    "REQ-SEC-004": "The credential inventory in SDD §10.1 matches the deployment and the workflows.",
    "REQ-SEC-005": "Each agent's built configuration lists only its effective MCP tools; the gateway refuses any other tool for the run's key.",
    "REQ-QA-001": "Coverage gate in CI for every Python package and the console.",
    "REQ-QA-002": "Golden files for the compiled policy bundle and for each agent's built configuration.",
    "REQ-QA-003": "As carried, reading \"Claude Code version\" as \"Strands version\" and `claude plugin eval` as `sdlc evals run`.",
    "REQ-QA-006": "As carried, reading \"Claude Code's version\" as \"the Strands version\".",
    "REQ-SQD-009": "The console's squad view matches the plan files.",
    "REQ-SQD-010": "Each console action is judged by the files and PRs it produces: editing the squad opens a PR that changes only `.harness/squads/<id>.yaml` and passes `sdlc squad validate`; assigning an intent or a feature records the squad in its file.",
    "REQ-MCP-003": "A call to a tool outside the run key's grants gets 403 at the gateway; a new upstream tool is refused; gateway audit records carry change, squad, node, agent and run.",
    "REQ-MCP-004": "Golden files of each agent's MCP tool list (role grant ∩ definition).",
    "REQ-MCP-005": "A Jira comment written by an agent shows the squad bot as author; a person's own console action shows the person; no long-lived secret in repositories or images.",
    "REQ-OBS-002": "In a fixture run: a denied tool call leaves a record with `decision: deny` and the rule ID, and no reason text; a failed one a record with an error class and the SHA-256 of the error text.",
    "REQ-OBS-004": "On a fixture change with two nodes, a review and one denied call, `sdlc audit trace` and the console trace view list them in span order with durations, models, tokens and cost; `--json` validates against `trace-view.schema.json`.",
}

ROW = re.compile(r"^\| ((?:REQ-[A-Z]+|NFR)-\d{3}) \|([^|]*)\|(.*)\|\s*$")
CELL = re.compile(r"(?<!\\)\|")


def main() -> None:
    repo, commit = sys.argv[1], sys.argv[2]
    text = subprocess.run(["git", "-C", repo, "show", f"{commit}:docs/requirements/requirements.md"],
                          check=True, capture_output=True, text=True).stdout
    rows = []
    for line in text.splitlines():
        m = ROW.match(line)
        if not m:
            continue
        rid, pri, rest = m.group(1), m.group(2).strip(), m.group(3)
        cells = [c.strip() for c in CELL.split(rest)]
        req = cells[0]
        acc = cells[1] if len(cells) > 1 and not rid.startswith("NFR") else ""
        if rid not in DISPOSITIONS:
            sys.exit(f"no disposition for {rid}")
        rows.append((rid, pri, req, acc))
    unknown = set(ACCEPTANCE_HERE) - {r[0] for r in rows if DISPOSITIONS[r[0]][0] == C}
    if unknown:
        sys.exit(f"acceptance overrides for requirements that are not Changed: {sorted(unknown)}")
    missing = set(DISPOSITIONS) - {r[0] for r in rows}
    if missing:
        sys.exit(f"dispositions for unknown requirements: {sorted(missing)}")

    counts = {K: 0, C: 0, W: 0}
    out = [
        "---",
        "title: Requirements carried from sdlc-harness",
        "status: v1.1 — frozen (F-002, M03, D-46)",
        f"source: sdlc-harness docs/requirements/requirements.md at commit {commit[:7]}",
        "generator: tools/spec/carry_over.py (edit the dispositions there, then regenerate)",
        "---",
        "",
        "# Requirements carried from sdlc-harness",
        "",
        "Every sdlc-harness requirement, with what happens to it here. IDs are unchanged.",
        "",
        "- **Kept**: binding here as written, with its carried acceptance, read with the substitutions below.",
        "- **Changed**: binding as written except for the adaptation; where the last column gives **Acceptance here**, that",
        "  replaces the carried acceptance, otherwise the carried acceptance applies with the substitutions.",
        "- **Withdrawn**: not a requirement here; the last column says what replaces it, if anything.",
        "",
        "**Substitutions for Kept and Changed text.**",
        "",
        "1. IDs inside carried text — decisions (`D-`), questions (`Q-`), constraints (`C-`), spikes, owner decisions,",
        "   milestones (`Mxx`), SDD sections and ADR numbers — are sdlc-harness's: read them with the prefix `SH-`.",
        "2. A person running `harness <command>` reads as `sdlc <command>` (name: P-04, D-12). An agent running a `harness` or `gh` command",
        "   reads as the typed tool or sandbox command that `docs/sdd/command-map.md` names for it.",
        "3. A hook reads as the policy rule of the same name (REQ-POL-003).",
        "4. \"Claude Code\", \"Copilot\", \"plugin\" and \"surface\" read as the Strands runtime and its entry points",
        "   (REQ-RUN-011); \"subagent\" reads as a node run (REQ-RUN-008); `CLAUDE.md` in a product repository reads `AGENTS.md`.",
        "5. \"Interactive\" or \"the person's session\" reads as a person's own console action; \"the person's machine\" or",
        "   \"host\" reads as the worker host, except where the adaptation says otherwise.",
        "6. Text tied only to a withdrawn surface has no effect.",
        "",
        "| ID | Pri / area | Disposition | v1 | sdlc-harness requirement | sdlc-harness acceptance | Adaptation |",
        "|----|-----|-------------|----|--------------------------|-------------------------|------------|",
    ]
    for rid, pri, req, acc in rows:
        disp, v1, note = DISPOSITIONS[rid]
        counts[disp] += 1
        if rid in ACCEPTANCE_HERE:
            note = (note + " " if note else "") + "**Acceptance here:** " + ACCEPTANCE_HERE[rid]
        out.append(f"| {rid} | {pri} | {disp} | {v1} | {req} | {acc} | {note} |")
    out += ["", f"Totals: {counts[K]} kept, {counts[C]} changed, {counts[W]} withdrawn ({len(rows)} in all).", ""]
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
