from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agents.orchestrator import ContractGuardOrchestrator
from app.api.routes import calendar, contracts, dashboard, obligations, notifications
from app.mcp.client.manager import MCPManager


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@asynccontextmanager
async def lifespan(app: FastAPI):
    manager = MCPManager(project_root=PROJECT_ROOT)
    await manager.connect_all()
    app.state.mcp_manager = manager
    app.state.orchestrator = ContractGuardOrchestrator(manager)
    try:
        yield
    finally:
        await manager.close()


app = FastAPI(
    title="ContractGuard AI",
    version="0.8.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "phase": 8}


app.include_router(contracts.router)
app.include_router(dashboard.router)
app.include_router(obligations.router)
app.include_router(notifications.router)
app.include_router(calendar.router)
app.mount(
    "/assets",
    StaticFiles(directory=PROJECT_ROOT / "frontend"),
    name="assets",
)


@app.get("/", include_in_schema=False)
async def frontend() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "index.html")
