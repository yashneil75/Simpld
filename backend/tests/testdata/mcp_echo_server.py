"""A tiny MCP server over stdio for backend/test_mcp_servers.py.

Run with `python backend/testdata/mcp_echo_server.py [--exit-now] [--spawn-child PIDFILE]`.
"""

import asyncio
import base64
import os
import subprocess
import sys
import time

import mcp_types as types
from mcp.server import MCPServer
from mcp.server.mcpserver import Context

if "--exit-now" in sys.argv:
    print("echo server: refusing to start (test)", file=sys.stderr, flush=True)
    sys.exit(3)

if "--spawn-child" in sys.argv:
    # A grandchild that would outlive a naive kill, like node under npx.cmd.
    pid_file = sys.argv[sys.argv.index("--spawn-child") + 1]
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with open(pid_file, "w") as handle:
        handle.write(str(child.pid))

print("echo server: starting", file=sys.stderr, flush=True)

server = MCPServer("echo", instructions="Echo server used by Simpld's tests.\x07 Be nice.")


@server.tool(title="Echo text")
def echo(text: str) -> str:
    """Return the text unchanged."""
    return text


@server.tool()
def add(a: int, b: int) -> str:
    """Add two whole numbers."""
    return str(a + b)


@server.tool()
def describe(flag: bool, items: list[int], options: dict, ratio: float | None = None) -> str:
    """Report the Python types the server received."""
    return f"{flag!r} {items!r} {options!r} {ratio!r}"


@server.tool()
def fail(message: str) -> str:
    """Always fails."""
    raise ValueError(message)


@server.tool()
def picture() -> types.CallToolResult:
    """Return an image, a resource link and some text."""
    pixel = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode()
    return types.CallToolResult(content=[
        types.TextContent(type="text", text="Here is a picture."),
        types.ImageContent(type="image", data=pixel, mime_type="image/png"),
        types.ResourceLink(type="resource_link", uri="file:///tmp/picture.png", name="picture"),
    ])


@server.tool()
def structured() -> types.CallToolResult:
    """Return structured content only."""
    return types.CallToolResult(content=[], structured_content={"answer": 42})


@server.tool()
def big(size: int) -> str:
    """Return `size` characters."""
    return "x" * size


@server.tool()
async def slow(seconds: float) -> str:
    """Sleep, then answer."""
    await asyncio.sleep(seconds)
    return "done"


@server.tool(name="weird.name with spaces")
def weird() -> str:
    """A tool whose name needs sanitising."""
    return "weird"


@server.tool(name="weird_name_with_spaces")
def weird_clash() -> str:
    """Clashes with the sanitised name above."""
    return "clash"


@server.tool(name="a" * 80)
def long_name() -> str:
    """A tool whose name is too long."""
    return "long"


@server.tool()
async def grow(ctx: Context) -> str:
    """Add a new tool and tell the client the tool list changed."""
    def extra() -> str:
        """Added at runtime."""
        return "extra"
    server.add_tool(extra, name="extra")
    if ctx.protocol_version in ("2026-07-28",):
        await ctx.notify_tools_changed()
    else:
        await ctx.session.send_tool_list_changed()
    return "grown"


@server.tool()
def crash() -> str:
    """Exit the server process abruptly."""
    print("echo server: crashing on purpose", file=sys.stderr, flush=True)
    os._exit(7)  # sys.exit in a worker thread would not stop the server


if __name__ == "__main__":
    server.run("stdio")
