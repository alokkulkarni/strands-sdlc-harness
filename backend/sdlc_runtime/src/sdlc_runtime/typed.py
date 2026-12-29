"""`as_strands_tool` (SDD §6.2): an `sdlc_tools` typed tool as a Strands tool of the same name and input schema. The
policy plugin decides each call before it runs (it sees the tool by its own name), so the worker's ports are reached
only by an allowed call. A refusal of the tool's arguments or of a port is the call's error result."""

from __future__ import annotations

from typing import Any

from sdlc_tools import Context, ToolError, TypedTool
from strands.tools.tools import PythonAgentTool
from strands.types.tools import ToolResult, ToolSpec, ToolUse


def as_strands_tool(typed: TypedTool, context: Context) -> PythonAgentTool:
    spec: ToolSpec = {
        "name": typed.name,
        "description": typed.description,
        "inputSchema": {"json": typed.input_schema()},
    }

    def run(tool_use: ToolUse, **_: Any) -> ToolResult:  # sync: Strands runs it in a thread
        try:
            text, status = typed.call(tool_use.get("input") or {}, context), "success"
        except ToolError as error:
            text, status = str(error), "error"
        return {"toolUseId": tool_use["toolUseId"], "status": status, "content": [{"text": text}]}  # type: ignore[typeddict-item]

    return PythonAgentTool(typed.name, spec, run)
