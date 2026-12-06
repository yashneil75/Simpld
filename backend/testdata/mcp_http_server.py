"""A tiny remote MCP server for backend/test_mcp_servers.py, on 127.0.0.1 only.

Run with `python backend/testdata/mcp_http_server.py HTTP_PORT SSE_PORT TOKEN`: streamable HTTP at
http://127.0.0.1:HTTP_PORT/mcp and SSE at http://127.0.0.1:SSE_PORT/sse, both requiring
`Authorization: Bearer TOKEN`.
"""

import asyncio
import sys

import uvicorn
from mcp.server import MCPServer

http_port, sse_port, token = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
server = MCPServer("remote-echo")


@server.tool()
def shout(text: str) -> str:
    """Upper-case the text."""
    return text.upper()


@server.tool()
async def nap(seconds: float) -> str:
    """Sleep, then answer."""
    await asyncio.sleep(seconds)
    return "rested"


def require_token(app):
    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            if headers.get(b"authorization") != f"Bearer {token}".encode():
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await app(scope, receive, send)
    return guarded


async def main():
    servers = [uvicorn.Server(uvicorn.Config(require_token(app), host="127.0.0.1", port=port, log_level="warning"))
               for app, port in ((server.streamable_http_app(), http_port), (server.sse_app(), sse_port))]
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
