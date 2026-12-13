import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.notification_agent import NotificationActionAgent
from app.database.repository import ContractRepository
from app.mcp.servers.notification_server.models import (
    CreateNotificationInput,
    DeleteNotificationInput,
    MarkReminderSentInput,
    NotificationHistoryInput,
    PendingNotificationsInput,
    SendEmailReminderInput,
)
from app.mcp.servers.notification_server import services as notification_services
from app.mcp.servers.notification_server.services import NotificationService


def test_create_deduplicate_pending_and_history(tmp_path: Path) -> None:
    service = NotificationService(
        NotificationServiceRepositoryForTest(tmp_path)
    )
    first = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "renewal:contract-1:2027-01-01",
                "recipient": "owner@example.com",
                "subject": "Renewal reminder",
                "body": "This contract renews soon.",
            }
        )
    )
    second = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "renewal:contract-1:2027-01-01",
                "recipient": "owner@example.com",
                "subject": "Renewal reminder",
                "body": "This contract renews soon.",
            }
        )
    )

    assert first["notification_id"] == second["notification_id"]
    pending = service.get_pending_notifications(PendingNotificationsInput())
    assert len(pending) == 1

    sent = service.mark_reminder_sent(
        MarkReminderSentInput(notification_id=first["notification_id"])
    )
    assert sent["status"] == "sent"

    recreated = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "renewal:contract-1:2027-01-01",
                "recipient": "owner@example.com",
                "subject": "Renewal reminder",
                "body": "This contract renews soon.",
            }
        )
    )
    assert recreated["notification_id"] != first["notification_id"]
    assert recreated["status"] == "pending"

    pending = service.get_pending_notifications(PendingNotificationsInput())
    assert len(pending) == 1
    history = service.get_notification_history(
        NotificationHistoryInput(status="sent")
    )
    assert len(history) == 1


def test_delete_pending_and_sent_reminders_hides_them_without_recalling_emails(
    tmp_path: Path,
) -> None:
    service = NotificationService(NotificationServiceRepositoryForTest(tmp_path))
    pending = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "renewal:contract-1:2027-01-01",
                "subject": "Upcoming renewal",
            }
        )
    )
    sent = service.create_notification(
        CreateNotificationInput(
            notification_data={"subject": "Payment deadline"}
        )
    )
    service.mark_reminder_sent(
        MarkReminderSentInput(notification_id=sent["notification_id"])
    )

    with pytest.raises(PermissionError, match="approved=true"):
        service.delete_notification(
            DeleteNotificationInput(
                notification_id=pending["notification_id"],
                approved=False,
            )
        )

    deleted_pending = service.delete_notification(
        DeleteNotificationInput(
            notification_id=pending["notification_id"],
            approved=True,
        )
    )
    deleted_sent = service.delete_notification(
        DeleteNotificationInput(
            notification_id=sent["notification_id"],
            approved=True,
        )
    )

    assert deleted_pending["status"] == "deleted"
    assert deleted_sent["status"] == "deleted"
    assert service.get_pending_notifications(PendingNotificationsInput()) == []
    assert service.get_notification_history(NotificationHistoryInput()) == []
    assert len(
        service.get_notification_history(NotificationHistoryInput(status="deleted"))
    ) == 2
    recreated = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "renewal:contract-1:2027-01-01",
                "subject": "Upcoming renewal",
            }
        )
    )
    assert recreated["notification_id"] != pending["notification_id"]


class NotificationServiceRepositoryForTest(ContractRepository):
    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path / "notification.db")


def test_send_requires_approval_and_console_fallback_marks_sent(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    monkeypatch.delenv("SMTP_HOST", raising=False)
    service = NotificationService(
        NotificationServiceRepositoryForTest(tmp_path)
    )
    notification = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "recipient": "ops@example.com",
                "subject": "Payment deadline",
                "body": "Payment is due on 2027-01-15.",
            }
        )
    )

    with pytest.raises(PermissionError, match="approved=true"):
        service.send_email_reminder(
            SendEmailReminderInput(
                notification_id=notification["notification_id"],
                approved=False,
            )
        )

    sent = service.send_email_reminder(
        SendEmailReminderInput(
            notification_id=notification["notification_id"],
            approved=True,
        )
    )
    assert sent["status"] == "sent"
    assert sent["notification_data"]["delivery_channel"] == "console"
    assert "CONSOLE EMAIL FALLBACK" in capsys.readouterr().out


def test_create_notification_uses_configured_default_recipient(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv(
        "NOTIFICATION_DEFAULT_RECIPIENT",
        "contract-owner@example.com",
    )
    service = NotificationService(
        NotificationServiceRepositoryForTest(tmp_path)
    )

    notification = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "subject": "Renewal review",
                "body": "Please review the upcoming renewal.",
            }
        )
    )

    assert (
        notification["notification_data"]["recipient"]
        == "contract-owner@example.com"
    )


def test_approved_notification_uses_default_recipient_and_records_sent_history(
    tmp_path: Path,
    monkeypatch,
) -> None:
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            assert host == "smtp.example.com"
            assert port == 587
            assert timeout == 30

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def starttls(self) -> None:
            return None

        def login(self, username: str, password: str) -> None:
            raise AssertionError("Authentication should be skipped")

        def send_message(self, message) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(notification_services.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_FROM", "contractguard@example.com")
    monkeypatch.setenv("SMTP_USE_TLS", "true")
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.setenv(
        "NOTIFICATION_DEFAULT_RECIPIENT",
        "contract-owner@example.com",
    )
    service = NotificationService(
        NotificationServiceRepositoryForTest(tmp_path)
    )
    notification = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "subject": "Renewal review",
                "body": "Please review the upcoming renewal.",
                "html_body": "<html><body><table><tr><td>Report</td></tr></table></body></html>",
            }
        )
    )

    sent = service.send_email_reminder(
        SendEmailReminderInput(
            notification_id=notification["notification_id"],
            approved=True,
        )
    )
    history = service.get_notification_history(
        NotificationHistoryInput(status="sent")
    )

    assert sent["status"] == "sent"
    assert sent["notification_data"]["delivery_channel"] == "smtp"
    assert len(sent_messages) == 1
    assert sent_messages[0]["To"] == "contract-owner@example.com"
    assert sent_messages[0].is_multipart()
    html_part = next(
        part
        for part in sent_messages[0].walk()
        if part.get_content_type() == "text/html"
    )
    assert "<table>" in html_part.get_content()
    assert len(history) == 1
    assert history[0]["notification_data"]["subject"] == "Renewal review"
    assert history[0]["sent_at"]


@pytest.mark.parametrize(
    ("tool_result", "expected_summary", "expected_approval"),
    [
        (
            {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "success": True,
                                    "notification": {
                                        "notification_id": "draft-1",
                                        "status": "pending",
                                    },
                                }
                            ),
                        }
                    ]
                },
            },
            "Notification draft saved to Pending reminders.",
            True,
        ),
        (
            {
                "is_error": True,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": "Error executing tool: database unavailable",
                        }
                    ]
                },
            },
            "Notification draft was not saved:",
            False,
        ),
    ],
)
def test_notification_agent_reports_pending_or_failed_create(
    monkeypatch: pytest.MonkeyPatch,
    tool_result: dict[str, Any],
    expected_summary: str,
    expected_approval: bool,
) -> None:
    class FakeModel:
        def invoke(self, prompt: str) -> SimpleNamespace:
            return SimpleNamespace(content="Please review this vendor obligation.")

    class FakeManager:
        calls: list[tuple[str, str, dict[str, Any]]]

        def __init__(self) -> None:
            self.calls = []

        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict[str, Any],
        ) -> dict[str, Any]:
            self.calls.append((server_name, tool_name, arguments))
            return tool_result

    monkeypatch.setattr(
        "app.agents.notification_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    result = asyncio.run(
        NotificationActionAgent(manager).run(
            {"request": "Draft a vendor reminder", "contract_id": "contract-1"}
        )
    )["notification_result"]

    assert result["summary"].startswith(expected_summary)
    assert result["approval_required"] is expected_approval
    assert manager.calls[0][1] == "create_notification"
    assert len(manager.calls) == 1


def test_notification_agent_saves_previous_answer_verbatim_as_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = (
        "| Contract | Expiration |\n"
        "| --- | --- |\n"
        "| Aurora | 2027-12-31 |\n"
        "| <script> | 2028-01-15 |"
    )

    class FakeManager:
        def __init__(self) -> None:
            self.arguments: dict[str, Any] | None = None

        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict[str, Any],
        ) -> dict[str, Any]:
            assert server_name == "notification"
            assert tool_name == "create_notification"
            self.arguments = arguments
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "success": True,
                                    "notification": {
                                        "notification_id": "report-draft",
                                        "status": "pending",
                                    },
                                }
                            ),
                        }
                    ]
                },
            }

    monkeypatch.setattr(
        "app.agents.notification_agent.get_chat_model",
        lambda: pytest.fail("A previous answer must not be rewritten by an LLM"),
    )
    manager = FakeManager()
    result = asyncio.run(
        NotificationActionAgent(manager).run(
            {
                "request": "Could you put that comparison in my inbox at "
                "ishan@example.com?",
                "prior_assistant_question": "Which contracts expire?",
                "prior_assistant_answer": answer,
                "email_previous_answer": True,
            }
        )
    )["notification_result"]

    data = manager.arguments["notification_data"]
    assert data["body"] == answer
    assert data["recipient"] == "ishan@example.com"
    assert "ContractGuard report: Which contracts expire?" == data["subject"]
    assert "<table" in data["html_body"]
    assert "&lt;script&gt;" in data["html_body"]
    assert result["approval_required"] is True
    assert result["sent"] is None
