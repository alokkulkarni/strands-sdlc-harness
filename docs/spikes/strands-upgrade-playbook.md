---
title: Strands upgrade playbook (S-10)
status: Draft — from the M01 spike; M06 moves it next to `sdlc_runtime`
---

# Upgrading Strands

Strands versions are pinned exactly (CLAUDE.md rule 14), and an upgrade needs the owner's approval first
("Ask before … upgrading Strands"). This playbook is what the upgrade PR does. One package per PR:
`strands-harness`, then `strands-agents`, never both at once.

## 1. Read the change

```bash
d=$(mktemp -d); cd "$d"
pip download --no-deps -d old strands-harness==<current>   # likewise strands-agents
pip download --no-deps -d new strands-harness==<target>
mkdir o n && (cd o && unzip -q ../old/*.whl) && (cd n && unzip -q ../new/*.whl)
diff -rq o n; diff -ru o n | less
```

Also compare `requires_dist` (PyPI JSON): a moved dependency range can matter more than the code. Example:
`strands-harness` 0.7.0 moved `pydantic-monty` (the interpreter behind programmatic tool calling) from
`0.0.23` to `>=1.4.0` and renamed one of its limits.

## 2. Check every place we depend on Strands

A change in any of these needs a look even when the tests pass.

| Touch point | Where we rely on it | Test that guards it |
|-------------|---------------------|---------------------|
| `create_harness(…)` passes `sandbox`, `plugins`, `builtin_plugins`, session manager and tools through | runtime builder | S-01 |
| The exact set of default tools and built-in plugins | REQ-RUN-003; every default must pass the policy plugin | S-01 (exact match), S-02 |
| `BeforeToolCallEvent.cancel_tool` for every tool kind and caller (generalist, programmatic tool calling, background tasks) | policy plugin | S-02 |
| `AfterToolCallEvent.result` can be rewritten for every tool kind and caller | untrusted-data envelope | S-17 |
| Interrupts and `SnapshotSessionManager` resume in a new process | people in the loop | S-03 |
| `AfterInvocationEvent.resume` | stop rules | S-04 |
| `agent.cancel(cancel_background_tasks=True)`; the event loop's cancel path | worker pause and stop | S-02, S-06 |
| `LiteLLMModel` spreads `client_args` into every `acompletion` call (our `GatewayModel` makes `client_args` a property to build headers per call) | per-call tags and `traceparent` | S-05 |
| LiteLLM's success logging passes the request's headers (`additional_args.headers`) and the gateway's response headers (`_hidden_params.additional_headers`) to a registered `CustomLogger`, after `AfterModelCallEvent` (LiteLLM, not Strands; it moves with `strands-agents[litellm]`) | served model per call (`GatewayModel.served`) | S-19 (`test_s05_s14_gateway.py`, `test_real_models.py`) |
| The model-invoke span is current when the model is called | `traceparent` | S-05 |
| `MemoryManager`, `ModelExtractor`, `MemoryEntry`; recall injected as a `<memory>` block | guarded memory store | S-15 |
| `Skill.from_content`; the `skills` tool result | skills from the worker | S-08 |
| `DockerSandbox` (`docker exec` per call) | run sandbox | S-06 |
| `SshSandbox`'s `_ssh_args` and `execute_*` signatures, and the private `_stream_process(…, input=…)` that `PinnedSshSandbox` sends commands, code and file content through (D-101: strict pin, `-F none`, nothing on the command line) | build host sandbox | `backend/sdlc_runtime/tests/test_ssh_sandbox.py`, `test_ssh_sandbox_docker.py` (`-m docker`) |
| The vended HITL classifier's prompt and its "flag only" behaviour | smart profile step 4 | S-18 |
| `programmatic_tool_caller` limits (time, memory, suspensions) | runaway guest code | not yet tested: add a probe before relying on the limits |
| `stream_async` events | SSE relay | S-09 |

## 3. Run the gates

1. The offline suite: `uv run pytest` (with the gateway up: `spikes/gateway/up.sh`).
2. The real-model suite: `M01_GATEWAY_REAL=1` (and `M01_ANTHROPIC=1`), once.
3. The evals for every agent (from M10).

A failing test is never weakened to get green (CLAUDE.md rule 10): fix our code, or stop and report.

## 4. Record

The PR lists the versions, the touch points the diff reaches, the gate results and any behaviour change.

## Measured in M01 (2026-12-11)

| Change | Code diff | Offline suite (185 tests) |
|--------|-----------|---------------------------|
| `strands-harness` 0.6.0 → 0.7.0 (with `strands-agents` 1.69.0) | 3 files: model tables for new Bedrock families, and the `pydantic-monty` 1.x limit name (`max_duration_secs` → `max_feed_duration_secs`) | Same result on both: 185 passed, 1 skipped, 1 expected failure |
| `strands-agents` 1.67.0 → 1.69.0 (with `strands-harness` 0.7.0) | About 2,270 changed lines: model providers, the context manager, the event loop's retry and cancel path (a cancel during a model retry now stops with `cancelled`), a new intervention package; nothing in the modules we import directly; the HITL classifier is unchanged | Same result on both |

The upgrade cost for these minor releases was the diff review and two suite runs (about 2 minutes offline,
2 minutes with real models). Making S-01's defaults check exact found a default plugin the list had missed
(`_ModelPlugin`, added by `Agent` itself), which is the kind of drift the exact check is there to catch.
