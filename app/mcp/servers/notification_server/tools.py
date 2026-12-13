from typing import Annotated, Any
import smtplib

from mcp.server.mcpserver import MCPServer
from pydantic import Field, ValidationError

from .models import (
    CreateNotificationInput,
    DeleteNotificationInput,
    MarkReminderSentInput,
    NotificationHistoryInput,
    PendingNotificationsInput,
    SendEmailReminderInput,
)
from .services import NotificationService


def register_tools(server: MCPServer, service: NotificationService) -> None:
    @server.tool(
        name="send_email_reminder",
        description="Send or console-print an approved reminder, then mark it sent.",
    )
    def send_email_reminder(
        notification_id: Annotated[str, Field(min_length=1, max_length=200)],
        approved: bool = False,
    ) -> dict:
        try:
            result = service.send_email_reminder(
                SendEmailReminderInput(
                    notification_id=notification_id,
                    approved=approved,
                )
            )
            return {"success": True, "notification": result}
        except (LookupError, PermissionError, ValidationError, ValueError, OSError, smtplib.SMTPException) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_pending_notifications",
        description="Retrieve pending reminder notifications.",
    )
    def get_pending_notifications(
        contract_id: Annotated[str | None, Field(max_length=200)] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> dict:
        try:
            items = service.get_pending_notifications(
                PendingNotificationsInput(contract_id=contract_id, limit=limit)
            )
            return {"success": True, "count": len(items), "notifications": items}
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="mark_reminder_sent",
        description="Mark a notification as sent with an optional timestamp.",
    )
    def mark_reminder_sent(
        notification_id: Annotated[str, Field(min_length=1, max_length=200)],
        sent_at: Annotated[str | None, Field(max_length=50)] = None,
    ) -> dict:
        try:
            notification = service.mark_reminder_sent(
                MarkReminderSentInput(
                    notification_id=notification_id,
                    sent_at=sent_at,
                )
            )
            return {"success": True, "notification": notification}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="get_notification_history",
        description="Retrieve sent, pending, or failed notification history.",
    )
    def get_notification_history(
        contract_id: Annotated[str | None, Field(max_length=200)] = None,
        status: str | None = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 100,
    ) -> dict:
        try:
            items = service.get_notification_history(
                NotificationHistoryInput(
                    contract_id=contract_id,
                    status=status,
                    limit=limit,
                )
            )
            return {"success": True, "count": len(items), "notifications": items}
        except (ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="create_notification",
        description="Create a deduplicated pending notification for a contract.",
    )
    def create_notification(
        contract_id: Annotated[str | None, Field(max_length=200)] = None,
        notification_data: dict[str, Any] | None = None,
    ) -> dict:
        try:
            notification = service.create_notification(
                CreateNotificationInput(
                    contract_id=contract_id,
                    notification_data=notification_data or {},
                )
            )
            return {"success": True, "notification": notification}
        except (LookupError, ValidationError, ValueError) as exc:
            raise ValueError(str(exc)) from exc

    @server.tool(
        name="delete_notification",
        description=(
            "Hide a pending or sent reminder from notification lists after explicit "
            "approval. A sent email cannot be recalled."
        ),
    )
    def delete_notification(
        notification_id: Annotated[str, Field(min_length=1, max_length=200)],
        approved: bool = False,
    ) -> dict:
        try:
            notification = service.delete_notification(
                DeleteNotificationInput(
                    notification_id=notification_id,
                    approved=approved,
                )
            )
            return {"success": True, "notification": notification}
        except (
            LookupError,
            PermissionError,
            ValidationError,
            ValueError,
        ) as exc:
            raise ValueError(str(exc)) from exc
