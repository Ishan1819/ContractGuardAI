import smtplib
import os
from email.message import EmailMessage
from typing import Any

from app.database.repository import ContractRepository

from .models import (
    CreateNotificationInput,
    DeleteNotificationInput,
    MarkReminderSentInput,
    NotificationHistoryInput,
    PendingNotificationsInput,
    SendEmailReminderInput,
)


class NotificationService:
    def __init__(self, repository: ContractRepository) -> None:
        self.repository = repository

    def create_notification(
        self,
        input_data: CreateNotificationInput,
    ) -> dict[str, Any]:
        notification_data = dict(input_data.notification_data)
        if not notification_data.get("recipient"):
            notification_data["recipient"] = os.getenv(
                "NOTIFICATION_DEFAULT_RECIPIENT", ""
            ).strip() or None
        notification_data.setdefault("subject", "ContractGuard reminder")
        notification_data.setdefault("body", "")
        notification_data.setdefault("reminder_type", "general")
        return self.repository.create_notification(
            contract_id=input_data.contract_id,
            notification_data=notification_data,
        )

    def get_pending_notifications(
        self,
        input_data: PendingNotificationsInput,
    ) -> list[dict[str, Any]]:
        return self.repository.get_pending_notifications(
            contract_id=input_data.contract_id,
            limit=input_data.limit,
        )

    def mark_reminder_sent(
        self,
        input_data: MarkReminderSentInput,
    ) -> dict[str, Any]:
        notification = self.repository.mark_reminder_sent(
            input_data.notification_id,
            sent_at=input_data.sent_at,
        )
        if notification is None:
            raise LookupError(
                f"Notification {input_data.notification_id} was not found"
            )
        return notification

    def get_notification_history(
        self,
        input_data: NotificationHistoryInput,
    ) -> list[dict[str, Any]]:
        if input_data.status not in (None, "pending", "sent", "failed", "deleted"):
            raise ValueError("status must be pending, sent, failed, or deleted")
        return self.repository.get_notification_history(
            contract_id=input_data.contract_id,
            status=input_data.status,
            limit=input_data.limit,
        )

    def delete_notification(
        self,
        input_data: DeleteNotificationInput,
    ) -> dict[str, Any]:
        if not input_data.approved:
            raise PermissionError(
                "Deleting a reminder requires approved=true after human review"
            )
        notification = self.repository.delete_notification(
            input_data.notification_id
        )
        if notification is None:
            raise LookupError(
                f"Notification {input_data.notification_id} was not found"
            )
        return notification

    def send_email_reminder(
        self,
        input_data: SendEmailReminderInput,
    ) -> dict[str, Any]:
        if not input_data.approved:
            raise PermissionError(
                "Email sending requires approved=true after human review"
            )

        pending = self.repository.get_pending_notifications(limit=500)
        notification = next(
            (
                item
                for item in pending
                if item["notification_id"] == input_data.notification_id
            ),
            None,
        )
        if notification is None:
            raise LookupError(
                f"Pending notification {input_data.notification_id} was not found"
            )

        data = notification["notification_data"]
        recipient = data.get("recipient")
        subject = data.get("subject", "ContractGuard reminder")
        body = data.get("body", "")
        html_body = data.get("html_body")
        smtp_host = os.getenv("SMTP_HOST", "").strip()
        delivery_channel = "console"

        if smtp_host:
            if not recipient:
                raise ValueError("SMTP delivery requires a notification recipient")
            smtp_from = os.getenv("SMTP_FROM", "").strip()
            if not smtp_from:
                raise ValueError("SMTP_FROM is required when SMTP_HOST is configured")
            message = EmailMessage()
            message["From"] = smtp_from
            message["To"] = recipient
            message["Subject"] = subject
            message.set_content(body)
            if isinstance(html_body, str) and html_body.strip():
                message.add_alternative(html_body, subtype="html")

            port = int(os.getenv("SMTP_PORT", "587"))
            username = os.getenv("SMTP_USERNAME", "").strip()
            password = os.getenv("SMTP_PASSWORD", "")
            use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"
            with smtplib.SMTP(smtp_host, port, timeout=30) as smtp:
                if use_tls:
                    smtp.starttls()
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
            delivery_channel = "smtp"
        else:
            print(
                "\nCONSOLE EMAIL FALLBACK "
                f"(approval={input_data.approved})\n"
                f"To: {recipient or '(not configured)'}\n"
                f"Subject: {subject}\n\n"
                f"{body}\n"
            )

        notification = self.repository.mark_reminder_sent(
            input_data.notification_id,
            delivery_channel=delivery_channel,
        )
        if notification is None:
            raise LookupError(
                f"Notification {input_data.notification_id} was not found"
            )
        return notification
