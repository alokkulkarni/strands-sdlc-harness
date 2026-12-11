"""Write docs/requirements/carry-over.md from sdlc-harness's requirements.md and the dispositions below.

Usage: python3 tools/spec/carry_over.py <path to sdlc-harness/docs/requirements/requirements.md> <source commit>
Every sdlc-harness requirement must have a disposition here; the script fails on one that does not.
"""
from __future__ import annotations

import re
import sys

K, C, W = "Kept", "Changed", "Withdrawn"

# id -> (disposition, in v1?, adaptation note)
DISPOSITIONS: dict[str, tuple[str, str, str]] = {
    **{f"REQ-ORC-{n:03d}": (K, "v1", "") for n in range(1, 16)},
    "REQ-ORC-005": (C, "v1", "Worktrees live inside each node run's sandbox; one run per node (REQ-RUN-008)."),
    "REQ-ORC-006": (C, "v1", "Any entry point (console, CLI, Actions) resumes from `.harness/` and the run's session snapshot (REQ-RUN-009)."),
    "REQ-ORC-009": (K, "later", "Multi-repository changes after v1 (Q-07)."),
    **{f"REQ-AGT-{n:03d}": (K, "v1", "") for n in range(1, 15)},
    "REQ-AGT-001": (C, "v1", "The roster carries over; each agent runs as a Strands harness agent per node."),
    "REQ-AGT-002": (C, "v1", "Defined once in `definitions/` and loaded directly by the runtime; no generated platform files."),
    "REQ-AGT-003": (C, "v1", "Least privilege is compiled into the policy bundle (REQ-POL-002)."),
    "REQ-AGT-008": (K, "v1", "Swift needs a macOS build host (REQ-RUN-005, Q-05)."),
    "REQ-PLT-001": (W, "—", "Claude Code withdrawn (D-01); entry points are REQ-RUN-011."),
    "REQ-PLT-002": (W, "—", "GitHub Copilot withdrawn (D-01); entry points are REQ-RUN-011."),
    "REQ-PLT-003": (W, "—", "One runtime; no capability matrix."),
    "REQ-PLT-004": (W, "—", "No generated platform artefacts; compiled policy is covered by REQ-POL-002."),
    "REQ-PLT-005": (W, "—", "Node dispatch is REQ-RUN-008."),
    "REQ-PLT-006": (W, "—", "Hooks replaced by the policy plugin (REQ-POL-001, REQ-POL-003)."),
    "REQ-PLT-007": (C, "v1", "Compose and the runner image carry over; the devcontainer is withdrawn."),
    "REQ-MDL-001": (C, "v1", "One `strands` binding per alias in `governance/models.yaml`."),
    "REQ-MDL-002": (C, "v1", "Amazon Bedrock and the Anthropic API through the gateway; Copilot-hosted models withdrawn."),
    "REQ-MDL-003": (C, "v1", "All model traffic goes through the gateway, with no exception."),
    "REQ-MDL-004": (K, "v1", ""),
    "REQ-MDL-005": (W, "—", "No traffic outside the gateway remains."),
    "REQ-MDL-006": (K, "v1", ""),
    **{f"REQ-RE-{n:03d}": (K, "v1", "") for n in range(1, 11)},
    **{f"REQ-MIG-{n:03d}": (K, "v1", "") for n in range(1, 9)},
    **{f"REQ-DOC-{n:03d}": (K, "v1", "") for n in range(1, 5)},
    "REQ-DST-001": (W, "—", "No plugin marketplace."),
    "REQ-DST-002": (W, "—", "No plugin manifests."),
    "REQ-DST-003": (C, "v1", "Semantic versions and `stable`/`next` channels for the Python packages, the console and the images."),
    "REQ-DST-004": (C, "v1", "`sdlc init` writes `.harness/config.yaml`, `AGENTS.md` (≤60 lines), workflows and CODEOWNERS; no Claude Code or Copilot files."),
    "REQ-DST-005": (W, "—", "Replaced by console roles (REQ-CON-001) and gateway controls."),
    "REQ-DST-006": (K, "v1", ""),
    **{f"REQ-GOV-{n:03d}": (K, "v1", "") for n in range(1, 11)},
    "REQ-GOV-001": (C, "v1", "Profiles are configuration in `definitions/profiles/`, not an overlay plugin."),
    "REQ-GOV-003": (C, "v1", "Evidence also names the definitions commit, the Strands version and the policy bundle hash."),
    "REQ-GOV-004": (C, "v1", "Written by the policy plugin and the worker (REQ-POL-007)."),
    "REQ-SEC-001": (C, "v1", "The policy plugin denies secret patterns in writes."),
    "REQ-SEC-002": (K, "v1", ""),
    "REQ-SEC-003": (C, "v1", "One container per run (REQ-RUN-004); credentials stay outside it (REQ-RUN-007)."),
    "REQ-SEC-004": (C, "v1", "No long-lived token exception remains (the Copilot cloud agent is withdrawn)."),
    "REQ-SEC-005": (C, "v1", "Enforced by the policy bundle and the gateway."),
    "REQ-SEC-006": (K, "v1", ""),
    "REQ-QA-001": (C, "v1", "≥85% line and branch coverage for every Python package and the console."),
    "REQ-QA-002": (C, "v1", "Golden tests for the compiled policy bundle and every built agent configuration."),
    "REQ-QA-003": (C, "v1", "Our own eval runner on Strands replaces `claude plugin eval`; the thresholds carry over."),
    "REQ-QA-004": (K, "v1", ""),
    "REQ-QA-005": (W, "—", "No Copilot parity."),
    "REQ-QA-006": (C, "v1", "Agents keep the models resolved through the `strands` bindings."),
    "REQ-QA-007": (K, "v1", ""),
    "REQ-QA-008": (K, "v1", ""),
    **{f"REQ-SQD-{n:03d}": (K, "v1", "One squad in v1 (D-08).") for n in range(1, 11)},
    "REQ-SQD-002": (K, "later", "Platforms of several squads after v1 (D-08)."),
    "REQ-SQD-008": (K, "later", "Shared release team after v1 (D-08)."),
    "REQ-SQD-009": (C, "v1", "A console view (REQ-CON-010) replaces the static page."),
    "REQ-SQD-010": (C, "v1", "The console replaces in-editor squad work."),
    "REQ-MCP-001": (K, "v1", ""),
    "REQ-MCP-002": (K, "v1", ""),
    "REQ-MCP-003": (C, "v1", "The worker gives each agent only its granted servers, all through the gateway."),
    "REQ-MCP-004": (C, "v1", "The runtime computes each agent's MCP tools (grant ∩ definition); no client rendering."),
    "REQ-MCP-005": (C, "v1", "Agents act with the squad identity; a person's own identity is used only for that person's console actions."),
    "REQ-MCP-006": (K, "v1", ""),
    "REQ-MCP-007": (K, "v1", ""),
    "REQ-MCP-008": (K, "later", ""),
    "REQ-OBS-001": (K, "v1", ""),
    "REQ-OBS-002": (C, "v1", "Records written by the policy plugin and the worker."),
    "REQ-OBS-003": (K, "v1", ""),
    "REQ-OBS-004": (C, "v1", "`sdlc audit trace` and the console trace view (REQ-CON-010)."),
    "REQ-OBS-005": (K, "v1", ""),
    **{f"NFR-{n:03d}": (K, "v1", "") for n in range(1, 12)},
    "NFR-002": (C, "v1", "OpenTelemetry from the worker, runtime, policy plugin and gateway."),
    "NFR-004": (C, "v1", "The per-run budget is enforced by the runtime (REQ-RUN-013)."),
    "NFR-005": (C, "v1", "`sdlc init` onboarding in under 10 minutes."),
    "NFR-006": (C, "v1", "Agent descriptions ≤300 characters; generated `AGENTS.md` ≤60 lines; detail lives in skills."),
    "NFR-007": (C, "v1", "Single source; compiled artefacts (policy bundle) marked and checked for drift."),
    "NFR-009": (C, "v1", "Applies to the console too (REQ-CON-011)."),
}

ROW = re.compile(r"^\| ((?:REQ-[A-Z]+|NFR)-\d{3}) \|([^|]*)\|(.*)\|\s*$")
CELL = re.compile(r"(?<!\\)\|")


def main() -> None:
    src, commit = sys.argv[1], sys.argv[2]
    rows = []
    for line in open(src, encoding="utf-8"):
        m = ROW.match(line)
        if not m:
            continue
        rid, pri, rest = m.group(1), m.group(2).strip(), m.group(3)
        text = CELL.split(rest)[0].strip()
        if rid not in DISPOSITIONS:
            sys.exit(f"no disposition for {rid}")
        rows.append((rid, pri, text))
    missing = set(DISPOSITIONS) - {r[0] for r in rows}
    if missing:
        sys.exit(f"dispositions for unknown requirements: {sorted(missing)}")

    counts = {K: 0, C: 0, W: 0}
    out = [
        "---",
        "title: Requirements carried from sdlc-harness",
        "status: Draft v0.1 — not frozen (freeze in M00)",
        f"source: sdlc-harness docs/requirements/requirements.md at commit {commit}",
        "generator: tools/spec/carry_over.py (edit the dispositions there, then regenerate)",
        "---",
        "",
        "# Requirements carried from sdlc-harness",
        "",
        "Every sdlc-harness requirement, with what happens to it here. IDs are unchanged.",
        "",
        "- **Kept**: binding here as written, read with the substitutions below.",
        "- **Changed**: binding as written except for the adaptation in the last column.",
        "- **Withdrawn**: not a requirement here; the last column says what replaces it, if anything.",
        "",
        "**Substitutions for Kept and Changed text.** `harness <command>` reads `sdlc <command>`. A hook reads as the",
        "policy plugin's rule of the same name (REQ-POL-003). \"Claude Code\", \"Copilot\", \"plugin\" and \"surface\" read as",
        "the Strands runtime and its entry points (REQ-RUN-011). `CLAUDE.md` in a product repository reads `AGENTS.md`.",
        "\"Subagent\" reads as a node run (REQ-RUN-008). Text tied only to a withdrawn surface has no effect.",
        "",
        "| ID | Pri / area | Disposition | v1 | sdlc-harness requirement | Adaptation |",
        "|----|-----|-------------|----|--------------------------|------------|",
    ]
    for rid, pri, text in rows:
        disp, v1, note = DISPOSITIONS[rid]
        counts[disp] += 1
        out.append(f"| {rid} | {pri} | {disp} | {v1} | {text} | {note} |")
    out += ["", f"Totals: {counts[K]} kept, {counts[C]} changed, {counts[W]} withdrawn ({len(rows)} in all).", ""]
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
