from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.tool_response import (
    payload_from_tool_result,
    tool_error_message,
)


router = APIRouter(prefix="/calendar", tags=["calendar"])


class CalendarAssistantRequest(BaseModel):
    request: str = Field(min_length=2, max_length=5000)
    contract_id: str | None = Field(default=None, max_length=200)
    calendar_id: str | None = Field(default=None, max_length=256)
    calendar_action: dict[str, Any] | None = None
    approved: bool = False


@router.get("/events")
async def get_calendar_events(
    request: Request,
    start_date: str | None = None,
    end_date: str | None = None,
    calendar_id: str | None = None,
    max_results: int = Query(default=100, ge=1, le=250),
) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "google_calendar",
        "get_calendar_events",
        {
            "start_date": start_date,
            "end_date": end_date,
            "calendar_id": calendar_id,
            "max_results": max_results,
        },
    )
    if result["is_error"]:
        raise HTTPException(
            status_code=502,
            detail=tool_error_message(
                result,
                "Google Calendar events could not be loaded",
            ),
        )
    return payload_from_tool_result(result)


@router.get("/events/{event_id}")
async def get_event_details(
    request: Request,
    event_id: str,
    calendar_id: str | None = None,
) -> dict[str, Any]:
    result = await request.app.state.mcp_manager.call_tool(
        "google_calendar",
        "get_event_details",
        {"event_id": event_id, "calendar_id": calendar_id},
    )
    if result["is_error"]:
        raise HTTPException(
            status_code=404,
            detail=tool_error_message(result, "Calendar event was not found"),
        )
    return payload_from_tool_result(result)


@router.post("/assistant")
async def calendar_assistant(
    request: Request,
    payload: CalendarAssistantRequest,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "intent": "calendar_management",
        "request": payload.request,
        "contract_id": payload.contract_id,
        "calendar_id": payload.calendar_id,
        "calendar_approved": payload.approved,
    }
    if payload.calendar_action is not None:
        state["calendar_action"] = payload.calendar_action
    return dict(await request.app.state.orchestrator.run(state))
