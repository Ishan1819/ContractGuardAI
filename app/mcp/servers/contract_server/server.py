import asyncio
import logging
from pathlib import Path
import os

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from app.database.repository import ContractRepository

from .services import ContractService
from .tools import register_tools


PROJECT_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("contractguard.contract_server")


def get_database_path() -> Path:
    configured = os.getenv("CONTRACTGUARD_DB_PATH", "storage/data.db")
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def create_server() -> MCPServer:
    server = MCPServer(
        name="contract-management-mcp",
        title="ContractGuard Contract Management MCP Server",
        version="0.2.0",
        description="SQLite-backed contract records, obligations, deadlines, and versions.",
    )
    repository = ContractRepository(get_database_path())
    service = ContractService(repository)
    register_tools(server, service)
    logger.info("Contract database initialized at %s", repository.database_path)
    return server


async def main() -> None:
    server = create_server()
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
