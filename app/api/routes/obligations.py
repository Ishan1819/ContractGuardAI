from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel


router = APIRouter(prefix="/obligations", tags=["obligations"])


class ObligationStatusRequest(BaseModel):
    status: str


@router.get("")
async def get_obligations(
    request: Request,
    contract_id: str | None = None,
    status: str | None = None,
    limit: int = 5000,
    offset: int = 0,
) -> dict[str, Any]:
    if contract_id:
        result = await request.app.state.mcp_manager.call_tool(
            "contract",
            "get_contract_obligations",
            {"contract_id": contract_id, "status": status},
        )
    else:
        result = await request.app.state.mcp_manager.call_tool(
            "contract",
            "get_all_obligations",
            {"status": status, "limit": limit, "offset": offset},
        )
    if result["is_error"]:
        raise HTTPException(status_code=404, detail="Obligations unavailable")
    return result


@router.patch("/{obligation_id}/status")
async def update_obligation(
    request: Request,
    obligation_id: str,
    payload: ObligationStatusRequest,
) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "contract",
        "update_obligation_status",
        {"obligation_id": obligation_id, "status": payload.status},
    )
    if result["is_error"]:
        raise HTTPException(status_code=422, detail="Obligation status update failed")
    return result


@router.get("/deadlines/upcoming")
async def upcoming_deadlines(
    request: Request,
    within_days: int = 30,
    include_overdue: bool = False,
) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "contract",
        "get_upcoming_deadlines",
        {
            "within_days": within_days,
            "include_overdue": include_overdue,
        },
    )
    if result["is_error"]:
        raise HTTPException(status_code=502, detail="Deadline tool failed")
    return result
