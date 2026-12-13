import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from app.database.repository import ContractRepository

from .services import DocumentAnalysisService
from .tools import register_tools


PROJECT_ROOT = Path(__file__).resolve().parents[4]
load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("contractguard.document_server")


def get_database_path() -> Path:
    configured = os.getenv("CONTRACTGUARD_DB_PATH", "storage/data.db")
    path = Path(configured)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def create_server() -> MCPServer:
    server = MCPServer(
        name="document-analysis-mcp",
        title="ContractGuard Document Analysis MCP Server",
        version="0.3.0",
        description="PyMuPDF and NVIDIA-backed contract document analysis.",
    )
    repository = ContractRepository(get_database_path())
    service = DocumentAnalysisService(repository)
    register_tools(server, service)
    logger.info("Document server initialized with database %s", repository.database_path)
    return server


async def main() -> None:
    server = create_server()
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(main())
