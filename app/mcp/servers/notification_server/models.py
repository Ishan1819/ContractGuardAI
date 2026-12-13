from typing import Any

from pydantic import BaseModel, Field


class CreateNotificationInput(BaseModel):
    contract_id: str | None = Field(default=None, max_length=200)
    notification_data: dict[str, Any] = Field(default_factory=dict)


class PendingNotificationsInput(BaseModel):
    contract_id: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=50, ge=1, le=500)


class MarkReminderSentInput(BaseModel):
    notification_id: str = Field(min_length=1, max_length=200)
    sent_at: str | None = Field(default=None, max_length=50)


class NotificationHistoryInput(BaseModel):
    contract_id: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=20)
    limit: int = Field(default=100, ge=1, le=500)


class SendEmailReminderInput(BaseModel):
    notification_id: str = Field(min_length=1, max_length=200)
    approved: bool = False


class DeleteNotificationInput(BaseModel):
    notification_id: str = Field(min_length=1, max_length=200)
    approved: bool = False
