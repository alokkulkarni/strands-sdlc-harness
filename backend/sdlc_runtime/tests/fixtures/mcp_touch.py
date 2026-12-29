"""A one-tool stdio MCP server for the builder's S-02 cases (ported from spikes/tests/fixtures): ``touch`` creates the file it is given."""

from pathlib import Path

from mcp.server.mcpserver import MCPServer

server = MCPServer("touch")


@server.tool()
def touch(path: str) -> str:
    """Create an empty file at ``path``."""
    Path(path).touch()
    return f"created {path}"


if __name__ == "__main__":
    server.run()
