from __future__ import annotations

import os
import sys
import asyncio
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any
from contextlib import AsyncExitStack

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class DiscoveredTool:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class MCPServerConfig:
    name: str
    module: str
    title: str


SERVER_CONFIGS: tuple[MCPServerConfig, ...] = (
    MCPServerConfig(
        name="contract",
        module="app.mcp.servers.contract_server.server",
        title="Contract Management",
    ),
    MCPServerConfig(
        name="document",
        module="app.mcp.servers.document_server.server",
        title="Document Analysis",
    ),
    MCPServerConfig(
        name="notification",
        module="app.mcp.servers.notification_server.server",
        title="Notification",
    ),
    MCPServerConfig(
        name="google_calendar",
        module="app.mcp.servers.google_calendar_server.server",
        title="Google Calendar",
    ),
)


class MCPConnectionError(RuntimeError):
    pass


class MCPManager:
    def __init__(
        self,
        project_root: str | Path = PROJECT_ROOT,
        environment: dict[str, str] | None = None,
    ) -> None:
        self.project_root = Path(project_root).resolve()
        self.environment = (
            dict(environment) if environment is not None else os.environ.copy()
        )
        self._active: dict[
            str,
            tuple[asyncio.Task[None], asyncio.Queue[dict[str, Any]]],
        ] = {}
        self.tools: dict[str, dict[str, DiscoveredTool]] = {}

    async def connect_all(self) -> None:
        errors: list[str] = []
        for config in SERVER_CONFIGS:
            try:
                await self.connect(config)
            except Exception as exc:
                errors.append(f"{config.title}: {exc}")
        if errors:
            await self.close()
            raise MCPConnectionError(
                "Unable to connect to MCP servers: " + "; ".join(errors)
            )

    async def connect(self, config: MCPServerConfig) -> None:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", config.module],
            cwd=self.project_root,
            env=self.environment,
        )
        ready: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        commands: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        task = asyncio.create_task(
            self._server_worker(config, parameters, ready, commands)
        )
        status = await ready.get()
        if status["success"] is not True:
            await task
            raise MCPConnectionError(str(status["error"]))
        self._active[config.name] = (task, commands)
        self.tools[config.name] = {
            name: DiscoveredTool(
                name=name,
                description=tool["description"],
                input_schema=tool["input_schema"],
            )
            for name, tool in status["tools"].items()
        }

    async def _server_worker(
        self,
        config: MCPServerConfig,
        parameters: StdioServerParameters,
        ready: asyncio.Queue[dict[str, Any]],
        commands: asyncio.Queue[dict[str, Any]],
    ) -> None:
        stack = AsyncExitStack()
        try:
            read_stream, write_stream = await stack.enter_async_context(
                stdio_client(parameters)
            )
            session = await stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            await session.initialize()
            result = await session.list_tools()
            discovered = {
                tool.name: {
                    "description": tool.description or "",
                    "input_schema": dict(tool.input_schema),
                }
                for tool in result.tools
            }
            await ready.put({"success": True, "tools": discovered})

            while True:
                command = await commands.get()
                if command["action"] == "shutdown":
                    await ready.put({"success": True})
                    break
                try:
                    response = await session.call_tool(
                        name=command["tool_name"],
                        arguments=command["arguments"],
                    )
                    await command["response"].put(
                        {
                            "is_error": response.is_error,
                            "content": response.model_dump(mode="json"),
                        }
                    )
                except BaseException as exc:
                    await command["response"].put(
                        {
                            "is_error": True,
                            "content": {
                                "error": str(exc),
                                "error_type": type(exc).__name__,
                            },
                        }
                    )
        except BaseException as exc:
            await ready.put(
                {
                    "success": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
        finally:
            await stack.aclose()

    def get_tools(self, server_name: str) -> dict[str, DiscoveredTool]:
        if server_name not in self.tools:
            raise MCPConnectionError(
                f"Server '{server_name}' is not connected"
            )
        return dict(self.tools[server_name])

    def get_tool(
        self,
        server_name: str,
        tool_name: str,
    ) -> DiscoveredTool:
        tools = self.get_tools(server_name)
        if tool_name not in tools:
            raise MCPConnectionError(
                f"Tool '{tool_name}' is not available on '{server_name}'"
            )
        return tools[tool_name]

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.get_tool(server_name, tool_name)
        if server_name not in self._active:
            raise MCPConnectionError(
                f"Server '{server_name}' is not connected"
            )
        _, commands = self._active[server_name]
        response: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        await commands.put(
            {
                "action": "call",
                "tool_name": tool_name,
                "arguments": arguments or {},
                "response": response,
            }
        )
        return await response.get()

    async def close(self) -> None:
        errors: list[Exception] = []
        for server_name in list(self._active):
            task, commands = self._active.pop(server_name)
            try:
                await commands.put({"action": "shutdown"})
                await asyncio.wait_for(task, timeout=10)
            except BaseException as exc:
                if isinstance(exc, Exception):
                    errors.append(exc)
                if not task.done():
                    task.cancel()
        self.tools.clear()
        if errors:
            raise MCPConnectionError(
                "Error while closing MCP sessions: "
                + "; ".join(str(error) for error in errors)
            )

    async def __aenter__(self) -> "MCPManager":
        await self.connect_all()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()
