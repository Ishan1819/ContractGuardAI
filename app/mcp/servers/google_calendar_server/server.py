import asyncio
import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from app.database.repository import ContractRepository

from .auth import load_calendar_credentials
from .config import CalendarConfig, load_calendar_config
from .services import CalendarService
from .tools import register_tools


PROJECT_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("contractguard.google_calendar_server")


class AuthenticatedCalendarAPI:
    def __init__(self, config: CalendarConfig) -> None:
        self.config = config
        self._api: Any | None = None

    def _service(self) -> Any:
        if self._api is None:
            from googleapiclient.discovery import build

            credentials = load_calendar_credentials(self.config)
            self._api = build(
                "calendar",
                "v3",
                credentials=credentials,
                cache_discovery=False,
            )
        return self._api

    def events(self) -> Any:
        return self._service().events()

    def freebusy(self) -> Any:
        return self._service().freebusy()


def get_database_path() -> Path:
    configured = os.getenv("CONTRACTGUARD_DB_PATH", "storage/data.db")
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def create_server(
    calendar_service: CalendarService | None = None,
    repository: ContractRepository | None = None,
) -> MCPServer:
    server = MCPServer(
        name="google-calendar-mcp",
        title="ContractGuard Google Calendar MCP Server",
        version="0.1.0",
        description=(
            "Google Calendar event management using the existing local OAuth "
            "configuration and ContractGuard SQLite event tracking."
        ),
    )
    event_repository = repository or ContractRepository(get_database_path())
    service = calendar_service
    if service is None:
        config = load_calendar_config()
        service = CalendarService(
            api=AuthenticatedCalendarAPI(config),
            repository=event_repository,
            calendar_id=config.calendar_id,
            time_zone=config.time_zone,
        )
    register_tools(server, service)
    logger.info(
        "Google Calendar MCP server initialized with database %s",
        event_repository.database_path,
    )
    return server


async def main() -> None:
    server = create_server()
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
