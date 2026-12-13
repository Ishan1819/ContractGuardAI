from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel


router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationApprovalRequest(BaseModel):
    approved: bool


@router.get("/pending")
async def pending(request: Request, limit: int = 50) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "notification",
        "get_pending_notifications",
        {"limit": limit},
    )
    if result["is_error"]:
        raise HTTPException(status_code=502, detail="Notification tool failed")
    return result


@router.get("/history")
async def history(
    request: Request,
    status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "notification",
        "get_notification_history",
        {"status": status, "limit": limit},
    )
    if result["is_error"]:
        raise HTTPException(status_code=502, detail="Notification tool failed")
    return result


@router.post("/{notification_id}/send")
async def send(
    request: Request,
    notification_id: str,
    payload: NotificationApprovalRequest,
) -> dict[str, Any]:
    if not payload.approved:
        raise HTTPException(
            status_code=403,
            detail="Human approval is required before sending",
        )
    result = await request.app.state.mcp_manager.call_tool(
        "notification",
        "send_email_reminder",
        {"notification_id": notification_id, "approved": True},
    )
    if result["is_error"]:
        raise HTTPException(status_code=422, detail="Reminder could not be sent")
    return result


@router.delete("/{notification_id}")
async def delete(
    request: Request,
    notification_id: str,
    payload: NotificationApprovalRequest,
) -> dict[str, Any]:
    if not payload.approved:
        raise HTTPException(
            status_code=403,
            detail="Human approval is required before deleting a reminder",
        )
    result = await request.app.state.mcp_manager.call_tool(
        "notification",
        "delete_notification",
        {"notification_id": notification_id, "approved": True},
    )
    if result["is_error"]:
        raise HTTPException(
            status_code=422,
            detail="Reminder could not be deleted",
        )
    return result
