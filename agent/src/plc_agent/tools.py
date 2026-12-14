"""MCP client of the agent: one stdio session per server, opened on first use.

The agent never touches the engineering software except through these typed tools. The platform
servers are started only when a request needs them, because each one opens TIA Portal or
Studio 5000.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import Client, StdioServerParameters

from plc_agent import config as agent_config
from plc_agent import messages
from plc_agent.core import ToolError

# A platform call opens the engineering software and can take minutes.
DEFAULT_CALL_TIMEOUT_S = 1800.0
TIA_PASSWORD = "PLC_TIA_CPU_PASSWORD"


def default_servers(config: Mapping[str, Any], root: Path) -> dict[str, StdioServerParameters]:
    """The three server processes: mcp-dominio (Python) and the two built C# executables.

    The session options of ``plc-agent.toml`` reach the platform servers as environment
    variables; the CPU password goes to mcp-tia only.
    """
    session = config.get("session", {})
    build = config.get("servers", {}).get("build", "Debug")
    platform_env = {
        **os.environ,
        "PLC_SESSION_TIMEOUT_S": str(session.get("timeout_seconds", 180)),
        "PLC_SESSION_RETRIES": str(session.get("retries", 2)),
    }
    platform_env.pop(TIA_PASSWORD, None)
    tia_env = dict(platform_env)
    password = agent_config.secret(dict(config), TIA_PASSWORD)
    if password:
        tia_env[TIA_PASSWORD] = password
    domain_env = {key: value for key, value in os.environ.items() if key != TIA_PASSWORD}
    servers = root / "servers"
    return {
        "dominio": StdioServerParameters(
            command=sys.executable, args=["-m", "mcp_dominio"], env=domain_env
        ),
        "tia": StdioServerParameters(
            command=str(
                servers / "tia" / "PlcMcp.Tia" / "bin" / build / "net48" / "PlcMcp.Tia.exe"
            ),
            args=[],
            env=tia_env,
        ),
        "logix": StdioServerParameters(
            command=str(
                servers / "logix" / "PlcMcp.Logix" / "bin" / build / "net8.0" / "PlcMcp.Logix.exe"
            ),
            args=[],
            env=platform_env,
        ),
    }


class McpToolBox:
    """Calls tools by server name. Use it as an async context manager."""

    def __init__(
        self, servers: Mapping[str, Any], call_timeout_s: float = DEFAULT_CALL_TIMEOUT_S
    ) -> None:
        self._servers = dict(servers)
        self._timeout = call_timeout_s
        self._clients: dict[str, Client] = {}
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> McpToolBox:
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._clients.clear()
        await self._stack.aclose()

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call ``tool`` on ``server`` and return its JSON output; ``ToolError`` when it fails."""
        client = await self._client(server, tool)
        try:
            result = await client.call_tool(tool, arguments, read_timeout_seconds=self._timeout)
        except Exception as error:  # the server died, timed out or rejected the call
            raise ToolError(
                self._failure(server, tool, f"{type(error).__name__}: {error}")
            ) from error
        text = next((block.text for block in result.content if block.type == "text"), "")
        if result.is_error:
            raise ToolError(self._failure(server, tool, text))
        try:
            return json.loads(text)
        except json.JSONDecodeError as error:
            raise ToolError(self._failure(server, tool, "la salida no es JSON")) from error

    async def _client(self, server: str, tool: str) -> Client:
        if server in self._clients:
            return self._clients[server]
        if server not in self._servers:
            raise ToolError(self._failure(server, tool, "servidor MCP desconocido"))
        target = self._servers[server]
        command = getattr(target, "command", None)
        if command and os.path.sep in command and not Path(command).is_file():
            raise ToolError(
                self._failure(
                    server, tool, f"no existe {command}; ejecute dotnet build PlcMcp.slnx"
                )
            )
        try:
            client = await self._stack.enter_async_context(Client(target))
        except Exception as error:
            raise ToolError(
                self._failure(server, tool, f"{type(error).__name__}: {error}")
            ) from error
        self._clients[server] = client
        return client

    @staticmethod
    def _failure(server: str, tool: str, detail: str) -> str:
        return messages.TOOL_FAILED.format(tool=tool, server=server, detail=detail)
