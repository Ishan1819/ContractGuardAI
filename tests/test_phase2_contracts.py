from datetime import date, timedelta
from pathlib import Path

import pytest

from app.database.repository import ContractRepository
from app.mcp.servers.contract_server.models import (
    ListContractsInput,
    SaveContractInput,
    SaveContractVersionInput,
    UpdateObligationStatusInput,
    UpcomingDeadlinesInput,
)
from app.mcp.servers.contract_server.services import ContractService


def test_save_get_list_and_search_contract(tmp_path: Path) -> None:
    service = ContractService(ContractRepository(tmp_path / "phase2.db"))
    contract = service.save_contract(
        SaveContractInput(
            contract_name="  Managed Services Agreement  ",
            client_or_vendor="Acme Technologies",
            document_path="storage/contracts/acme.pdf",
            extracted_data={
                "end_date": "2027-03-31",
                "renewal_date": "2027-03-01",
            },
        )
    )

    assert contract["contract_name"] == "Managed Services Agreement"
    assert contract["end_date"] == "2027-03-31"
    assert service.get_contract(contract["contract_id"])["contract_name"] == (
        "Managed Services Agreement"
    )
    matches = service.list_contracts(
        ListContractsInput(status="active", search="Acme", limit=10)
    )
    assert [item["contract_id"] for item in matches] == [contract["contract_id"]]


def test_obligations_status_and_upcoming_deadlines(tmp_path: Path) -> None:
    repository = ContractRepository(tmp_path / "phase2.db")
    service = ContractService(repository)
    due_date = (date.today() + timedelta(days=10)).isoformat()
    contract = service.save_contract(
        SaveContractInput(
            contract_name="Vendor Agreement",
            extracted_data={
                "obligations": [
                    {
                        "description": "Submit the monthly security report",
                        "due_date": due_date,
                        "assigned_employee_id": "EMP-001",
                        "status": "pending",
                        "source_clause": "Section 4.2",
                    }
                ]
            },
        )
    )

    obligations = service.get_contract_obligations(contract["contract_id"])
    assert len(obligations) == 1
    obligation_id = obligations[0]["obligation_id"]

    updated = service.update_obligation_status(
        UpdateObligationStatusInput(
            obligation_id=obligation_id,
            status="in_progress",
        )
    )
    assert updated["status"] == "in_progress"

    deadlines = service.get_upcoming_deadlines(
        UpcomingDeadlinesInput(within_days=30)
    )
    assert any(item["item_id"] == obligation_id for item in deadlines)
    all_obligations = repository.get_all_obligations(limit=10)
    assert all_obligations[0]["contract_name"] == "Vendor Agreement"
    assert all_obligations[0]["obligation_id"] == obligation_id


def test_contract_versions_and_missing_contract(tmp_path: Path) -> None:
    service = ContractService(ContractRepository(tmp_path / "phase2.db"))
    contract = service.save_contract(
        SaveContractInput(contract_name="Annual License")
    )
    version = service.save_contract_version(
        SaveContractVersionInput(
            contract_id=contract["contract_id"],
            version_number=2,
            document_path="storage/contracts/license-v2.pdf",
            extracted_data={"renewal_date": "2027-06-30"},
        )
    )

    assert version["version_number"] == 2
    assert service.get_contract_versions(contract["contract_id"])[0]["version_id"] == (
        version["version_id"]
    )

    with pytest.raises(LookupError, match="was not found"):
        service.save_contract_version(
            SaveContractVersionInput(
                contract_id="missing-contract",
                version_number=1,
            )
        )


def test_delete_contract_cascades_obligations_and_versions_but_unlinks_history(
    tmp_path: Path,
) -> None:
    repository = ContractRepository(tmp_path / "phase2.db")
    service = ContractService(repository)
    contract = service.save_contract(
        SaveContractInput(
            contract_name="Delete Test Agreement",
            extracted_data={
                "obligations": [{"description": "Submit monthly reports."}]
            },
        )
    )
    service.save_contract_version(
        SaveContractVersionInput(
            contract_id=contract["contract_id"],
            version_number=1,
        )
    )
    notification = repository.create_notification(
        contract_id=contract["contract_id"],
        notification_data={"subject": "Reminder", "duplicate_key": "test-key"},
    )
    calendar_event = repository.save_calendar_event_record(
        calendar_id="primary",
        event_id="calendar-event",
        contract_id=contract["contract_id"],
        event_type="obligation",
        duplicate_key="event-key",
        event_data={"title": "Review"},
    )

    deleted = service.delete_contract(contract["contract_id"])

    assert deleted["contract_id"] == contract["contract_id"]
    assert repository.get_contract(contract["contract_id"]) is None
    assert repository.get_all_obligations(limit=10) == []
    assert repository.get_notification_history(limit=10)[0]["contract_id"] is None
    assert repository.get_notification_history(limit=10)[0]["notification_id"] == (
        notification["notification_id"]
    )
    assert repository.get_calendar_event("primary", "calendar-event")[
        "contract_id"
    ] is None
    assert calendar_event["contract_id"] == contract["contract_id"]

    with pytest.raises(LookupError, match="was not found"):
        service.delete_contract(contract["contract_id"])
