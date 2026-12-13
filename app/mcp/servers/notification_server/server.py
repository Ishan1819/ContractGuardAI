import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from app.database.repository import ContractRepository

from .services import NotificationService
from .tools import register_tools


PROJECT_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("contractguard.notification_server")


def get_database_path() -> Path:
    configured = os.getenv("CONTRACTGUARD_DB_PATH", "storage/data.db")
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def create_server() -> MCPServer:
    server = MCPServer(
        name="notification-mcp",
        title="ContractGuard Notification MCP Server",
        version="0.4.0",
        description="SMTP or console reminder delivery with approval and deduplication.",
    )
    repository = ContractRepository(get_database_path())
    service = NotificationService(repository)
    register_tools(server, service)
    logger.info("Notification server initialized with database %s", repository.database_path)
    return server


async def main() -> None:
    server = create_server()
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
