"""Architecture diagrams for strands-sdlc-harness (docs/architecture/drawio/*.drawio).

Usage: python3 tools/diagrams/architecture.py docs/architecture/drawio
Then:  tools/diagrams/export.sh docs/architecture
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import drawio  # noqa: E402
from drawio import Diagram  # noqa: E402

drawio.PALETTE.update({
    "strands": ("#FDEBD0", "#CA6F1E"),
    "console": ("#E8DAEF", "#7D3C98"),
})
drawio.GROUP_FILL.update({"strands": "#FEF9F3", "console": "#FAF5FC"})

SUB = "strands-sdlc-harness · spec v1.0, frozen (F-001) · 2026-12-11"


def a01_system_context() -> Diagram:
    d = Diagram("a01-system-context", "A01 · System context", SUB + " · C4 level 1", 1720, 980)
    people = [
        ("req", "<b>Requester / developer</b><br>starts changes, answers questions"),
        ("appr", "<b>Approver</b><br>tech lead · product owner · SME"),
        ("maint", "<b>Squad maintainer</b><br>agents, skills, permissions"),
        ("plat", "<b>Platform team</b><br>models, MCP registry, runner image"),
        ("risk", "<b>Risk and audit</b><br>evidence, audit trail, traces"),
    ]
    for i, (cid, label) in enumerate(people):
        d.actor(cid, label, 40, 150 + i * 120, 250, 68)
    d.node("h", "<b>strands-sdlc-harness</b><br><br>web console · control API · worker"
                "<br>agents run on the Strands Python harness, one sandboxed run per plan node"
                "<br>one policy plugin on every tool call · state and evidence in git (.harness/)"
                "<br>local Docker first, then Kubernetes",
           540, 290, 620, 230, kind="strands", size=13)
    ext = [
        ("gh", "<b>GitHub</b><br>repos · PRs · reviews · branch protection · Actions"),
        ("cfg", "<b>This repository</b><br>definitions · governance · config PRs"),
        ("idp", "<b>Identity provider</b><br>OIDC sign-in and groups"),
        ("jira", "<b>Jira</b><br>features · questions · status"),
        ("fig", "<b>Figma</b><br>design context and frames"),
        ("mac", "<b>macOS build host</b><br>Swift and iOS builds (v1)"),
    ]
    for i, (cid, label) in enumerate(ext):
        d.node(cid, label, 1360, 150 + i * 100, 320, 68, kind="external")
    d.node("gw", "<b>Gateway</b> (LiteLLM) — models and MCP<br>keys · budgets · audit · region pinning · kill switch",
           590, 640, 520, 80, kind="gateway")
    d.node("bed", "<b>Amazon Bedrock</b> · eu-west-2<br>EU geographic profiles", 590, 820, 260, 70, kind="external")
    d.node("anth", "<b>Anthropic API</b><br>optional binding", 880, 820, 230, 70, kind="external")

    labels = ["console: start, steer, answer", "console: approve paused tool calls",
              "console: propose changes (PRs)", "model register, MCP registry", "console: evidence and traces"]
    for i, ((cid, _), lab) in enumerate(zip(people, labels)):
        d.edge(cid, "h", lab, exit=(1, 0.5), entry=(0, 0.1 + i * 0.2), straight=True)
    d.edge("appr", "gh", "approves PRs — the gates of record", exit=(0, 0.5), entry=(0, 0.5), color="#B85450",
           width=1.6, points=[(18, 304), (18, 110), (1300, 110), (1300, 184)])
    ext_labels = ["squad GitHub App: commits, PRs", "definitions at a pinned commit", "OIDC",
                  "Jira MCP via gateway", "Figma MCP via gateway", "SSH sandbox"]
    for i, ((cid, _), lab) in enumerate(zip(ext, ext_labels)):
        d.edge("h", cid, lab, exit=(1, 0.08 + i * 0.168), entry=(0, 0.5), straight=True)
    d.edge("h", "gw", "every model and MCP call", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("gw", "bed", "", exit=(0.3, 1), entry=(0.5, 0))
    d.edge("gw", "anth", "", exit=(0.8, 1), entry=(0.5, 0))
    d.legend(40, 780, [("human", "Person / role"), ("strands", "This harness"), ("gateway", "Gateway"),
                       ("external", "External system")], w=220)
    d.note("n1", "<b>No IDE route</b> (D-01). People work in the console and on GitHub.<br>"
                 "<b>Gates of record</b> are GitHub reviews (D-05); the console mirrors them.",
           1360, 780, 320, 90)
    return d


def a02_containers() -> Diagram:
    d = Diagram("a02-containers", "A02 · Containers", SUB + " · C4 level 2", 1820, 1080)
    d.actor("squad", "<b>Squad members</b><br>browser", 40, 160, 210, 70)
    d.actor("cli", "<b>People and CI</b><br><code>sdlc</code> CLI · GitHub Actions", 40, 600, 210, 70)
    d.actor("ap", "<b>Approvers</b><br>review PRs on GitHub", 40, 980, 210, 70)
    d.group("g", "strands-sdlc-harness — local Docker Compose (v1)", 280, 100, 1080, 820, kind="strands")
    d.node("con", "<b>Console</b><br>TypeScript · React · Vite", 320, 150, 240, 80, kind="console")
    d.node("api", "<b>Control API</b> (sdlc_api)<br>FastAPI · OIDC · roles · REST · SSE", 620, 150, 300, 80)
    d.node("dex", "<b>Dex</b> (local) / identity provider<br>OIDC sign-in · placeholder groups (D-18)", 980, 150, 340, 70, kind="external")
    d.group("w", "Worker (sdlc_worker) — run slots · worktrees · resume · definitions at a pinned commit",
            320, 290, 600, 300, kind="strands", size=12)
    d.node("st", "<b>State library</b> (sdlc_state)<br>.harness/ files · gate verify · audit chain", 340, 340, 270, 80,
           kind="state")
    d.node("pol", "<b>Policy engine</b> (sdlc_policy)<br>fail closed · Cedar · rules<br>person or classifier · audit<br>results marked as data",
           340, 470, 270, 80, kind="governance", size=11)
    d.node("tt", "<b>Typed tools</b> (sdlc_tools)<br>plan · gates · commit · push · PRs", 630, 340, 270, 80)
    d.node("rt", "<b>Runtime</b> (sdlc_runtime)<br>Strands harness agent per node run<br>harness defaults on", 630, 470, 270, 80, kind="strands", size=11)
    d.db("vol", "<b>Run volume</b><br>sessions · interrupts · offloaded results<br>deleted when the change merges", 340, 650, 230, 100)
    d.db("mem", "<b>Memory store</b><br>per repository and agent role<br>durable · outside every repository", 340, 790, 230, 100)
    d.node("sb", "<b>Run sandboxes</b> — one hardened container per node run<br>runner image · non-root · worktree only<br>"
                 "no credentials · code-intel MCP over stdio", 600, 660, 320, 90, kind="coder", size=11)
    d.node("gw", "<b>Gateway</b> (LiteLLM)<br>models + MCP · keys · budgets · audit", 980, 300, 340, 80, kind="gateway")
    d.node("cls", "<b>Policy classifier</b><br>smart profile only", 1100, 396, 118, 50, kind="governance", size=10)
    d.node("kb", "<b>Key broker</b><br>run keys (ADR-0015)", 1008, 396, 86, 50, kind="gateway", size=9)
    d.node("mt", "<b>model-tasks</b> MCP<br>(carried)", 980, 470, 160, 70, kind="reverse")
    d.node("jmcp", "<b>Jira, GitHub, Figma</b><br>MCP servers", 1160, 470, 160, 70, kind="reverse")
    d.node("ds", "<b>Delivery sandbox</b> — one per check; gVisor, microVM or host", 980, 575, 340, 55, kind="coder", size=11)
    d.node("eg", "<b>Egress proxy</b><br>allowlist · web tools", 980, 670, 160, 70, kind="external")
    d.node("ot", "<b>OTel collector</b><br>traces from worker, runtime, gateway<br>profile: Grafana · Tempo · Loki", 1160, 670, 160, 70, kind="docs", size=10)

    d.node("gh", "<b>GitHub</b><br>product repos · .harness/ state<br>this repo: definitions · config PRs"
                 "<br>reviews · branch protection", 1440, 120, 340, 120, kind="external")
    d.node("jira", "<b>Jira</b><br>via its MCP server", 1440, 330, 340, 90, kind="external")
    d.node("bed", "<b>Amazon Bedrock</b><br>eu-west-2 · EU geographic profiles", 1440, 470, 340, 90, kind="external")
    d.node("mac", "<b>macOS build host</b> (v1)<br>SSH sandbox · one user and folder per run", 1440, 690, 340, 90, kind="external")

    d.edge("squad", "con", "HTTPS", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("con", "api", "REST + SSE", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("api", "dex", "OIDC", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("api", "w", "run requests · answers · events", exit=(0.4, 1), entry=(0.7, 0))
    d.edge("api", "gh", "read state · reviews · open config PRs", exit=(0.8, 0), entry=(0, 0.3),
           points=[(860, 115), (1400, 115), (1400, 156)])
    d.edge("tt", "gh", "squad GitHub App: commit · push · PRs", exit=(1, 0.2), entry=(0, 0.75),
           points=[(945, 356), (945, 258), (1410, 258), (1410, 210)])
    d.edge("tt", "st", "writes", exit=(0, 0.5), entry=(1, 0.5))
    d.edge("rt", "pol", "every tool call", exit=(0, 0.5), entry=(1, 0.5))
    d.edge("rt", "gw", "model calls:<br>alias · tags<br>traceparent", exit=(1, 0.3), entry=(0, 0.8),
           points=[(945, 494), (945, 364)])
    d.edge("rt", "sb", "shell + file tools (docker exec)", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("cls", "gw", "", exit=(0.5, 0), entry=(0.53, 1))
    d.edge("kb", "gw", "", exit=(0.5, 0), entry=(0.19, 1))
    d.edge("w", "kb", "", exit=(1, 0.355), entry=(0, 0.2))
    d.edge("w", "mem", "", exit=(0.44, 1), entry=(1, 0.5), points=[(584, 835)])
    d.edge("gw", "mt", "", exit=(0.02, 1), entry=(0.04, 0))
    d.edge("gw", "jmcp", "", exit=(0.75, 1), entry=(0.5, 0))
    d.edge("w", "ds", "delivery_verify", exit=(1, 0.95), entry=(0, 0.5), points=[(950, 575), (950, 602)])
    d.edge("jmcp", "jira", "", exit=(1, 0.3), entry=(0, 0.5), points=[(1360, 491), (1360, 375)])
    d.edge("gw", "bed", "", exit=(1, 0.7), entry=(0, 0.5), points=[(1385, 356), (1385, 515)])
    d.edge("sb", "eg", "egress", exit=(1, 0.7), entry=(0, 0.75), straight=True)
    d.edge("sb", "mac", "", dashed=True, exit=(0.5, 1), entry=(0, 0.5), points=[(760, 790), (1400, 790), (1400, 735)])
    d.edge("cli", "api", "start runs", exit=(1, 0.5), entry=(0, 0.9),
           points=[(266, 635), (266, 262), (600, 262), (600, 222)])
    d.edge("ap", "gh", "review PRs — the gates of record", color="#B85450", width=1.6, exit=(1, 0.5), entry=(1, 0.5),
           points=[(1800, 1015), (1800, 180)])
    d.legend(40, 300, [("console", "Console"), ("strands", "Runtime / worker"), ("governance", "Policy"),
                       ("state", "State"), ("coder", "Sandbox"), ("gateway", "Gateway"), ("external", "External")], w=210)
    return d


def a03_node_run() -> Diagram:
    d = Diagram("a03-node-run", "A03 · One node run", SUB + " · lifecycle of a plan node (SDD §6)", 1760, 900)
    steps = [
        ("s1", "<b>1 · Start</b><br>console, CLI or Actions asks the API<br>role check · run request recorded", "console"),
        ("s2", "<b>2 · Claim</b><br>worker leases the node · mints the run's gateway key<br>run record: definitions commit, agent,<br>model alias, Strands version, policy hash", "strands"),
        ("s3", "<b>3 · Prepare</b><br>fetch into the worker's own git dir · node worktree<br>start hardened container from runner image<br>open session dir · memory folder (repo, role)", "strands"),
        ("s4", "<b>4 · Build</b><br>create_harness from the definition<br>policy plugin attached<br>harness defaults on; every call through policy", "strands"),
    ]
    for i, (cid, label, kind) in enumerate(steps):
        d.node(cid, label, 40 + i * 430, 130, 370, 120, kind=kind, size=12)
    for a, b in zip(["s1", "s2", "s3"], ["s2", "s3", "s4"]):
        d.edge(a, b, "", exit=(1, 0.5), entry=(0, 0.5))
    d.node("s5", "<b>5 · Execute</b> (loop)<br>model via gateway → tool call → <b>policy plugin</b><br>"
                 "shell/file → sandbox · typed tool → worker · MCP → gateway<br>events stream to the console",
           600, 340, 560, 120, kind="strands", size=12)
    d.edge("s4", "s5", "", exit=(0.5, 1), entry=(1, 0.5), points=[(1515, 400)])
    d.node("s6", "<b>6 · Finish</b><br>stop rules (bounded resume) · run end record<br>audit segment closed · key revoked · container removed",
           1240, 560, 480, 110, kind="strands", size=12)
    d.node("s7", "<b>7 · Next</b><br>orchestrator sees the node's status · dispatches the next ready nodes<br>(until M10: the worker's queue, D-90)",
           1240, 730, 480, 90, kind="harness", size=12)
    d.edge("s5", "s6", "agent finishes", exit=(1, 0.8), entry=(0.5, 0), points=[(1480, 436)])
    d.edge("s6", "s7", "", exit=(0.5, 1), entry=(0.5, 0))
    d.node("p1", "<b>5a · Pause</b> (lite, regulated; smart if flagged)<br>interrupt in the snapshot · run and node <b>paused-ask</b><br>container removed · worktree kept · slot released", 40, 560, 300, 100, kind="warn", size=11)
    d.node("p2", "<b>Inbox</b><br>an approver decides in the console<br>(regulated: not the requester)", 400, 560, 300, 100,
           kind="console")
    d.node("p3", "<b>Resume</b><br>new container on the same worktree<br>session reloaded · the hook receives the decision", 760, 560, 300, 100, kind="warn", size=11)
    d.edge("s5", "p1", "call needs a person (lite, regulated; smart: only if the classifier flags it)", exit=(0, 0.5), entry=(0.5, 0), points=[(190, 400)])
    d.edge("p1", "p2", "", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("p2", "p3", "approve / deny + reason", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("p3", "s5", "", exit=(0.5, 0), entry=(0.55, 1))
    d.note("n1", "<b>Gates of record are not here.</b> Spec freeze, PR merges and releases are GitHub reviews "
                 "(ADR-0004). The orchestrator's <code>merge_request</code> merges only when they are recorded and checks are green.",
           40, 730, 560, 90)
    d.note("n2", "<b>Credentials never enter the sandbox</b> (ADR-0006): commit, push and PRs are typed tools the worker runs "
                 "with the squad GitHub App; models and MCP go through the gateway with the run's own key.",
           640, 730, 560, 90)
    return d


def a04_policy_decision() -> Diagram:
    d = Diagram("a04-policy-decision", "A04 · Policy decision for one tool call",
                SUB + " · the policy engine, adapted as a Strands plugin (ADR-0005, SDD §9)", 1500, 1160)
    d.node("call", "<b>Tool call</b><br>BeforeToolCallEvent", 560, 110, 300, 70, kind="strands")
    d.node("g1", "<b>1 · Fail closed</b><br>bundle loaded · within time budget · no error", 560, 220, 300, 70, kind="governance")
    d.node("g2", "<b>2 · Static permissions</b> (Cedar, default deny)<br>agent × tool × command × paths × MCP × destination",
           530, 330, 360, 80, kind="governance")
    d.node("g3", "<b>3 · Stateful rules</b> (ported hooks)<br>protected branches · spec integrity · secrets · run and plan budgets<br>"
                 "no direct merge · no agent approval · checkout scope · MCP scope", 500, 450, 420, 100, kind="governance")
    d.gate("g4", "4 · needs a<br>decision?", 650, 590, 120, 90, size=11)
    d.node("hitl", "<b>Interrupt</b> (lite, regulated; smart if flagged)<br>event.interrupt(…) → console inbox<br>approver decides on the call's digest", 900, 595, 300, 80, kind="console", size=11)
    d.node("cls", "<b>Classifier</b> (smart)<br>harness/policy-classifier via gateway<br>flags or not · error or timeout → deny", 330, 600, 270, 70,
           kind="governance", size=11)
    d.node("data", "<b>Result marked as data</b><br>untrusted-data envelope (SDD §9.6)", 560, 840, 300, 60, kind="governance")
    d.node("ok", "<b>Allow</b><br>run the tool: sandbox · worker · gateway", 560, 730, 300, 70, kind="ok")
    d.node("deny", "<b>Deny</b><br>cancel_tool = reason<br>the agent sees why", 120, 220, 250, 330, kind="gate")
    d.node("aud", "<b>5 · Audit</b><br>hash-chained record: decision, rule, person or classifier<br>trace and span IDs · hashes, never content",
           530, 950, 360, 80, kind="state")
    for a, b in [("call", "g1"), ("g1", "g2"), ("g2", "g3")]:
        d.edge(a, b, "pass", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("g3", "g4", "", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("g4", "ok", "no", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("g4", "hitl", "yes · lite, regulated", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("g4", "cls", "yes · smart", exit=(0, 0.5), entry=(1, 0.5))
    d.edge("cls", "ok", "not flagged", exit=(0.5, 1), entry=(0, 0.5), points=[(465, 765)])
    d.edge("cls", "deny", "error · timeout", exit=(0.25, 0), entry=(0.5, 1), dashed=True, points=[(397, 570), (245, 570)])
    d.edge("cls", "hitl", "flagged → a person (D-24)", exit=(0.9, 0), entry=(0.8, 0), points=[(573, 582), (1140, 582)])
    d.edge("hitl", "ok", "approved", exit=(0.5, 1), entry=(1, 0.5), points=[(1050, 765)])
    d.edge("hitl", "deny", "denied", exit=(0.3, 0), entry=(0.5, 1), dashed=True, points=[(990, 570), (245, 570)])
    for g, ey in [("g1", 0.106), ("g2", 0.4545), ("g3", 0.848)]:
        d.edge(g, "deny", "fail", exit=(0, 0.5), entry=(1, ey), color="#B85450", straight=True)
    d.edge("ok", "data", "AfterToolCallEvent", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("data", "aud", "", exit=(0.5, 1), entry=(0.5, 0))
    d.edge("deny", "aud", "", exit=(0, 0.5), entry=(0, 0.5), points=[(90, 385), (90, 990)])
    d.node("stop", "<b>After the agent's turn</b> (AfterInvocationEvent)<br>orchestrator with open nodes · reviewer without a verdict<br>"
                   "→ resume with the reason, up to the bound → else run <b>blocked</b>",
           1000, 950, 460, 90, kind="warn")
    d.note("n1", "The classifier runs only at step 4, only in the smart profile. It flags a call for a person and "
                 "never allows what steps 1–3 denied (D-24, M01 S-18). Not used: natural-language interventions "
                 "(not deterministic); Dogwood (experimental, in-memory history).", 1000, 1070, 460, 70, size=10)
    return d


def a05_milestone_dag() -> Diagram:
    d = Diagram("a05-milestone-dag", "A05 · Milestone DAG",
                SUB + " · plan/build-plan.md §1 · transitive edges omitted", 2500, 760)
    nodes = {
        "M00": ("M00 · spec review", 0, 0), "M01": ("M01 · spike", 1, 0), "M02": ("M02 · freeze, skeleton, CI", 2, 0),
        "M03": ("M03 · core, content", 3, 0), "M04": ("M04 · state, CLI", 4, 0), "M05": ("M05 · policy", 5, 0),
        "M06": ("M06 · runtime, typed tools", 6, 0), "M07": ("M07 · worker, API", 7, 0),
        "M08": ("M08 · console I", 8, -1.5), "M10": ("M10 · evals, e2e", 8, 1),
        "M09": ("M09 · console II", 9, -1.5), "M11": ("M11 · brownfield", 9, 0), "M12": ("M12 · governance", 9, 1),
        "M13": ("M13 · squad, Jira, Actions", 9, 2), "M16": ("M16 · multi-repository", 10, 2),
        "M14": ("M14 · pilot 0.1", 11, 0), "M15": ("M15 · Kubernetes", 12, 0),
    }
    kinds = {"M00": "ok", "M01": "warn", "M02": "harness", "M08": "console", "M09": "console", "M05": "governance",
             "M12": "governance", "M11": "reverse", "M14": "ok", "M15": "ok"}
    for k, (label, col, row) in nodes.items():
        d.node(k, f"<b>{label}</b>", 30 + col * 190, 330 + row * 110, 150, 64, kind=kinds.get(k, "strands"), size=11)
    chain = ["M00", "M01", "M02", "M03", "M04", "M05", "M06", "M07"]
    for a, b in zip(chain, chain[1:]):
        d.edge(a, b, "", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("M07", "M08", "", exit=(1, 0.3), entry=(0, 0.5))
    d.edge("M07", "M10", "", exit=(1, 0.7), entry=(0, 0.5))
    d.edge("M08", "M09", "", exit=(1, 0.5), entry=(0, 0.5))
    for t in ["M11", "M12", "M13"]:
        d.edge("M10", t, "", exit=(1, 0.5), entry=(0, 0.5))
    d.edge("M13", "M16", "", exit=(1, 0.5), entry=(0, 0.5))
    for src, ey in [("M09", 0.1), ("M11", 0.5), ("M12", 0.75), ("M16", 0.92)]:
        d.edge(src, "M14", "", exit=(1, 0.5), entry=(0, ey))
    d.edge("M14", "M15", "", exit=(1, 0.5), entry=(0, 0.5))
    d.note("n1", "M04 and M05 may overlap: M05's Cedar compiler needs only M03; its stateful rules need M04's state API."
                 "<br>Interactive: M00, M01, M06, M09, M10, M13, M14, M16 (owner present). Unattended code-and-test: the rest."
                 "<br>M00 is done (green). M16 (multi-repository changes, D-19) needs M10 and M13; M14 needs M16.",
           30, 630, 900, 90)
    return d


def main() -> None:
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for build in (a01_system_context, a02_containers, a03_node_run, a04_policy_decision, a05_milestone_dag):
        dia = build()
        dia.save(os.path.join(out, dia.name + ".drawio"))
        print(dia.name)


if __name__ == "__main__":
    main()
