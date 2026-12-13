from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage


Intent = Literal[
    "document_processing",
    "contract_intelligence",
    "notification",
    "calendar_management",
    "mixed",
]
AssistantMode = Literal["single_contract", "all_contracts"]


class WorkflowState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    request: str
    prior_assistant_answer: str
    prior_assistant_question: str
    intent: Intent
    email_previous_answer: bool
    contract_id: str | None
    document_path: str | None
    old_version_number: int | None
    new_version_number: int | None
    within_days: int
    query: str | None
    mode: AssistantMode
    selected_contract: dict[str, Any]
    email_approved: bool
    calendar_approved: bool
    calendar_action: dict[str, Any]
    calendar_id: str | None
    document_result: dict[str, Any] | None
    intelligence_result: dict[str, Any] | None
    notification_result: dict[str, Any] | None
    calendar_result: dict[str, Any] | None
    final_answer: str
    errors: list[str]
