"""A tiny stdio MCP server for tests: one read-only tool and one that changes something.

Run: python tests/mcp_echo_server.py
"""

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("echo")


@server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def echo(text: str) -> str:
    """Repeat the text back."""
    return f"echo: {text}"


@server.tool()
def shout(text: str) -> str:
    """Repeat the text back in capitals (treated as a change, for approval tests)."""
    return text.upper()


@server.prompt()
def summarize(topic: str) -> str:
    """Ask for a short summary of a topic."""
    return f"Summarize {topic} in three bullet points."


@server.resource("notes://today")
def today() -> str:
    """Today's notes."""
    return "Buy milk"


if __name__ == "__main__":
    server.run("stdio")
