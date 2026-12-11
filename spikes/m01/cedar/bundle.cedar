// S-07 representative policy bundle (M01 spike). NOT the M05 compiler's output.
//
// Derived from sdlc-harness 21adf8c: definitions/agents/*/*.md (28 agents: tools, bashAllow, mcp,
// mcpOptional, readOnly), governance/mcp-access.yaml (27 grants), governance/mcp-registry.yaml
// (risk classes), definitions/profiles/{lite,regulated}.yaml, the hooks in definitions/hooks/hooks.yaml
// that SDD §9.2 makes static, and docs/sdd/command-map.md (this repo). Shapes follow SDD §9.2:
//   principal Agent::"<plugin>/<agent>" {squad, role, profile, readOnly}; action Action::"<tool>" or
//   Action::"mcp:<server>:<tool>"; context {command, sandbox, paths, pathRoots, pathAncestors, pathSegments,
//   branch, risk, environment, destination, mcpReviewExpired, modelReviewExpired, run, change, node, arguments}.
// schema.json types every context attribute except `arguments`: cedarpy 4.12.2 rejects an open record
// (`additionalAttributes`), so no policy reads `arguments` and a request validated against the schema omits it.
// The adapter normalises paths (Cedar has no `like` over a set and no string concatenation), so path
// rules read pathRoots / pathAncestors / pathSegments, not the raw paths.
//
// Rule count: 480 policies. Carried source items: 162 agent `tools` entries,
// 243 `bashAllow` entries, 47 (agent x mcp-access grant) matches, plus the
// deny patterns of deny-default-branch, bash-allowlist, deny-direct-merge, deny-agent-approval,
// checkout-scope and mcp-allowlist. Each carried grant becomes one policy (Read/Grep/Glob fold into `read`;
// Bash becomes per-command grants; typed-tool commands become one grant per tool), each deny pattern one
// forbid. Families: {"tool-grant": 81, "shell-grant": 136, "typed-grant": 130, "mcp-grant": 46, "defaults": 1, "forbid-shell-git": 28, "forbid-shell-prog": 4, "forbid-shell-sdlc": 37, "forbid-path": 5, "forbid-readonly": 1, "forbid-mcp": 9, "profile": 2}.
// Not compiled: 7 withdrawn commands, 5 delivery-sandbox commands (docker), and the
// stateful rules of SDD §9.3 (spec-integrity, deny-secrets content, cost-guard, branch rules, stop rules),
// which run in Python after Cedar.
// Profile rules: regulated blocks MCP calls past their review date (mcpReviewDates/modelReviewDates:
// blocking); lite and smart are advisory, and smart otherwise equals lite (D-20), so it has no Cedar rule.

@id("grant/sdlc-backend/dotnet-engineer/tool/read")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"read", resource);

@id("grant/sdlc-backend/dotnet-engineer/tool/edit")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"edit", resource);

@id("grant/sdlc-backend/dotnet-engineer/tool/write")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"write", resource);

@id("grant/sdlc-backend/dotnet-engineer/tool/subagent")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-backend/dotnet-engineer/shell/dotnet")
@grant("shell") @agent("sdlc-backend/dotnet-engineer") @command("dotnet ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dotnet" || context.command like "dotnet *") };

@id("grant/sdlc-backend/dotnet-engineer/shell/git")
@grant("shell") @agent("sdlc-backend/dotnet-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-backend/dotnet-engineer/typed/commit")
@grant("typed") @agent("sdlc-backend/dotnet-engineer") @tool("commit")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"commit", resource);

@id("grant/sdlc-backend/dotnet-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-backend/dotnet-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-backend/dotnet-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-backend/dotnet-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-backend/dotnet-engineer/typed/push")
@grant("typed") @agent("sdlc-backend/dotnet-engineer") @tool("push")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action == Action::"push", resource);

@id("grant/sdlc-backend/dotnet-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-backend/dotnet-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-backend/dotnet-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-backend/java-engineer/tool/read")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"read", resource);

@id("grant/sdlc-backend/java-engineer/tool/edit")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"edit", resource);

@id("grant/sdlc-backend/java-engineer/tool/write")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"write", resource);

@id("grant/sdlc-backend/java-engineer/tool/subagent")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-backend/java-engineer/shell/./mvnw")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("./mvnw ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./mvnw" || context.command like "./mvnw *") };

@id("grant/sdlc-backend/java-engineer/shell/mvn")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("mvn ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "mvn" || context.command like "mvn *") };

@id("grant/sdlc-backend/java-engineer/shell/./gradlew")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("./gradlew ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew" || context.command like "./gradlew *") };

@id("grant/sdlc-backend/java-engineer/shell/gradle")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("gradle ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle" || context.command like "gradle *") };

@id("grant/sdlc-backend/java-engineer/shell/java")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("java ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "java" || context.command like "java *") };

@id("grant/sdlc-backend/java-engineer/shell/git")
@grant("shell") @agent("sdlc-backend/java-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-backend/java-engineer/typed/commit")
@grant("typed") @agent("sdlc-backend/java-engineer") @tool("commit")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"commit", resource);

@id("grant/sdlc-backend/java-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-backend/java-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-backend/java-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-backend/java-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-backend/java-engineer/typed/push")
@grant("typed") @agent("sdlc-backend/java-engineer") @tool("push")
permit(principal == Agent::"sdlc-backend/java-engineer", action == Action::"push", resource);

@id("grant/sdlc-backend/java-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-backend/java-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-backend/java-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/critic/tool/read")
permit(principal == Agent::"sdlc-core/critic", action == Action::"read", resource);

@id("grant/sdlc-core/critic/shell/git diff")
@grant("shell") @agent("sdlc-core/critic") @command("git diff") @sandbox("run")
permit(principal == Agent::"sdlc-core/critic", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git diff" || context.command like "git diff *") };

@id("grant/sdlc-core/critic/shell/git log")
@grant("shell") @agent("sdlc-core/critic") @command("git log") @sandbox("run")
permit(principal == Agent::"sdlc-core/critic", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git log" || context.command like "git log *") };

@id("grant/sdlc-core/critic/shell/git show")
@grant("shell") @agent("sdlc-core/critic") @command("git show") @sandbox("run")
permit(principal == Agent::"sdlc-core/critic", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git show" || context.command like "git show *") };

@id("grant/sdlc-core/critic/shell/sdlc docs diagram export --check")
@grant("shell") @agent("sdlc-core/critic") @command("sdlc docs diagram export --check") @sandbox("run")
permit(principal == Agent::"sdlc-core/critic", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs diagram export --check" || context.command like "sdlc docs diagram export --check *") };

@id("grant/sdlc-core/critic/typed/record_gate")
@grant("typed") @agent("sdlc-core/critic") @tool("record_gate")
permit(principal == Agent::"sdlc-core/critic", action == Action::"record_gate", resource);

@id("grant/sdlc-core/critic/typed/record_verdict")
@grant("typed") @agent("sdlc-core/critic") @tool("record_verdict")
permit(principal == Agent::"sdlc-core/critic", action == Action::"record_verdict", resource);

@id("grant/sdlc-core/critic/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-core/critic") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-core/critic", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/orchestrator/tool/read")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"read", resource);

@id("grant/sdlc-core/orchestrator/tool/write")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"write", resource);

@id("grant/sdlc-core/orchestrator/tool/subagent")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"subagent", resource);

@id("grant/sdlc-core/orchestrator/shell/sdlc conformance verify")
@grant("shell") @agent("sdlc-core/orchestrator") @command("sdlc conformance verify") @sandbox("run")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc conformance verify" || context.command like "sdlc conformance verify *") };

@id("grant/sdlc-core/orchestrator/shell/sdlc docs diagram export --check")
@grant("shell") @agent("sdlc-core/orchestrator") @command("sdlc docs diagram export --check") @sandbox("run")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs diagram export --check" || context.command like "sdlc docs diagram export --check *") };

@id("grant/sdlc-core/orchestrator/shell/git")
@grant("shell") @agent("sdlc-core/orchestrator") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-core/orchestrator/typed/chain_stamp")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("chain_stamp")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"chain_stamp", resource);

@id("grant/sdlc-core/orchestrator/typed/ci_status")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("ci_status")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"ci_status", resource);

@id("grant/sdlc-core/orchestrator/typed/commit")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("commit")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"commit", resource);

@id("grant/sdlc-core/orchestrator/typed/dispatch_node")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("dispatch_node")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"dispatch_node", resource);

@id("grant/sdlc-core/orchestrator/typed/docs_render")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("docs_render")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"docs_render", resource);

@id("grant/sdlc-core/orchestrator/typed/evidence_attach")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("evidence_attach")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"evidence_attach", resource);

@id("grant/sdlc-core/orchestrator/typed/evidence_build")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("evidence_build")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"evidence_build", resource);

@id("grant/sdlc-core/orchestrator/typed/feature_overlaps")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("feature_overlaps")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"feature_overlaps", resource);

@id("grant/sdlc-core/orchestrator/typed/feature_start")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("feature_start")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"feature_start", resource);

@id("grant/sdlc-core/orchestrator/typed/feature_status")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("feature_status")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"feature_status", resource);

@id("grant/sdlc-core/orchestrator/typed/feature_sync")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("feature_sync")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"feature_sync", resource);

@id("grant/sdlc-core/orchestrator/typed/freeze")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("freeze")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"freeze", resource);

@id("grant/sdlc-core/orchestrator/typed/gate_verify")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("gate_verify")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"gate_verify", resource);

@id("grant/sdlc-core/orchestrator/typed/issue_comment")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("issue_comment")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"issue_comment", resource);

@id("grant/sdlc-core/orchestrator/typed/issue_create")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("issue_create")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"issue_create", resource);

@id("grant/sdlc-core/orchestrator/typed/issue_view")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("issue_view")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"issue_view", resource);

@id("grant/sdlc-core/orchestrator/typed/merge_request")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("merge_request")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"merge_request", resource);

@id("grant/sdlc-core/orchestrator/typed/node_complete")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("node_complete")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"node_complete", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_create")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_create")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_create", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_extend")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_extend")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_extend", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_md")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_md")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_md", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_next")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_next")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_next", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_reopen")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_reopen")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_reopen", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_status")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_status")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_status", resource);

@id("grant/sdlc-core/orchestrator/typed/plan_validate")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("plan_validate")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"plan_validate", resource);

@id("grant/sdlc-core/orchestrator/typed/pr_comment")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("pr_comment")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"pr_comment", resource);

@id("grant/sdlc-core/orchestrator/typed/pr_edit")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("pr_edit")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"pr_edit", resource);

@id("grant/sdlc-core/orchestrator/typed/pr_open")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("pr_open")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"pr_open", resource);

@id("grant/sdlc-core/orchestrator/typed/pr_ready")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("pr_ready")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"pr_ready", resource);

@id("grant/sdlc-core/orchestrator/typed/pr_status")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("pr_status")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"pr_status", resource);

@id("grant/sdlc-core/orchestrator/typed/push")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("push")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"push", resource);

@id("grant/sdlc-core/orchestrator/typed/record_gate")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("record_gate")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"record_gate", resource);

@id("grant/sdlc-core/orchestrator/typed/record_verdict")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("record_verdict")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"record_verdict", resource);

@id("grant/sdlc-core/orchestrator/typed/rules_register")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("rules_register")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"rules_register", resource);

@id("grant/sdlc-core/orchestrator/typed/squad_status")
@grant("typed") @agent("sdlc-core/orchestrator") @tool("squad_status")
permit(principal == Agent::"sdlc-core/orchestrator", action == Action::"squad_status", resource);

@id("grant/sdlc-core/orchestrator/mcp/github/none")
@grant("mcp") @agent("sdlc-core/orchestrator") @server("github") @environments("none")
permit(principal == Agent::"sdlc-core/orchestrator", action in [Action::"mcp:github:add_issue_comment", Action::"mcp:github:create_issue", Action::"mcp:github:create_pull_request", Action::"mcp:github:get_file_contents", Action::"mcp:github:get_issue", Action::"mcp:github:get_pull_request", Action::"mcp:github:search_issues"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/orchestrator/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-core/orchestrator") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-core/orchestrator", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/orchestrator/mcp/atlassian/none")
@grant("mcp") @agent("sdlc-core/orchestrator") @server("atlassian") @environments("none")
permit(principal == Agent::"sdlc-core/orchestrator", action in [Action::"mcp:atlassian:addCommentToJiraIssue", Action::"mcp:atlassian:getJiraIssue", Action::"mcp:atlassian:getTransitionsForJiraIssue", Action::"mcp:atlassian:searchJiraIssuesUsingJql", Action::"mcp:atlassian:transitionJiraIssue"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/requirements-analyst/tool/read")
permit(principal == Agent::"sdlc-core/requirements-analyst", action == Action::"read", resource);

@id("grant/sdlc-core/requirements-analyst/tool/write")
permit(principal == Agent::"sdlc-core/requirements-analyst", action == Action::"write", resource);

@id("grant/sdlc-core/requirements-analyst/tool/web_fetch")
permit(principal == Agent::"sdlc-core/requirements-analyst", action == Action::"web_fetch", resource);

@id("grant/sdlc-core/requirements-analyst/mcp/atlassian/none")
@grant("mcp") @agent("sdlc-core/requirements-analyst") @server("atlassian") @environments("none")
permit(principal == Agent::"sdlc-core/requirements-analyst", action in [Action::"mcp:atlassian:getConfluencePage", Action::"mcp:atlassian:getJiraIssue", Action::"mcp:atlassian:searchConfluenceUsingCql", Action::"mcp:atlassian:searchJiraIssuesUsingJql"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/security-reviewer/tool/read")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"read", resource);

@id("grant/sdlc-core/security-reviewer/shell/semgrep")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("semgrep ") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "semgrep" || context.command like "semgrep *") };

@id("grant/sdlc-core/security-reviewer/shell/gitleaks")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("gitleaks ") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gitleaks" || context.command like "gitleaks *") };

@id("grant/sdlc-core/security-reviewer/shell/syft")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("syft ") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "syft" || context.command like "syft *") };

@id("grant/sdlc-core/security-reviewer/shell/grype")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("grype ") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "grype" || context.command like "grype *") };

@id("grant/sdlc-core/security-reviewer/shell/trivy")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("trivy ") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "trivy" || context.command like "trivy *") };

@id("grant/sdlc-core/security-reviewer/shell/git diff")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("git diff") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git diff" || context.command like "git diff *") };

@id("grant/sdlc-core/security-reviewer/shell/git log")
@grant("shell") @agent("sdlc-core/security-reviewer") @command("git log") @sandbox("run")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git log" || context.command like "git log *") };

@id("grant/sdlc-core/security-reviewer/typed/delivery_verify")
@grant("typed") @agent("sdlc-core/security-reviewer") @tool("delivery_verify")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"delivery_verify", resource);

@id("grant/sdlc-core/security-reviewer/typed/evidence_attach")
@grant("typed") @agent("sdlc-core/security-reviewer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-core/security-reviewer/typed/gate_verify")
@grant("typed") @agent("sdlc-core/security-reviewer") @tool("gate_verify")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"gate_verify", resource);

@id("grant/sdlc-core/security-reviewer/typed/record_gate")
@grant("typed") @agent("sdlc-core/security-reviewer") @tool("record_gate")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"record_gate", resource);

@id("grant/sdlc-core/security-reviewer/typed/record_verdict")
@grant("typed") @agent("sdlc-core/security-reviewer") @tool("record_verdict")
permit(principal == Agent::"sdlc-core/security-reviewer", action == Action::"record_verdict", resource);

@id("grant/sdlc-core/security-reviewer/mcp/snyk/none")
@grant("mcp") @agent("sdlc-core/security-reviewer") @server("snyk") @environments("none")
permit(principal == Agent::"sdlc-core/security-reviewer", action in [Action::"mcp:snyk:snyk_code_scan", Action::"mcp:snyk:snyk_container_scan", Action::"mcp:snyk:snyk_iac_scan", Action::"mcp:snyk:snyk_sbom_scan", Action::"mcp:snyk:snyk_sca_scan"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/spec-author/tool/read")
permit(principal == Agent::"sdlc-core/spec-author", action == Action::"read", resource);

@id("grant/sdlc-core/spec-author/tool/write")
permit(principal == Agent::"sdlc-core/spec-author", action == Action::"write", resource);

@id("grant/sdlc-core/spec-author/tool/edit")
permit(principal == Agent::"sdlc-core/spec-author", action == Action::"edit", resource);

@id("grant/sdlc-core/spec-author/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-core/spec-author") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-core/spec-author", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/validator/tool/read")
permit(principal == Agent::"sdlc-core/validator", action == Action::"read", resource);

@id("grant/sdlc-core/validator/shell/sdlc conformance verify")
@grant("shell") @agent("sdlc-core/validator") @command("sdlc conformance verify") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc conformance verify" || context.command like "sdlc conformance verify *") };

@id("grant/sdlc-core/validator/shell/sdlc re cite")
@grant("shell") @agent("sdlc-core/validator") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-core/validator/shell/sdlc re citations")
@grant("shell") @agent("sdlc-core/validator") @command("sdlc re citations") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re citations" || context.command like "sdlc re citations *") };

@id("grant/sdlc-core/validator/shell/git diff")
@grant("shell") @agent("sdlc-core/validator") @command("git diff") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git diff" || context.command like "git diff *") };

@id("grant/sdlc-core/validator/shell/git log")
@grant("shell") @agent("sdlc-core/validator") @command("git log") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git log" || context.command like "git log *") };

@id("grant/sdlc-core/validator/shell/git show")
@grant("shell") @agent("sdlc-core/validator") @command("git show") @sandbox("run")
permit(principal == Agent::"sdlc-core/validator", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git show" || context.command like "git show *") };

@id("grant/sdlc-core/validator/typed/conformance_build")
@grant("typed") @agent("sdlc-core/validator") @tool("conformance_build")
permit(principal == Agent::"sdlc-core/validator", action == Action::"conformance_build", resource);

@id("grant/sdlc-core/validator/typed/gate_verify")
@grant("typed") @agent("sdlc-core/validator") @tool("gate_verify")
permit(principal == Agent::"sdlc-core/validator", action == Action::"gate_verify", resource);

@id("grant/sdlc-core/validator/typed/record_gate")
@grant("typed") @agent("sdlc-core/validator") @tool("record_gate")
permit(principal == Agent::"sdlc-core/validator", action == Action::"record_gate", resource);

@id("grant/sdlc-core/validator/typed/record_verdict")
@grant("typed") @agent("sdlc-core/validator") @tool("record_verdict")
permit(principal == Agent::"sdlc-core/validator", action == Action::"record_verdict", resource);

@id("grant/sdlc-core/validator/typed/trace_build")
@grant("typed") @agent("sdlc-core/validator") @tool("trace_build")
permit(principal == Agent::"sdlc-core/validator", action == Action::"trace_build", resource);

@id("grant/sdlc-core/validator/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-core/validator") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-core/validator", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-core/validator/mcp/atlassian/none")
@grant("mcp") @agent("sdlc-core/validator") @server("atlassian") @environments("none")
permit(principal == Agent::"sdlc-core/validator", action in [Action::"mcp:atlassian:getJiraIssue"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-design/drawio-architect/tool/read")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"read", resource);

@id("grant/sdlc-design/drawio-architect/tool/write")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"write", resource);

@id("grant/sdlc-design/drawio-architect/tool/edit")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"edit", resource);

@id("grant/sdlc-design/drawio-architect/shell/sdlc docs diagram")
@grant("shell") @agent("sdlc-design/drawio-architect") @command("sdlc docs diagram") @sandbox("run")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs diagram" || context.command like "sdlc docs diagram *") };

@id("grant/sdlc-design/drawio-architect/shell/drawio")
@grant("shell") @agent("sdlc-design/drawio-architect") @command("drawio ") @sandbox("run")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "drawio" || context.command like "drawio *") };

@id("grant/sdlc-design/drawio-architect/shell/xvfb-run")
@grant("shell") @agent("sdlc-design/drawio-architect") @command("xvfb-run ") @sandbox("run")
permit(principal == Agent::"sdlc-design/drawio-architect", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "xvfb-run" || context.command like "xvfb-run *") };

@id("grant/sdlc-design/drawio-architect/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-design/drawio-architect") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-design/drawio-architect", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-design/ux-designer/tool/read")
permit(principal == Agent::"sdlc-design/ux-designer", action == Action::"read", resource);

@id("grant/sdlc-design/ux-designer/tool/write")
permit(principal == Agent::"sdlc-design/ux-designer", action == Action::"write", resource);

@id("grant/sdlc-design/ux-designer/tool/edit")
permit(principal == Agent::"sdlc-design/ux-designer", action == Action::"edit", resource);

@id("grant/sdlc-design/ux-designer/mcp/figma/none")
@grant("mcp") @agent("sdlc-design/ux-designer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-design/ux-designer", action in [Action::"mcp:figma:add_code_connect_map", Action::"mcp:figma:create_frame", Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_metadata", Action::"mcp:figma:get_screenshot", Action::"mcp:figma:get_variable_defs", Action::"mcp:figma:set_variables"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-docs/okf-documenter/tool/read")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"read", resource);

@id("grant/sdlc-docs/okf-documenter/tool/edit")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"edit", resource);

@id("grant/sdlc-docs/okf-documenter/tool/write")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"write", resource);

@id("grant/sdlc-docs/okf-documenter/shell/sdlc docs")
@grant("shell") @agent("sdlc-docs/okf-documenter") @command("sdlc docs ") @sandbox("run")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs" || context.command like "sdlc docs *") };

@id("grant/sdlc-docs/okf-documenter/shell/sdlc re cite")
@grant("shell") @agent("sdlc-docs/okf-documenter") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-docs/okf-documenter/shell/sdlc re coverage")
@grant("shell") @agent("sdlc-docs/okf-documenter") @command("sdlc re coverage") @sandbox("run")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re coverage" || context.command like "sdlc re coverage *") };

@id("grant/sdlc-docs/okf-documenter/shell/git")
@grant("shell") @agent("sdlc-docs/okf-documenter") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-docs/okf-documenter/typed/commit")
@grant("typed") @agent("sdlc-docs/okf-documenter") @tool("commit")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"commit", resource);

@id("grant/sdlc-docs/okf-documenter/typed/push")
@grant("typed") @agent("sdlc-docs/okf-documenter") @tool("push")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"push", resource);

@id("grant/sdlc-docs/okf-documenter/typed/record_gate")
@grant("typed") @agent("sdlc-docs/okf-documenter") @tool("record_gate")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"record_gate", resource);

@id("grant/sdlc-docs/okf-documenter/typed/record_verdict")
@grant("typed") @agent("sdlc-docs/okf-documenter") @tool("record_verdict")
permit(principal == Agent::"sdlc-docs/okf-documenter", action == Action::"record_verdict", resource);

@id("grant/sdlc-docs/okf-documenter/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-docs/okf-documenter") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-docs/okf-documenter", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-docs/okf-documenter/mcp/model-tasks/none")
@grant("mcp") @agent("sdlc-docs/okf-documenter") @server("model-tasks") @environments("none")
permit(principal == Agent::"sdlc-docs/okf-documenter", action in [Action::"mcp:model-tasks:classify", Action::"mcp:model-tasks:compare", Action::"mcp:model-tasks:extract_structured", Action::"mcp:model-tasks:summarise"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/flutter-engineer/tool/read")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"read", resource);

@id("grant/sdlc-mobile/flutter-engineer/tool/edit")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"edit", resource);

@id("grant/sdlc-mobile/flutter-engineer/tool/write")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"write", resource);

@id("grant/sdlc-mobile/flutter-engineer/tool/subagent")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-mobile/flutter-engineer/shell/flutter")
@grant("shell") @agent("sdlc-mobile/flutter-engineer") @command("flutter ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "flutter" || context.command like "flutter *") };

@id("grant/sdlc-mobile/flutter-engineer/shell/dart")
@grant("shell") @agent("sdlc-mobile/flutter-engineer") @command("dart ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dart" || context.command like "dart *") };

@id("grant/sdlc-mobile/flutter-engineer/shell/maestro")
@grant("shell") @agent("sdlc-mobile/flutter-engineer") @command("maestro ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "maestro" || context.command like "maestro *") };

@id("grant/sdlc-mobile/flutter-engineer/shell/git")
@grant("shell") @agent("sdlc-mobile/flutter-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-mobile/flutter-engineer/typed/commit")
@grant("typed") @agent("sdlc-mobile/flutter-engineer") @tool("commit")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"commit", resource);

@id("grant/sdlc-mobile/flutter-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-mobile/flutter-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-mobile/flutter-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-mobile/flutter-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-mobile/flutter-engineer/typed/push")
@grant("typed") @agent("sdlc-mobile/flutter-engineer") @tool("push")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action == Action::"push", resource);

@id("grant/sdlc-mobile/flutter-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-mobile/flutter-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/flutter-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-mobile/flutter-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-mobile/flutter-engineer", action in [Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_variable_defs"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/kotlin-engineer/tool/read")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"read", resource);

@id("grant/sdlc-mobile/kotlin-engineer/tool/edit")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"edit", resource);

@id("grant/sdlc-mobile/kotlin-engineer/tool/write")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"write", resource);

@id("grant/sdlc-mobile/kotlin-engineer/tool/subagent")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-mobile/kotlin-engineer/shell/./gradlew")
@grant("shell") @agent("sdlc-mobile/kotlin-engineer") @command("./gradlew ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew" || context.command like "./gradlew *") };

@id("grant/sdlc-mobile/kotlin-engineer/shell/gradle")
@grant("shell") @agent("sdlc-mobile/kotlin-engineer") @command("gradle ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle" || context.command like "gradle *") };

@id("grant/sdlc-mobile/kotlin-engineer/shell/adb")
@grant("shell") @agent("sdlc-mobile/kotlin-engineer") @command("adb ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "adb" || context.command like "adb *") };

@id("grant/sdlc-mobile/kotlin-engineer/shell/git")
@grant("shell") @agent("sdlc-mobile/kotlin-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-mobile/kotlin-engineer/typed/commit")
@grant("typed") @agent("sdlc-mobile/kotlin-engineer") @tool("commit")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"commit", resource);

@id("grant/sdlc-mobile/kotlin-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-mobile/kotlin-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-mobile/kotlin-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-mobile/kotlin-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-mobile/kotlin-engineer/typed/push")
@grant("typed") @agent("sdlc-mobile/kotlin-engineer") @tool("push")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action == Action::"push", resource);

@id("grant/sdlc-mobile/kotlin-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-mobile/kotlin-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/kotlin-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-mobile/kotlin-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-mobile/kotlin-engineer", action in [Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_variable_defs"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/react-native-engineer/tool/read")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"read", resource);

@id("grant/sdlc-mobile/react-native-engineer/tool/edit")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"edit", resource);

@id("grant/sdlc-mobile/react-native-engineer/tool/write")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"write", resource);

@id("grant/sdlc-mobile/react-native-engineer/tool/subagent")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-mobile/react-native-engineer/shell/pnpm")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("pnpm ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "pnpm" || context.command like "pnpm *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/npm")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("npm ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm" || context.command like "npm *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/npx")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/node")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("node ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "node" || context.command like "node *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/./gradlew")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("./gradlew ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew" || context.command like "./gradlew *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/xcodebuild")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("xcodebuild ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcodebuild" || context.command like "xcodebuild *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/pod")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("pod ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "pod" || context.command like "pod *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/maestro")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("maestro ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "maestro" || context.command like "maestro *") };

@id("grant/sdlc-mobile/react-native-engineer/shell/git")
@grant("shell") @agent("sdlc-mobile/react-native-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-mobile/react-native-engineer/typed/commit")
@grant("typed") @agent("sdlc-mobile/react-native-engineer") @tool("commit")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"commit", resource);

@id("grant/sdlc-mobile/react-native-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-mobile/react-native-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-mobile/react-native-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-mobile/react-native-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-mobile/react-native-engineer/typed/push")
@grant("typed") @agent("sdlc-mobile/react-native-engineer") @tool("push")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action == Action::"push", resource);

@id("grant/sdlc-mobile/react-native-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-mobile/react-native-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/react-native-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-mobile/react-native-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-mobile/react-native-engineer", action in [Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_variable_defs"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/swift-engineer/tool/read")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"read", resource);

@id("grant/sdlc-mobile/swift-engineer/tool/edit")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"edit", resource);

@id("grant/sdlc-mobile/swift-engineer/tool/write")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"write", resource);

@id("grant/sdlc-mobile/swift-engineer/tool/subagent")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-mobile/swift-engineer/shell/xcodebuild")
@grant("shell") @agent("sdlc-mobile/swift-engineer") @command("xcodebuild ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcodebuild" || context.command like "xcodebuild *") };

@id("grant/sdlc-mobile/swift-engineer/shell/xcrun")
@grant("shell") @agent("sdlc-mobile/swift-engineer") @command("xcrun ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcrun" || context.command like "xcrun *") };

@id("grant/sdlc-mobile/swift-engineer/shell/swift")
@grant("shell") @agent("sdlc-mobile/swift-engineer") @command("swift ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "swift" || context.command like "swift *") };

@id("grant/sdlc-mobile/swift-engineer/shell/git")
@grant("shell") @agent("sdlc-mobile/swift-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-mobile/swift-engineer/typed/commit")
@grant("typed") @agent("sdlc-mobile/swift-engineer") @tool("commit")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"commit", resource);

@id("grant/sdlc-mobile/swift-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-mobile/swift-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-mobile/swift-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-mobile/swift-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-mobile/swift-engineer/typed/push")
@grant("typed") @agent("sdlc-mobile/swift-engineer") @tool("push")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action == Action::"push", resource);

@id("grant/sdlc-mobile/swift-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-mobile/swift-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-mobile/swift-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-mobile/swift-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-mobile/swift-engineer", action in [Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_variable_defs"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-modernise/characterisation-tester/tool/read")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"read", resource);

@id("grant/sdlc-modernise/characterisation-tester/tool/edit")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"edit", resource);

@id("grant/sdlc-modernise/characterisation-tester/tool/write")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"write", resource);

@id("grant/sdlc-modernise/characterisation-tester/shell/sdlc characterise run")
@grant("shell") @agent("sdlc-modernise/characterisation-tester") @command("sdlc characterise run") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc characterise run" || context.command like "sdlc characterise run *") };

@id("grant/sdlc-modernise/characterisation-tester/shell/sdlc characterise diff")
@grant("shell") @agent("sdlc-modernise/characterisation-tester") @command("sdlc characterise diff") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc characterise diff" || context.command like "sdlc characterise diff *") };

@id("grant/sdlc-modernise/characterisation-tester/shell/mvn")
@grant("shell") @agent("sdlc-modernise/characterisation-tester") @command("mvn ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "mvn" || context.command like "mvn *") };

@id("grant/sdlc-modernise/characterisation-tester/shell/dotnet")
@grant("shell") @agent("sdlc-modernise/characterisation-tester") @command("dotnet ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dotnet" || context.command like "dotnet *") };

@id("grant/sdlc-modernise/characterisation-tester/shell/git")
@grant("shell") @agent("sdlc-modernise/characterisation-tester") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-modernise/characterisation-tester/typed/commit")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("commit")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"commit", resource);

@id("grant/sdlc-modernise/characterisation-tester/typed/evidence_attach")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("evidence_attach")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"evidence_attach", resource);

@id("grant/sdlc-modernise/characterisation-tester/typed/plan_status")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("plan_status")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"plan_status", resource);

@id("grant/sdlc-modernise/characterisation-tester/typed/push")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("push")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"push", resource);

@id("grant/sdlc-modernise/characterisation-tester/typed/record_gate")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("record_gate")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"record_gate", resource);

@id("grant/sdlc-modernise/characterisation-tester/typed/record_verdict")
@grant("typed") @agent("sdlc-modernise/characterisation-tester") @tool("record_verdict")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action == Action::"record_verdict", resource);

@id("grant/sdlc-modernise/characterisation-tester/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-modernise/characterisation-tester") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-modernise/characterisation-tester", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-modernise/migration-planner/tool/read")
permit(principal == Agent::"sdlc-modernise/migration-planner", action == Action::"read", resource);

@id("grant/sdlc-modernise/migration-planner/tool/write")
permit(principal == Agent::"sdlc-modernise/migration-planner", action == Action::"write", resource);

@id("grant/sdlc-modernise/migration-planner/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-modernise/migration-planner") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-modernise/migration-planner", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-modernise/upgrade-engineer/tool/read")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"read", resource);

@id("grant/sdlc-modernise/upgrade-engineer/tool/edit")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"edit", resource);

@id("grant/sdlc-modernise/upgrade-engineer/tool/write")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"write", resource);

@id("grant/sdlc-modernise/upgrade-engineer/shell/sdlc upgrade recipe")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("sdlc upgrade recipe") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc upgrade recipe" || context.command like "sdlc upgrade recipe *") };

@id("grant/sdlc-modernise/upgrade-engineer/shell/mvn")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("mvn ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "mvn" || context.command like "mvn *") };

@id("grant/sdlc-modernise/upgrade-engineer/shell/gradle")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("gradle ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle" || context.command like "gradle *") };

@id("grant/sdlc-modernise/upgrade-engineer/shell/dotnet")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("dotnet ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dotnet" || context.command like "dotnet *") };

@id("grant/sdlc-modernise/upgrade-engineer/shell/upgrade-assistant")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("upgrade-assistant ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "upgrade-assistant" || context.command like "upgrade-assistant *") };

@id("grant/sdlc-modernise/upgrade-engineer/shell/git")
@grant("shell") @agent("sdlc-modernise/upgrade-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-modernise/upgrade-engineer/typed/commit")
@grant("typed") @agent("sdlc-modernise/upgrade-engineer") @tool("commit")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"commit", resource);

@id("grant/sdlc-modernise/upgrade-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-modernise/upgrade-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-modernise/upgrade-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-modernise/upgrade-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-modernise/upgrade-engineer/typed/push")
@grant("typed") @agent("sdlc-modernise/upgrade-engineer") @tool("push")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action == Action::"push", resource);

@id("grant/sdlc-modernise/upgrade-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-modernise/upgrade-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-modernise/upgrade-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-platform/mcp-engineer/tool/read")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"read", resource);

@id("grant/sdlc-platform/mcp-engineer/tool/edit")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"edit", resource);

@id("grant/sdlc-platform/mcp-engineer/tool/write")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"write", resource);

@id("grant/sdlc-platform/mcp-engineer/shell/pnpm")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("pnpm ") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "pnpm" || context.command like "pnpm *") };

@id("grant/sdlc-platform/mcp-engineer/shell/npx")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-platform/mcp-engineer/shell/node")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("node ") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "node" || context.command like "node *") };

@id("grant/sdlc-platform/mcp-engineer/shell/npm test")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("npm test") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm test" || context.command like "npm test *") };

@id("grant/sdlc-platform/mcp-engineer/shell/npm run typecheck")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("npm run typecheck") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm run typecheck" || context.command like "npm run typecheck *") };

@id("grant/sdlc-platform/mcp-engineer/shell/npm run build")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("npm run build") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm run build" || context.command like "npm run build *") };

@id("grant/sdlc-platform/mcp-engineer/shell/npm run snapshot")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("npm run snapshot") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm run snapshot" || context.command like "npm run snapshot *") };

@id("grant/sdlc-platform/mcp-engineer/shell/git")
@grant("shell") @agent("sdlc-platform/mcp-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-platform/mcp-engineer/typed/commit")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("commit")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"commit", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/mcp_registry")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("mcp_registry")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"mcp_registry", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/pr_open")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("pr_open")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"pr_open", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/push")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("push")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"push", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/record_gate")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("record_gate")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"record_gate", resource);

@id("grant/sdlc-platform/mcp-engineer/typed/record_verdict")
@grant("typed") @agent("sdlc-platform/mcp-engineer") @tool("record_verdict")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action == Action::"record_verdict", resource);

@id("grant/sdlc-platform/mcp-engineer/mcp/github/none")
@grant("mcp") @agent("sdlc-platform/mcp-engineer") @server("github") @environments("none")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action in [Action::"mcp:github:add_issue_comment", Action::"mcp:github:create_pull_request", Action::"mcp:github:get_file_contents", Action::"mcp:github:get_issue"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-platform/mcp-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-platform/mcp-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-platform/mcp-engineer/mcp/atlassian/none")
@grant("mcp") @agent("sdlc-platform/mcp-engineer") @server("atlassian") @environments("none")
permit(principal == Agent::"sdlc-platform/mcp-engineer", action in [Action::"mcp:atlassian:addCommentToJiraIssue", Action::"mcp:atlassian:getJiraIssue"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-quality/backend-qa/tool/read")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"read", resource);

@id("grant/sdlc-quality/backend-qa/tool/edit")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"edit", resource);

@id("grant/sdlc-quality/backend-qa/tool/write")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"write", resource);

@id("grant/sdlc-quality/backend-qa/shell/./mvnw")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("./mvnw ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./mvnw" || context.command like "./mvnw *") };

@id("grant/sdlc-quality/backend-qa/shell/mvn")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("mvn ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "mvn" || context.command like "mvn *") };

@id("grant/sdlc-quality/backend-qa/shell/./gradlew")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("./gradlew ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew" || context.command like "./gradlew *") };

@id("grant/sdlc-quality/backend-qa/shell/gradle")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("gradle ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle" || context.command like "gradle *") };

@id("grant/sdlc-quality/backend-qa/shell/dotnet")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("dotnet ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dotnet" || context.command like "dotnet *") };

@id("grant/sdlc-quality/backend-qa/shell/pnpm")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("pnpm ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "pnpm" || context.command like "pnpm *") };

@id("grant/sdlc-quality/backend-qa/shell/npm")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("npm ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm" || context.command like "npm *") };

@id("grant/sdlc-quality/backend-qa/shell/npx")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-quality/backend-qa/shell/git")
@grant("shell") @agent("sdlc-quality/backend-qa") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-quality/backend-qa/typed/commit")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("commit")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"commit", resource);

@id("grant/sdlc-quality/backend-qa/typed/evidence_attach")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("evidence_attach")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"evidence_attach", resource);

@id("grant/sdlc-quality/backend-qa/typed/plan_status")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("plan_status")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"plan_status", resource);

@id("grant/sdlc-quality/backend-qa/typed/push")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("push")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"push", resource);

@id("grant/sdlc-quality/backend-qa/typed/record_gate")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("record_gate")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"record_gate", resource);

@id("grant/sdlc-quality/backend-qa/typed/record_verdict")
@grant("typed") @agent("sdlc-quality/backend-qa") @tool("record_verdict")
permit(principal == Agent::"sdlc-quality/backend-qa", action == Action::"record_verdict", resource);

@id("grant/sdlc-quality/backend-qa/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-quality/backend-qa") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-quality/backend-qa", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-quality/mobile-qa/tool/read")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"read", resource);

@id("grant/sdlc-quality/mobile-qa/tool/edit")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"edit", resource);

@id("grant/sdlc-quality/mobile-qa/tool/write")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"write", resource);

@id("grant/sdlc-quality/mobile-qa/shell/xcodebuild")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("xcodebuild ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcodebuild" || context.command like "xcodebuild *") };

@id("grant/sdlc-quality/mobile-qa/shell/xcrun")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("xcrun ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcrun" || context.command like "xcrun *") };

@id("grant/sdlc-quality/mobile-qa/shell/swift")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("swift ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "swift" || context.command like "swift *") };

@id("grant/sdlc-quality/mobile-qa/shell/./gradlew")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("./gradlew ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew" || context.command like "./gradlew *") };

@id("grant/sdlc-quality/mobile-qa/shell/gradle")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("gradle ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle" || context.command like "gradle *") };

@id("grant/sdlc-quality/mobile-qa/shell/adb")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("adb ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "adb" || context.command like "adb *") };

@id("grant/sdlc-quality/mobile-qa/shell/flutter")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("flutter ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "flutter" || context.command like "flutter *") };

@id("grant/sdlc-quality/mobile-qa/shell/npm")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("npm ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm" || context.command like "npm *") };

@id("grant/sdlc-quality/mobile-qa/shell/npx")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-quality/mobile-qa/shell/maestro")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("maestro ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "maestro" || context.command like "maestro *") };

@id("grant/sdlc-quality/mobile-qa/shell/git")
@grant("shell") @agent("sdlc-quality/mobile-qa") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-quality/mobile-qa/typed/commit")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("commit")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"commit", resource);

@id("grant/sdlc-quality/mobile-qa/typed/evidence_attach")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("evidence_attach")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"evidence_attach", resource);

@id("grant/sdlc-quality/mobile-qa/typed/plan_status")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("plan_status")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"plan_status", resource);

@id("grant/sdlc-quality/mobile-qa/typed/push")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("push")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"push", resource);

@id("grant/sdlc-quality/mobile-qa/typed/record_gate")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("record_gate")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"record_gate", resource);

@id("grant/sdlc-quality/mobile-qa/typed/record_verdict")
@grant("typed") @agent("sdlc-quality/mobile-qa") @tool("record_verdict")
permit(principal == Agent::"sdlc-quality/mobile-qa", action == Action::"record_verdict", resource);

@id("grant/sdlc-quality/web-qa/tool/read")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"read", resource);

@id("grant/sdlc-quality/web-qa/tool/edit")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"edit", resource);

@id("grant/sdlc-quality/web-qa/tool/write")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"write", resource);

@id("grant/sdlc-quality/web-qa/shell/pnpm")
@grant("shell") @agent("sdlc-quality/web-qa") @command("pnpm ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "pnpm" || context.command like "pnpm *") };

@id("grant/sdlc-quality/web-qa/shell/npm")
@grant("shell") @agent("sdlc-quality/web-qa") @command("npm ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm" || context.command like "npm *") };

@id("grant/sdlc-quality/web-qa/shell/npx")
@grant("shell") @agent("sdlc-quality/web-qa") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-quality/web-qa/shell/node")
@grant("shell") @agent("sdlc-quality/web-qa") @command("node ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "node" || context.command like "node *") };

@id("grant/sdlc-quality/web-qa/shell/git")
@grant("shell") @agent("sdlc-quality/web-qa") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-quality/web-qa/typed/commit")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("commit")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"commit", resource);

@id("grant/sdlc-quality/web-qa/typed/evidence_attach")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("evidence_attach")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"evidence_attach", resource);

@id("grant/sdlc-quality/web-qa/typed/plan_status")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("plan_status")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"plan_status", resource);

@id("grant/sdlc-quality/web-qa/typed/push")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("push")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"push", resource);

@id("grant/sdlc-quality/web-qa/typed/record_gate")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("record_gate")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"record_gate", resource);

@id("grant/sdlc-quality/web-qa/typed/record_verdict")
@grant("typed") @agent("sdlc-quality/web-qa") @tool("record_verdict")
permit(principal == Agent::"sdlc-quality/web-qa", action == Action::"record_verdict", resource);

@id("grant/sdlc-quality/web-qa/mcp/playwright/none")
@grant("mcp") @agent("sdlc-quality/web-qa") @server("playwright") @environments("none")
permit(principal == Agent::"sdlc-quality/web-qa", action in [Action::"mcp:playwright:browser_click", Action::"mcp:playwright:browser_navigate", Action::"mcp:playwright:browser_network_requests", Action::"mcp:playwright:browser_snapshot", Action::"mcp:playwright:browser_take_screenshot", Action::"mcp:playwright:browser_type"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-release/release-manager/tool/read")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"read", resource);

@id("grant/sdlc-release/release-manager/tool/edit")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"edit", resource);

@id("grant/sdlc-release/release-manager/tool/write")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"write", resource);

@id("grant/sdlc-release/release-manager/shell/git")
@grant("shell") @agent("sdlc-release/release-manager") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-release/release-manager/typed/ci_dispatch")
@grant("typed") @agent("sdlc-release/release-manager") @tool("ci_dispatch")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"ci_dispatch", resource);

@id("grant/sdlc-release/release-manager/typed/ci_status")
@grant("typed") @agent("sdlc-release/release-manager") @tool("ci_status")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"ci_status", resource);

@id("grant/sdlc-release/release-manager/typed/commit")
@grant("typed") @agent("sdlc-release/release-manager") @tool("commit")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"commit", resource);

@id("grant/sdlc-release/release-manager/typed/delivery_verify")
@grant("typed") @agent("sdlc-release/release-manager") @tool("delivery_verify")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"delivery_verify", resource);

@id("grant/sdlc-release/release-manager/typed/evidence_attach")
@grant("typed") @agent("sdlc-release/release-manager") @tool("evidence_attach")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"evidence_attach", resource);

@id("grant/sdlc-release/release-manager/typed/gate_verify")
@grant("typed") @agent("sdlc-release/release-manager") @tool("gate_verify")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"gate_verify", resource);

@id("grant/sdlc-release/release-manager/typed/pr_edit")
@grant("typed") @agent("sdlc-release/release-manager") @tool("pr_edit")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"pr_edit", resource);

@id("grant/sdlc-release/release-manager/typed/pr_open")
@grant("typed") @agent("sdlc-release/release-manager") @tool("pr_open")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"pr_open", resource);

@id("grant/sdlc-release/release-manager/typed/pr_status")
@grant("typed") @agent("sdlc-release/release-manager") @tool("pr_status")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"pr_status", resource);

@id("grant/sdlc-release/release-manager/typed/push")
@grant("typed") @agent("sdlc-release/release-manager") @tool("push")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"push", resource);

@id("grant/sdlc-release/release-manager/typed/record_gate")
@grant("typed") @agent("sdlc-release/release-manager") @tool("record_gate")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"record_gate", resource);

@id("grant/sdlc-release/release-manager/typed/record_verdict")
@grant("typed") @agent("sdlc-release/release-manager") @tool("record_verdict")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"record_verdict", resource);

@id("grant/sdlc-release/release-manager/typed/release_assemble")
@grant("typed") @agent("sdlc-release/release-manager") @tool("release_assemble")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"release_assemble", resource);

@id("grant/sdlc-release/release-manager/typed/release_record")
@grant("typed") @agent("sdlc-release/release-manager") @tool("release_record")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"release_record", resource);

@id("grant/sdlc-release/release-manager/typed/release_status")
@grant("typed") @agent("sdlc-release/release-manager") @tool("release_status")
permit(principal == Agent::"sdlc-release/release-manager", action == Action::"release_status", resource);

@id("grant/sdlc-release/release-manager/mcp/github/none")
@grant("mcp") @agent("sdlc-release/release-manager") @server("github") @environments("none")
permit(principal == Agent::"sdlc-release/release-manager", action in [Action::"mcp:github:add_issue_comment", Action::"mcp:github:get_file_contents", Action::"mcp:github:get_issue", Action::"mcp:github:get_pull_request"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-release/release-manager/mcp/atlassian/none")
@grant("mcp") @agent("sdlc-release/release-manager") @server("atlassian") @environments("none")
permit(principal == Agent::"sdlc-release/release-manager", action in [Action::"mcp:atlassian:editJiraIssue", Action::"mcp:atlassian:getJiraIssue", Action::"mcp:atlassian:getTransitionsForJiraIssue", Action::"mcp:atlassian:transitionJiraIssue"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-release/release-manager/mcp/aws/dev+test")
@grant("mcp") @agent("sdlc-release/release-manager") @server("aws") @environments("dev,test")
permit(principal == Agent::"sdlc-release/release-manager", action in [Action::"mcp:aws:call_aws", Action::"mcp:aws:suggest_aws_commands"], resource)
  when { ["dev", "test"].contains(context.environment) };

@id("grant/sdlc-release/release-manager/mcp/azure/dev+test")
@grant("mcp") @agent("sdlc-release/release-manager") @server("azure") @environments("dev,test")
permit(principal == Agent::"sdlc-release/release-manager", action in [Action::"mcp:azure:group_list", Action::"mcp:azure:subscription_list"], resource)
  when { ["dev", "test"].contains(context.environment) };

@id("grant/sdlc-reverse/dependency-analyst/tool/read")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"read", resource);

@id("grant/sdlc-reverse/dependency-analyst/tool/write")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"write", resource);

@id("grant/sdlc-reverse/dependency-analyst/shell/sdlc re deps")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("sdlc re deps") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re deps" || context.command like "sdlc re deps *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/sdlc re cite")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/sdlc docs diagram export")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("sdlc docs diagram export") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs diagram export" || context.command like "sdlc docs diagram export *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/./mvnw dependency:tree")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("./mvnw dependency:tree") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./mvnw dependency:tree" || context.command like "./mvnw dependency:tree *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/mvn dependency:tree")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("mvn dependency:tree") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "mvn dependency:tree" || context.command like "mvn dependency:tree *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/./gradlew dependencies")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("./gradlew dependencies") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "./gradlew dependencies" || context.command like "./gradlew dependencies *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/gradle dependencies")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("gradle dependencies") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "gradle dependencies" || context.command like "gradle dependencies *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/dotnet list package")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("dotnet list package") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "dotnet list package" || context.command like "dotnet list package *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/npx --no-install depcruise")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("npx --no-install depcruise") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx --no-install depcruise" || context.command like "npx --no-install depcruise *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/flutter pub deps")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("flutter pub deps") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "flutter pub deps" || context.command like "flutter pub deps *") };

@id("grant/sdlc-reverse/dependency-analyst/shell/swift package show-dependencies")
@grant("shell") @agent("sdlc-reverse/dependency-analyst") @command("swift package show-dependencies") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "swift package show-dependencies" || context.command like "swift package show-dependencies *") };

@id("grant/sdlc-reverse/dependency-analyst/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-reverse/dependency-analyst") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/dependency-analyst/mcp/snyk/none")
@grant("mcp") @agent("sdlc-reverse/dependency-analyst") @server("snyk") @environments("none")
permit(principal == Agent::"sdlc-reverse/dependency-analyst", action in [Action::"mcp:snyk:snyk_sbom_scan", Action::"mcp:snyk:snyk_sca_scan"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/repo-cartographer/tool/read")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"read", resource);

@id("grant/sdlc-reverse/repo-cartographer/tool/write")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"write", resource);

@id("grant/sdlc-reverse/repo-cartographer/tool/subagent")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"subagent", resource);

@id("grant/sdlc-reverse/repo-cartographer/shell/sdlc re inventory")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("sdlc re inventory") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re inventory" || context.command like "sdlc re inventory *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/sdlc re extract")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("sdlc re extract") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re extract" || context.command like "sdlc re extract *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/sdlc re update")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("sdlc re update") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re update" || context.command like "sdlc re update *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/sdlc re history")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("sdlc re history") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re history" || context.command like "sdlc re history *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/sdlc re cite")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/scc")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("scc ") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "scc" || context.command like "scc *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/git log")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("git log") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git log" || context.command like "git log *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/git shortlog")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("git shortlog") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git shortlog" || context.command like "git shortlog *") };

@id("grant/sdlc-reverse/repo-cartographer/shell/git ls-files")
@grant("shell") @agent("sdlc-reverse/repo-cartographer") @command("git ls-files") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git ls-files" || context.command like "git ls-files *") };

@id("grant/sdlc-reverse/repo-cartographer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-reverse/repo-cartographer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/repo-cartographer/mcp/model-tasks/none")
@grant("mcp") @agent("sdlc-reverse/repo-cartographer") @server("model-tasks") @environments("none")
permit(principal == Agent::"sdlc-reverse/repo-cartographer", action in [Action::"mcp:model-tasks:classify", Action::"mcp:model-tasks:compare", Action::"mcp:model-tasks:extract_structured", Action::"mcp:model-tasks:summarise"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/rules-extractor/tool/read")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action == Action::"read", resource);

@id("grant/sdlc-reverse/rules-extractor/tool/write")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action == Action::"write", resource);

@id("grant/sdlc-reverse/rules-extractor/shell/sdlc re cite")
@grant("shell") @agent("sdlc-reverse/rules-extractor") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-reverse/rules-extractor/shell/git log")
@grant("shell") @agent("sdlc-reverse/rules-extractor") @command("git log") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git log" || context.command like "git log *") };

@id("grant/sdlc-reverse/rules-extractor/typed/rules_register")
@grant("typed") @agent("sdlc-reverse/rules-extractor") @tool("rules_register")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action == Action::"rules_register", resource);

@id("grant/sdlc-reverse/rules-extractor/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-reverse/rules-extractor") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/rules-extractor/mcp/model-tasks/none")
@grant("mcp") @agent("sdlc-reverse/rules-extractor") @server("model-tasks") @environments("none")
permit(principal == Agent::"sdlc-reverse/rules-extractor", action in [Action::"mcp:model-tasks:classify", Action::"mcp:model-tasks:compare", Action::"mcp:model-tasks:extract_structured", Action::"mcp:model-tasks:summarise"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/ui-reverse-engineer/tool/read")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"read", resource);

@id("grant/sdlc-reverse/ui-reverse-engineer/tool/write")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"write", resource);

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/sdlc re ui inventory")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("sdlc re ui inventory") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re ui inventory" || context.command like "sdlc re ui inventory *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/sdlc re ui capture")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("sdlc re ui capture") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re ui capture" || context.command like "sdlc re ui capture *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/sdlc re ui catalogue")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("sdlc re ui catalogue") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re ui catalogue" || context.command like "sdlc re ui catalogue *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/sdlc re cite")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("sdlc re cite") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc re cite" || context.command like "sdlc re cite *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/sdlc docs diagram")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("sdlc docs diagram") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "sdlc docs diagram" || context.command like "sdlc docs diagram *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/maestro")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("maestro ") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "maestro" || context.command like "maestro *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/adb")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("adb ") @sandbox("run")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "adb" || context.command like "adb *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/shell/xcrun simctl")
@grant("shell") @agent("sdlc-reverse/ui-reverse-engineer") @command("xcrun simctl ") @sandbox("macos-ssh")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action == Action::"shell", resource)
  when { context.sandbox == "macos-ssh" && (context.command == "xcrun simctl" || context.command like "xcrun simctl *") };

@id("grant/sdlc-reverse/ui-reverse-engineer/mcp/playwright/none")
@grant("mcp") @agent("sdlc-reverse/ui-reverse-engineer") @server("playwright") @environments("none")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action in [Action::"mcp:playwright:browser_click", Action::"mcp:playwright:browser_navigate", Action::"mcp:playwright:browser_snapshot", Action::"mcp:playwright:browser_take_screenshot", Action::"mcp:playwright:browser_type"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/ui-reverse-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-reverse/ui-reverse-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-reverse/ui-reverse-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-reverse/ui-reverse-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-reverse/ui-reverse-engineer", action in [Action::"mcp:figma:add_code_connect_map", Action::"mcp:figma:create_frame", Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_metadata", Action::"mcp:figma:get_screenshot", Action::"mcp:figma:get_variable_defs", Action::"mcp:figma:set_variables"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-web/react-engineer/tool/read")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"read", resource);

@id("grant/sdlc-web/react-engineer/tool/edit")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"edit", resource);

@id("grant/sdlc-web/react-engineer/tool/write")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"write", resource);

@id("grant/sdlc-web/react-engineer/tool/subagent")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"subagent", resource);

@id("grant/sdlc-web/react-engineer/shell/pnpm")
@grant("shell") @agent("sdlc-web/react-engineer") @command("pnpm ") @sandbox("run")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "pnpm" || context.command like "pnpm *") };

@id("grant/sdlc-web/react-engineer/shell/npm")
@grant("shell") @agent("sdlc-web/react-engineer") @command("npm ") @sandbox("run")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npm" || context.command like "npm *") };

@id("grant/sdlc-web/react-engineer/shell/npx")
@grant("shell") @agent("sdlc-web/react-engineer") @command("npx ") @sandbox("run")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "npx" || context.command like "npx *") };

@id("grant/sdlc-web/react-engineer/shell/node")
@grant("shell") @agent("sdlc-web/react-engineer") @command("node ") @sandbox("run")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "node" || context.command like "node *") };

@id("grant/sdlc-web/react-engineer/shell/git")
@grant("shell") @agent("sdlc-web/react-engineer") @command("git ") @sandbox("run")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"shell", resource)
  when { context.sandbox == "run" && (context.command == "git" || context.command like "git *") };

@id("grant/sdlc-web/react-engineer/typed/commit")
@grant("typed") @agent("sdlc-web/react-engineer") @tool("commit")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"commit", resource);

@id("grant/sdlc-web/react-engineer/typed/evidence_attach")
@grant("typed") @agent("sdlc-web/react-engineer") @tool("evidence_attach")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"evidence_attach", resource);

@id("grant/sdlc-web/react-engineer/typed/plan_status")
@grant("typed") @agent("sdlc-web/react-engineer") @tool("plan_status")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"plan_status", resource);

@id("grant/sdlc-web/react-engineer/typed/push")
@grant("typed") @agent("sdlc-web/react-engineer") @tool("push")
permit(principal == Agent::"sdlc-web/react-engineer", action == Action::"push", resource);

@id("grant/sdlc-web/react-engineer/mcp/code-intel/none")
@grant("mcp") @agent("sdlc-web/react-engineer") @server("code-intel") @environments("none")
permit(principal == Agent::"sdlc-web/react-engineer", action in [Action::"mcp:code-intel:callees", Action::"mcp:code-intel:callers", Action::"mcp:code-intel:cite", Action::"mcp:code-intel:data_access", Action::"mcp:code-intel:dependencies", Action::"mcp:code-intel:dependents", Action::"mcp:code-intel:endpoints", Action::"mcp:code-intel:get_symbol", Action::"mcp:code-intel:hotspots", Action::"mcp:code-intel:remote_calls", Action::"mcp:code-intel:rule", Action::"mcp:code-intel:rules", Action::"mcp:code-intel:screen", Action::"mcp:code-intel:screens", Action::"mcp:code-intel:search_symbols"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/sdlc-web/react-engineer/mcp/figma/none")
@grant("mcp") @agent("sdlc-web/react-engineer") @server("figma") @environments("none")
permit(principal == Agent::"sdlc-web/react-engineer", action in [Action::"mcp:figma:get_code_connect_map", Action::"mcp:figma:get_design_context", Action::"mcp:figma:get_variable_defs"], resource)
  when { ["none"].contains(context.environment) };

@id("grant/harness-defaults")
permit(principal, action in Action::"harness-defaults", resource);

@id("forbid/shell/git commit")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git commit" || context.command like "git commit *") };

@id("forbid/shell/git push")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git push" || context.command like "git push *") };

@id("forbid/shell/git merge")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git merge" || context.command like "git merge *") };

@id("forbid/shell/git cherry-pick")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git cherry-pick" || context.command like "git cherry-pick *") };

@id("forbid/shell/git revert")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git revert" || context.command like "git revert *") };

@id("forbid/shell/git am")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git am" || context.command like "git am *") };

@id("forbid/shell/git rebase")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git rebase" || context.command like "git rebase *") };

@id("forbid/shell/git pull")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git pull" || context.command like "git pull *") };

@id("forbid/shell/git send-pack")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git send-pack" || context.command like "git send-pack *") };

@id("forbid/shell/git subtree")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git subtree" || context.command like "git subtree *") };

@id("forbid/shell/git history")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git history" || context.command like "git history *") };

@id("forbid/shell/git tag")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git tag" || context.command like "git tag *") };

@id("forbid/shell/git update-ref")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git update-ref" || context.command like "git update-ref *") };

@id("forbid/shell/git symbolic-ref")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git symbolic-ref" || context.command like "git symbolic-ref *") };

@id("forbid/shell/git filter-branch")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git filter-branch" || context.command like "git filter-branch *") };

@id("forbid/shell/git replace")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git replace" || context.command like "git replace *") };

@id("forbid/shell/git notes")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git notes" || context.command like "git notes *") };

@id("forbid/shell/git config")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git config" || context.command like "git config *") };

@id("forbid/shell/git credential")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git credential" || context.command like "git credential *") };

@id("forbid/shell/git remote")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git remote" || context.command like "git remote *") };

@id("forbid/shell/git worktree")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git worktree" || context.command like "git worktree *") };

@id("forbid/shell/git -c")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git -c" || context.command like "git -c *") };

@id("forbid/shell/git -C")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git -C" || context.command like "git -C *") };

@id("forbid/shell/git --git-dir")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git --git-dir" || context.command like "git --git-dir *") };

@id("forbid/shell/git --work-tree")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git --work-tree" || context.command like "git --work-tree *") };

@id("forbid/shell/git --namespace")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git --namespace" || context.command like "git --namespace *") };

@id("forbid/shell/git --exec-path")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git --exec-path" || context.command like "git --exec-path *") };

@id("forbid/shell/git --config-env")
forbid(principal, action == Action::"shell", resource) when { (context.command == "git --config-env" || context.command like "git --config-env *") };

@id("forbid/shell/gh")
forbid(principal, action == Action::"shell", resource) when { (context.command == "gh" || context.command like "gh *") };

@id("forbid/shell/hub")
forbid(principal, action == Action::"shell", resource) when { (context.command == "hub" || context.command like "hub *") };

@id("forbid/shell/docker")
forbid(principal, action == Action::"shell", resource) when { (context.command == "docker" || context.command like "docker *") };

@id("forbid/shell/podman")
forbid(principal, action == Action::"shell", resource) when { (context.command == "podman" || context.command like "podman *") };

@id("forbid/shell/sdlc chain stamp")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc chain stamp" || context.command like "sdlc chain stamp *") };

@id("forbid/shell/sdlc conformance build")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc conformance build" || context.command like "sdlc conformance build *") };

@id("forbid/shell/sdlc delivery verify")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc delivery verify" || context.command like "sdlc delivery verify *") };

@id("forbid/shell/sdlc docs render")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc docs render" || context.command like "sdlc docs render *") };

@id("forbid/shell/sdlc doctor")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc doctor" || context.command like "sdlc doctor *") };

@id("forbid/shell/sdlc evidence attach")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc evidence attach" || context.command like "sdlc evidence attach *") };

@id("forbid/shell/sdlc evidence build")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc evidence build" || context.command like "sdlc evidence build *") };

@id("forbid/shell/sdlc feature overlaps")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc feature overlaps" || context.command like "sdlc feature overlaps *") };

@id("forbid/shell/sdlc feature start")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc feature start" || context.command like "sdlc feature start *") };

@id("forbid/shell/sdlc feature status")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc feature status" || context.command like "sdlc feature status *") };

@id("forbid/shell/sdlc feature sync")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc feature sync" || context.command like "sdlc feature sync *") };

@id("forbid/shell/sdlc freeze")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc freeze" || context.command like "sdlc freeze *") };

@id("forbid/shell/sdlc gate record")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc gate record" || context.command like "sdlc gate record *") };

@id("forbid/shell/sdlc gate verify")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc gate verify" || context.command like "sdlc gate verify *") };

@id("forbid/shell/sdlc mcp")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc mcp" || context.command like "sdlc mcp *") };

@id("forbid/shell/sdlc merge")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc merge" || context.command like "sdlc merge *") };

@id("forbid/shell/sdlc plan claim")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan claim" || context.command like "sdlc plan claim *") };

@id("forbid/shell/sdlc plan complete")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan complete" || context.command like "sdlc plan complete *") };

@id("forbid/shell/sdlc plan create")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan create" || context.command like "sdlc plan create *") };

@id("forbid/shell/sdlc plan dispatch")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan dispatch" || context.command like "sdlc plan dispatch *") };

@id("forbid/shell/sdlc plan extend")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan extend" || context.command like "sdlc plan extend *") };

@id("forbid/shell/sdlc plan heartbeat")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan heartbeat" || context.command like "sdlc plan heartbeat *") };

@id("forbid/shell/sdlc plan md")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan md" || context.command like "sdlc plan md *") };

@id("forbid/shell/sdlc plan next")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan next" || context.command like "sdlc plan next *") };

@id("forbid/shell/sdlc plan release")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan release" || context.command like "sdlc plan release *") };

@id("forbid/shell/sdlc plan reopen")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan reopen" || context.command like "sdlc plan reopen *") };

@id("forbid/shell/sdlc plan status")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan status" || context.command like "sdlc plan status *") };

@id("forbid/shell/sdlc plan validate")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan validate" || context.command like "sdlc plan validate *") };

@id("forbid/shell/sdlc plan worktree")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc plan worktree" || context.command like "sdlc plan worktree *") };

@id("forbid/shell/sdlc pr open")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc pr open" || context.command like "sdlc pr open *") };

@id("forbid/shell/sdlc re rules")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc re rules" || context.command like "sdlc re rules *") };

@id("forbid/shell/sdlc release assemble")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc release assemble" || context.command like "sdlc release assemble *") };

@id("forbid/shell/sdlc release record")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc release record" || context.command like "sdlc release record *") };

@id("forbid/shell/sdlc release status")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc release status" || context.command like "sdlc release status *") };

@id("forbid/shell/sdlc squad status")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc squad status" || context.command like "sdlc squad status *") };

@id("forbid/shell/sdlc state commit")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc state commit" || context.command like "sdlc state commit *") };

@id("forbid/shell/sdlc trace build")
forbid(principal, action == Action::"shell", resource) when { (context.command == "sdlc trace build" || context.command like "sdlc trace build *") };

@id("forbid/path/outside-worktree")
forbid(principal, action in Action::"path-tools", resource)
  when { !["/workspace", "/tmp"].containsAll(context.pathRoots) };

@id("forbid/path/git-dir")
forbid(principal, action in Action::"path-writers", resource)
  when { context.pathSegments.contains(".git") };

@id("forbid/path/memory-folder")
forbid(principal, action in Action::"path-writers", resource)
  when { context.pathAncestors.contains("/memory") };

@id("forbid/path/credential-names")
forbid(principal, action in Action::"path-tools", resource)
  when { context.pathSegments.containsAny([".ssh", ".aws", ".gnupg", ".netrc", ".git-credentials", ".docker", ".kube", ".azure"]) };

@id("forbid/path/credential-dirs")
forbid(principal, action in Action::"path-tools", resource)
  when { context.pathAncestors.containsAny(["/run/secrets", "/var/run/secrets", "/proc/self/environ", "/home/harness/.config/gh"]) };

@id("forbid/read-only/file-writes")
forbid(principal, action in [Action::"write", Action::"edit", Action::"commit", Action::"push"], resource)
  when { principal.readOnly };

@id("forbid/mcp/destructive")
forbid(principal, action in Action::"mcp", resource) when { context.risk == "destructive" };

@id("forbid/mcp/production")
forbid(principal, action in Action::"mcp", resource) when { context.environment == "prod" };

@id("forbid/mcp/github/merge_pull_request")
forbid(principal, action == Action::"mcp:github:merge_pull_request", resource);

@id("forbid/mcp/github/create_pull_request_review")
forbid(principal, action == Action::"mcp:github:create_pull_request_review", resource);

@id("forbid/mcp/github/create_pending_pull_request_review")
forbid(principal, action == Action::"mcp:github:create_pending_pull_request_review", resource);

@id("forbid/mcp/github/submit_pending_pull_request_review")
forbid(principal, action == Action::"mcp:github:submit_pending_pull_request_review", resource);

@id("forbid/mcp/github/delete_pending_pull_request_review")
forbid(principal, action == Action::"mcp:github:delete_pending_pull_request_review", resource);

@id("forbid/mcp/github/create_and_submit_pull_request_review")
forbid(principal, action == Action::"mcp:github:create_and_submit_pull_request_review", resource);

@id("forbid/mcp/github/pull_request_review_write")
forbid(principal, action == Action::"mcp:github:pull_request_review_write", resource);

@id("forbid/profile/regulated/mcp-review-date")
forbid(principal, action in Action::"mcp", resource)
  when { principal.profile == "regulated" && context.mcpReviewExpired };

@id("forbid/profile/regulated/model-review-date")
forbid(principal, action in Action::"mcp:model-tasks", resource)
  when { principal.profile == "regulated" && context.modelReviewExpired };
