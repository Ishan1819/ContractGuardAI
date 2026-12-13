import os
from pathlib import Path
import asyncio
import tempfile

import pytest

from app.mcp.client.manager import MCPManager


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_manager_discovers_all_four_servers_and_thirty_tools() -> None:
    async def scenario() -> dict[str, int]:
        with tempfile.TemporaryDirectory() as temporary_directory:
            environment = os.environ.copy()
            environment["CONTRACTGUARD_DB_PATH"] = str(
                Path(temporary_directory) / "phase5.db"
            )
            async with MCPManager(
                project_root=PROJECT_ROOT,
                environment=environment,
            ) as manager:
                return {
                    server_name: len(manager.get_tools(server_name))
                    for server_name in (
                        "contract",
                        "document",
                        "notification",
                        "google_calendar",
                    )
                }

    counts = asyncio.run(scenario())
    assert counts == {
        "contract": 10,
        "document": 6,
        "notification": 6,
        "google_calendar": 8,
    }


def test_manager_calls_contract_and_notification_tools() -> None:
    async def scenario() -> tuple[dict, dict, dict]:
        with tempfile.TemporaryDirectory() as temporary_directory:
            environment = os.environ.copy()
            environment["CONTRACTGUARD_DB_PATH"] = str(
                Path(temporary_directory) / "phase5-calls.db"
            )
            environment.pop("SMTP_HOST", None)
            async with MCPManager(
                project_root=PROJECT_ROOT,
                environment=environment,
            ) as manager:
                saved = await manager.call_tool(
                    "contract",
                    "save_contract",
                    {
                        "contract_name": "MCP Integration Agreement",
                        "client_or_vendor": "Example Vendor",
                    },
                )
                listed = await manager.call_tool(
                    "contract",
                    "list_contracts",
                    {"limit": 10},
                )
                notification = await manager.call_tool(
                    "notification",
                    "create_notification",
                    {
                        "notification_data": {
                            "duplicate_key": "phase5:test",
                            "recipient": "ops@example.com",
                            "subject": "Phase 5 reminder",
                            "body": "The integration test completed.",
                        }
                    },
                )
                return saved, listed, notification

    saved, listed, notification = asyncio.run(scenario())
    assert saved["is_error"] is False
    assert listed["is_error"] is False
    assert notification["is_error"] is False


def test_manager_reports_unknown_tool() -> None:
    async def scenario() -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            environment = os.environ.copy()
            environment["CONTRACTGUARD_DB_PATH"] = str(
                Path(temporary_directory) / "phase5-errors.db"
            )
            async with MCPManager(
                project_root=PROJECT_ROOT,
                environment=environment,
            ) as manager:
                with pytest.raises(RuntimeError, match="not available"):
                    await manager.call_tool(
                        "contract",
                        "not_a_real_tool",
                        {},
                    )

    asyncio.run(scenario())
