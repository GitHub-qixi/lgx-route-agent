"""Small boundary around the official stdio client. No shell interpolation."""

import asyncio
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Protocol

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class PlanningError(Exception):
    """The caller needs to correct input or a tool failed."""


class Tools(Protocol):
    async def call(self, name: str, args: dict[str, object]) -> dict[str, object]: ...


class MCPTools:
    def __init__(self, session: ClientSession) -> None:
        self.session = session

    async def call(self, name: str, args: dict[str, object]) -> dict[str, object]:
        result = await self.session.call_tool(
            name, args, read_timeout_seconds=timedelta(seconds=8)
        )
        if result.isError or result.structuredContent is None:
            raise PlanningError(f"{name} 调用失败。请检查地点、封路编号和服务版本。")
        return result.structuredContent


@asynccontextmanager
async def connect(server: str, network: str | None = None) -> AsyncIterator[MCPTools]:
    path = shutil.which(server)
    if not path:
        raise PlanningError(f"没有找到 {server}。请安装 lgx-route-mcp 或用 --server 指定路径。")
    args = ["-network", network] if network else []
    params = StdioServerParameters(command=path, args=args)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        async with asyncio.timeout(12):
            await session.initialize()
            available = {tool.name for tool in (await session.list_tools()).tools}
        if not {"search_places", "plan_route"} <= available:
            raise PlanningError("MCP 服务没有提供 search_places 和 plan_route。")
        yield MCPTools(session)
