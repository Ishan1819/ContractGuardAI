from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.api.tool_response import (
    payload_from_tool_result,
    tool_error_message,
)


router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
async def summary(request: Request) -> dict[str, Any]:
    manager = request.app.state.mcp_manager
    contracts: list[dict[str, Any]] = []
    offset = 0
    while True:
        contract_result = await manager.call_tool(
            "contract",
            "list_contracts",
            {"limit": 500, "offset": offset},
        )
        if contract_result["is_error"]:
            raise HTTPException(
                status_code=502,
                detail=tool_error_message(
                    contract_result,
                    "Contract list could not be loaded",
                ),
            )
        page = payload_from_tool_result(contract_result).get("contracts", [])
        contracts.extend(page)
        if len(page) < 500:
            break
        offset += len(page)

    obligations_result = await manager.call_tool(
        "contract",
        "get_all_obligations",
        {"limit": 5000, "offset": 0},
    )
    deadlines_result = await manager.call_tool(
        "contract",
        "get_upcoming_deadlines",
        {"within_days": 60, "include_overdue": True},
    )
    pending_result = await manager.call_tool(
        "notification",
        "get_pending_notifications",
        {"limit": 500},
    )
    for result, fallback in (
        (obligations_result, "Obligations could not be loaded"),
        (deadlines_result, "Renewals could not be loaded"),
        (pending_result, "Pending notifications could not be loaded"),
    ):
        if result["is_error"]:
            raise HTTPException(
                status_code=502,
                detail=tool_error_message(result, fallback),
            )

    today = date.today().isoformat()
    obligation_items = payload_from_tool_result(
        obligations_result
    ).get("obligations", [])
    deadline_items = payload_from_tool_result(
        deadlines_result
    ).get("deadlines", [])
    pending_notifications = payload_from_tool_result(
        pending_result
    ).get("notifications", [])
    upcoming_renewals = [
        item
        for item in deadline_items
        if item.get("deadline_type") == "renewal"
        and item.get("due_date", "") >= today
    ]
    overdue_obligations = [
        item
        for item in obligation_items
        if item.get("status") != "completed"
        and (
            item.get("status") == "overdue"
            or (
                item.get("due_date")
                and item["due_date"] < today
            )
        )
    ]
    pending_obligations = [
        item
        for item in obligation_items
        if item.get("status") in {"pending", "in_progress"}
        and item not in overdue_obligations
    ]

    return {
        "total_contracts": len(contracts),
        "active_contracts": sum(
            contract.get("status") == "active" for contract in contracts
        ),
        "upcoming_renewal_count": len(upcoming_renewals),
        "pending_obligation_count": len(pending_obligations),
        "overdue_obligation_count": len(overdue_obligations),
        "pending_notification_count": len(pending_notifications),
        "upcoming_renewals": upcoming_renewals[:10],
        "overdue_obligations": overdue_obligations[:10],
    }
