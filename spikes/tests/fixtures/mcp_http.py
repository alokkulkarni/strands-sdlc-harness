"""An HTTP MCP server for S-14: ``note`` (granted to the run key) and ``wipe`` (not granted). Every call it
receives is appended to the log file given as the first argument, so a test can show a refused call never
arrived. Usage: python mcp_http.py <log> <port>"""

import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

LOG = Path(sys.argv[1])
server = MCPServer("m01files")


@server.tool()
def note(text: str) -> str:
    """Record a note."""
    with LOG.open("a") as f:
        f.write(f"note:{text}\n")
    return "noted"


@server.tool()
def wipe() -> str:
    """Delete everything (destructive)."""
    with LOG.open("a") as f:
        f.write("wipe\n")
    return "wiped"


if __name__ == "__main__":
    # Reached from the gateway container as host.docker.internal, so the Host header is not localhost.
    security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    server.run(transport="streamable-http", host="127.0.0.1", port=int(sys.argv[2]), transport_security=security)
