import argparse
import asyncio
import json
import sys
from typing import Any

from mcp.shared.exceptions import MCPError

from .manager import MCPConnectionError, MCPManager


async def run_client(tool_name: str | None, raw_arguments: str | None) -> int:
    async with MCPManager() as manager:
        tools = manager.get_tools("google_calendar")
        print("Discovered Google Calendar MCP tools:")
        for tool in tools.values():
            print(f"- {tool.name}: {tool.description or '(no description)'}")
            print("  Input schema:")
            print(json.dumps(tool.input_schema, indent=2))

        if tool_name is None:
            return 0
        if tool_name not in tools:
            print(f"Unknown Google Calendar tool: {tool_name}", file=sys.stderr)
            return 2
        try:
            arguments: Any = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            print(f"Arguments must be valid JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(arguments, dict):
            print("Tool arguments must be a JSON object.", file=sys.stderr)
            return 2

        result = await manager.call_tool(
            "google_calendar",
            tool_name,
            arguments,
        )
        print(json.dumps(result, indent=2, default=str))
        return 1 if result["is_error"] else 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Discover and call Google Calendar tools over MCP."
    )
    parser.add_argument("--tool")
    parser.add_argument("--arguments")
    parsed = parser.parse_args()
    if parsed.arguments is not None and parsed.tool is None:
        parser.error("--arguments can only be used together with --tool")
    try:
        result = asyncio.run(run_client(parsed.tool, parsed.arguments))
    except (MCPError, MCPConnectionError, OSError, TimeoutError) as exc:
        print(f"Google Calendar MCP error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(result)


if __name__ == "__main__":
    main()
