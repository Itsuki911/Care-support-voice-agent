"""単発 MCP クライアント。Windows の subprocess を別プロセスで扱う。"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def invoke(arguments: dict) -> dict:
    server = Path(__file__).with_name("calendar_mcp_server.py")
    parameters = StdioServerParameters(command=sys.executable, args=[str(server)])
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("list_calendar_events", arguments)
            if result.isError:
                raise RuntimeError("Calendar MCP ツールの実行に失敗しました。")
            if not isinstance(result.structuredContent, dict):
                raise RuntimeError("Calendar MCP サーバーの応答が不正です。")
            return result.structuredContent


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        print(json.dumps(asyncio.run(invoke(data)), ensure_ascii=False))
    except Exception:
        print("Calendar MCP の呼び出しに失敗しました。", file=sys.stderr)
        raise SystemExit(1)
