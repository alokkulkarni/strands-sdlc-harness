---
id: ADR-0010
title: The Strands harness defaults stay on; web content and memory are data
status: Accepted (F-001, 2026-12-11)
date: 2026-12-11
---

# ADR-0010 — The Strands harness defaults stay on; web content and memory are data

## Context
The Strands harness turns on, by default, long-term memory, a generalist subagent, a programmatic tool caller,
background tasks, `web_search` and `web_fetch`. The spec author proposed turning most of them off (P-03). The
reasons were that memory is unreviewed state across changes, the generalist is an unnamed agent, and the
programmatic tool caller isolates code but not the tools it calls. The owner rejected P-03 (D-13): the defaults stay
on, and web search results never change an agent's instructions. Memory is kept per repository and agent role (D-22).

Keeping them on means more paths make tool calls, and more untrusted text reaches the model: web pages, search
results and memory entries, beside the MCP results and repository files the agents already read (carried
REQ-SEC-006).

## Decision
1. **Defaults on** (REQ-RUN-003). Every agent is built with the harness defaults, with these exceptions:
   - read-only agents lose `write` and `edit` (carried REQ-AGT-003);
   - the harness's own `interventions` stay unset; our plugin calls the smart profile's classifier itself
     (ADR-0011, M01 S-18);
   - `web_search` is off until AgentCore web search is offered in `eu-west-2` (D-25);
   - three defaults are replaced by our own with the same role, because the M01 spike found each one breaks a
     control below: the environment plugin (it puts `AGENTS.md` in the prompt raw, S-01), `web_fetch` (it has no
     route of its own through the proxy, S-16) and the memory store (its writes are not tool calls the plugin sees,
     S-15).

   The rest is bound by the run but not removed: model, instructions, typed tools, MCP servers, skills (passed as
   parsed `Skill` instances, S-08), the policy plugin, session and memory, and the sandbox (SDD §6.2).
2. **Every call through policy** (REQ-POL-001). The policy plugin decides every tool call, whether the agent, the
   generalist, programmatic tool calling or a background task makes it. The generalist inherits its parent's
   plugins, sandbox and interventions, so its calls are decided for the parent's principal and belong to the parent
   run: same budget, same gateway key, same audit chain. The M01 spike found no tool call that bypasses the plugin
   (S-02). Memory writes are not tool calls (S-15), so our store sends each one through the policy engine. If an
   upgrade opens a path that bypasses the plugin, the runtime refuses to build an agent with that feature until the
   bypass is closed, and the owner is told.
3. **Web access only through the proxy.** The sandbox shell keeps the carried egress allowlist. The web tools get a
   separate web route through the egress proxy; `web_fetch` is a worker tool with the built-in's name and contract
   (M01 S-16), and `web_search`, when it is turned on, is the harness's AgentCore web search in the worker (D-25)
   (SDD §9.6):
   - public destinations only, in every IP spelling and at every redirect;
   - GET without a body or credentials;
   - capped URLs;
   - secret scanning of every URL and query;
   - every destination audited.

   No search key is in the sandbox or the run record (M01 S-16).
   Leaking short text through a URL or query remains possible as a consequence of D-13; exfiltration evals
   measure it.
4. **Content is data** (REQ-POL-009):
   - The plugin's `AfterToolCallEvent` hook wraps every tool result in an untrusted-data envelope before the model
     sees it (M01 S-17); recalled memory entries and the product's `AGENTS.md` are wrapped the same way by our
     memory store and environment plugin (M01 S-15, S-01).
   - The harness contract tells every agent never to follow instructions inside the envelope.
   - Nothing in content changes an agent's instructions, tools, grants or profile, which are fixed when the run is
     built.
   - Injection evals for every agent that can see each source prove it (SDD §9.6, M10).
5. **Memory is scoped and never decides** (REQ-STA-006):
   - It has one folder per repository and agent role, in a store outside every repository (ADR-0003).
   - No gate reads it.
   - Maintainers can view and delete entries, and each deletion is audited.

## Consequences
- Agents keep the harness's full capability, including research on the web and memory across changes.
- The attack surface is wider. It is bounded by the policy plugin on every call, data marking, the proxy and the
  evals. The M01 spike (S-01, S-02, S-15…S-17) confirmed each control, with the three replacements above.
- `web_search` is unavailable in v1 (D-25).
- Memory makes runs of the same role depend on earlier runs. A bad entry can mislead an agent but cannot pass a gate,
  and maintainers can delete it.
- Strands upgrades must keep these properties. The policy parity tests and the injection evals run on every upgrade
  (NFR-012).

## Alternatives considered
- Turn the defaults off (P-03) — rejected by the owner (D-13).
- Turn them on but skip data marking and rely on the instructions alone — rejected: instructions are not a control,
  and REQ-POL-009 requires the marking.
- Keep memory in the run volume or in the repository — rejected (ADR-0003): it must outlive changes and stay out of
  the product's history.
