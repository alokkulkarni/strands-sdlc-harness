# deny-agent-approval fixtures (M04 test 8d)

One payload for each form `deny-agent-approval` denies (SDD 03 §6, D-36 (21)), on both platforms:
`<platform>/deny-agent-approval/bash-<form>.json` and `mcp-<tool>.json`. They are **derived**, not
recorded: each takes a recorded payload (`pre-tool-use-bash.json`, `pre-tool-use-mcp.json`, spike H-1,
H-8) and swaps in the command or the MCP tool name. The MCP names use the registry server `github`
(`mcp__plugin_sdlc-core_github__<tool>`, `github-<tool>`); the hook matches the tool name on any server.
