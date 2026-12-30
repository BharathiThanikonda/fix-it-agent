"""Shares the read-only tools with other AI apps, using MCP.

The tools themselves live in tools.py. apply_fix is left out on purpose: it needs a
person at the keyboard to approve it, and there is no keyboard here.

The other app starts this file by itself:  .venv/bin/python mcp_server.py
"""

import asyncio
import json

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from tools import TOOLS, run_tool


async def list_tools(context, params):
    """The other app asks: which tools do you have?"""
    return types.ListToolsResult(tools=[
        types.Tool(
            name=tool["name"],
            description=tool["description"],
            input_schema=tool["parameters"],
            annotations=types.ToolAnnotations(read_only_hint=True),
        )
        for tool in TOOLS
    ])


async def call_tool(context, params):
    """The other app asks: please run this tool."""
    # In a separate thread, so a slow kubectl doesn't block other requests
    result = await asyncio.to_thread(run_tool, params.name, params.arguments or {}, TOOLS)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result))],
        is_error="error" in result,
    )


async def main():
    server = Server("fix-it-tools", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
