"""A tiny "other app" that uses our tools through MCP.

Run:  .venv/bin/python try_mcp.py
"""

import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

SERVER = Path(__file__).with_name("mcp_server.py")


async def main():
    # Starts mcp_server.py and talks to it, as any MCP app would
    async with Client(StdioServerParameters(command=sys.executable, args=[str(SERVER)])) as client:
        print("Tools on offer:")
        for tool in (await client.list_tools()).tools:
            print(f"  {tool.name}: {tool.description}")

        for name, args in [
            ("get_status", {"app": "demo"}),
            ("get_status", {"app": "some-other-app"}),
            ("apply_fix", {"app": "demo", "fix": "restart", "reason": "testing"}),
        ]:
            result = await client.call_tool(name, args)
            print(f"\n{name} {args}\n  error: {result.is_error}")
            for part in result.content:
                print(f"  {getattr(part, 'text', part)}")


if __name__ == "__main__":
    asyncio.run(main())
