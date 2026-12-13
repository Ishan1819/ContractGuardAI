from datetime import date, timedelta
from pathlib import Path
import asyncio

import pymupdf

from app.database.repository import ContractRepository
from app.mcp.servers.document_server.models import (
    ExtractContractTextInput,
)
from app.mcp.servers.document_server.services import DocumentAnalysisService
from app.mcp.servers.notification_server.models import (
    CreateNotificationInput,
    SendEmailReminderInput,
)
from app.mcp.servers.notification_server.services import NotificationService


def test_end_to_end_pdf_storage_contract_save_and_clause(tmp_path: Path) -> None:
    pdf_path = tmp_path / "renewal-agreement.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text(
        (72, 72),
        "Renewal notice is 60 days before expiration.\n"
        "Payment is due within 30 days.",
    )
    document.save(pdf_path)
    document.close()

    repository = ContractRepository(tmp_path / "workflow.db")
    document_service = DocumentAnalysisService(repository)
    extracted = document_service.extract_contract_text(
        ExtractContractTextInput(document_path=str(pdf_path))
    )

    contract = repository.save_contract(
        contract_id="workflow-contract",
        contract_name="Renewal Agreement",
        client_or_vendor="Example Client",
        document_path=str(pdf_path),
        extracted_data={
            "renewal_notice_period": "60 days",
            "payment_terms": "Due within 30 days",
            "end_date": (date.today() + timedelta(days=60)).isoformat(),
        },
        status="active",
    )

    assert "Renewal notice" in extracted["text"]
    assert contract["contract_id"] == "workflow-contract"
    assert contract["end_date"] == (date.today() + timedelta(days=60)).isoformat()


def test_deadline_calculation_and_overdue_filter(tmp_path: Path) -> None:
    repository = ContractRepository(tmp_path / "workflow.db")
    due_past = (date.today() - timedelta(days=5)).isoformat()
    due_future = (date.today() + timedelta(days=10)).isoformat()

    repository.save_contract(
        contract_id="deadline-contract",
        contract_name="Deadline Agreement",
        client_or_vendor="Example",
        document_path=None,
        extracted_data={
            "obligations": [
                {
                    "description": "Past report",
                    "due_date": due_past,
                    "status": "pending",
                },
                {
                    "description": "Future report",
                    "due_date": due_future,
                    "status": "pending",
                },
            ]
        },
        status="active",
    )

    upcoming = repository.get_upcoming_deadlines(
        within_days=30,
        include_overdue=False,
    )
    with_overdue = repository.get_upcoming_deadlines(
        within_days=30,
        include_overdue=True,
    )

    upcoming_due_dates = {item["due_date"] for item in upcoming}
    with_overdue_due_dates = {item["due_date"] for item in with_overdue}
    assert due_future in upcoming_due_dates
    assert due_past not in upcoming_due_dates
    assert due_past in with_overdue_due_dates


def test_reminder_deduplication_and_approval_gate(tmp_path: Path) -> None:
    service = NotificationService(
        ContractRepository(tmp_path / "workflow.db")
    )
    notification = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "workflow-reminder",
                "recipient": "ops@example.com",
                "subject": "Renewal reminder",
                "body": "A contract renewal is upcoming.",
            }
        )
    )
    duplicate = service.create_notification(
        CreateNotificationInput(
            notification_data={
                "duplicate_key": "workflow-reminder",
                "recipient": "ops@example.com",
                "subject": "Renewal reminder",
                "body": "A contract renewal is upcoming.",
            }
        )
    )
    assert notification["notification_id"] == duplicate["notification_id"]

    try:
        asyncio.run(
            _send_unapproved(service, notification["notification_id"])
        )
    except PermissionError as exc:
        assert "approved=true" in str(exc)
    else:
        raise AssertionError("Unapproved reminder must be rejected")


async def _send_unapproved(
    service: NotificationService,
    notification_id: str,
) -> dict:
    return service.send_email_reminder(
        SendEmailReminderInput(
            notification_id=notification_id,
            approved=False,
        )
    )
