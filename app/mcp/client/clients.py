import argparse
import asyncio
import json
import sys
from typing import Any

from mcp.shared.exceptions import MCPError

from .manager import MCPConnectionError, MCPManager


def print_discovery(manager: MCPManager) -> None:
    print("\nDiscovered ContractGuard MCP tools:")
    for server_name in (
        "contract",
        "document",
        "notification",
        "google_calendar",
    ):
        print(f"\n[{server_name}]")
        for tool in manager.get_tools(server_name).values():
            print(f"- {tool.name}: {tool.description or '(no description)'}")
            print("  Input schema:")
            print(json.dumps(tool.input_schema, indent=2))


async def run_client(
    server_name: str | None,
    tool_name: str | None,
    raw_arguments: str | None,
) -> int:
    async with MCPManager() as manager:
        print_discovery(manager)

        if server_name is None and tool_name is None:
            return 0
        if server_name is None:
            print("A --server value is required with --tool.", file=sys.stderr)
            return 2
        if tool_name is None:
            print("A --tool value is required with --server.", file=sys.stderr)
            return 2

        try:
            arguments: dict[str, Any] = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            print(f"Arguments must be valid JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(arguments, dict):
            print("Tool arguments must be a JSON object.", file=sys.stderr)
            return 2

        try:
            result = await manager.call_tool(
                server_name,
                tool_name,
                arguments,
            )
        except (MCPError, MCPConnectionError) as exc:
            print(f"MCP tool error: {exc}", file=sys.stderr)
            return 1
        print("\nTool result:")
        print(json.dumps(result, indent=2, default=str))
        return 1 if result["is_error"] else 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Connect dynamically to all ContractGuard MCP servers."
    )
    parser.add_argument(
        "--server",
        choices=("contract", "document", "notification", "google_calendar"),
    )
    parser.add_argument("--tool")
    parser.add_argument("--arguments")
    parsed = parser.parse_args()
    if parsed.arguments is not None and parsed.tool is None:
        parser.error("--arguments can only be used together with --tool")

    try:
        exit_code = asyncio.run(
            run_client(parsed.server, parsed.tool, parsed.arguments)
        )
    except (MCPError, OSError, TimeoutError) as exc:
        print(f"MCP connection error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
