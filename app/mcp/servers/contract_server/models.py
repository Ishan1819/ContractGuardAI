from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


ContractStatus = Literal["active", "expired", "terminated", "draft"]
ObligationStatus = Literal["pending", "in_progress", "completed", "overdue"]


class SaveContractInput(BaseModel):
    contract_id: str | None = Field(default=None, max_length=200)
    contract_name: str = Field(min_length=1, max_length=300)
    client_or_vendor: str | None = Field(default=None, max_length=300)
    document_path: str | None = Field(default=None, max_length=2000)
    extracted_data: dict[str, Any] = Field(default_factory=dict)
    status: ContractStatus = "active"

    @field_validator("contract_id", "contract_name", "client_or_vendor", "document_path", mode="before")
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ContractIdInput(BaseModel):
    contract_id: str = Field(min_length=1, max_length=200)


class ListContractsInput(BaseModel):
    status: ContractStatus | None = None
    search: str | None = Field(default=None, max_length=300)
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class UpdateObligationStatusInput(BaseModel):
    obligation_id: str = Field(min_length=1, max_length=200)
    status: ObligationStatus


class UpcomingDeadlinesInput(BaseModel):
    within_days: int = Field(default=30, ge=0, le=3650)
    include_overdue: bool = False


class SaveContractVersionInput(BaseModel):
    contract_id: str = Field(min_length=1, max_length=200)
    version_number: int = Field(ge=1)
    document_path: str | None = Field(default=None, max_length=2000)
    extracted_data: dict[str, Any] = Field(default_factory=dict)


def validate_iso_date(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must use YYYY-MM-DD format")
    return value
