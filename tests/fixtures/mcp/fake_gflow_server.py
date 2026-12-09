"""A tiny stdio MCP server standing in for `gflow mcp run` in bridge tests."""
import os
import sys

from mcp.server.mcpserver import MCPServer

server = MCPServer(name="fake-gflow")


@server.tool(description="Echo back with the server pid.")
def gflow_echo(text: str) -> str:
    return f"{text}|pid={os.getpid()}"


@server.tool(description="Exit the server process (simulates a crash).")
def gflow_crash() -> str:
    os._exit(3)


if __name__ == "__main__":
    server.run("stdio")
