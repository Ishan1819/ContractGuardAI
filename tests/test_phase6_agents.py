import asyncio
from pathlib import Path

import pytest

from app.agents.document_agent import ContractDocumentAgent
from app.agents.intelligence_agent import ContractIntelligenceAgent
from app.agents.notification_agent import NotificationActionAgent
from app.agents.orchestrator import ContractGuardOrchestrator, RouteDecision


class FakeResponse:
    def __init__(self, content: str) -> None:
        self.content = content


class FakeModel:
    def invoke(self, prompt: str) -> FakeResponse:
        return FakeResponse("Test evidence-based summary.")

    def with_structured_output(self, schema):
        return self


class FakeManager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict,
    ) -> dict:
        self.calls.append((server_name, tool_name, arguments))
        if server_name == "contract" and tool_name == "get_contract":
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": '{"contract":{"contract_name":"Test Agreement"}}',
                        }
                    ]
                },
            }
        if server_name == "contract" and tool_name == "get_contract_obligations":
            return {"is_error": False, "content": {"content": []}}
        if server_name == "contract" and tool_name == "get_all_obligations":
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": '{"obligations":[]}',
                        }
                    ]
                },
            }
        if server_name == "contract" and tool_name == "get_upcoming_deadlines":
            return {"is_error": False, "content": {"content": []}}
        if server_name == "contract" and tool_name == "list_contracts":
            return {"is_error": False, "content": {"content": []}}
        if server_name == "document" and tool_name == "search_contract_collection":
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                '{"result":{"total_contracts":1,'
                                '"searched_contracts":1,"matches":['
                                '{"contract_id":"contract-1",'
                                '"contract_name":"Test Agreement",'
                                '"page":2,"text":"30 days notice",'
                                '"score":3}],"unavailable_contracts":[]}}'
                            ),
                        }
                    ]
                },
            }
        if server_name == "document":
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                '{"result":{"matches":['
                                '{"page":1,"text":"30 days notice"}]}}'
                            ),
                        }
                    ]
                },
            }
        if server_name == "notification" and tool_name == "create_notification":
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                '{"success":true,"notification":'
                                '{"notification_id":"note-1","status":"pending"}}'
                            ),
                        }
                    ]
                },
            }
        if server_name == "notification" and tool_name == "send_email_reminder":
            return {"is_error": False, "content": {"notification": "sent"}}
        raise AssertionError(f"Unexpected MCP call: {server_name}.{tool_name}")


def test_document_agent_uses_document_mcp(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agents.document_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    agent = ContractDocumentAgent(manager)

    state = {
        "request": "Find the termination clause",
        "document_path": str(Path("storage/contracts/test.pdf")),
        "query": "termination notice",
    }
    result = asyncio.run(agent.run(state))

    assert result["document_result"]["agent"] == "contract_document"
    assert manager.calls[0][0:2] == (
        "document",
        "find_contract_clause",
    )


def test_intelligence_agent_uses_contract_mcp(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agents.intelligence_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    agent = ContractIntelligenceAgent(manager)

    result = asyncio.run(agent.run(
        {
            "request": "What renewals are upcoming?",
            "contract_id": "contract-1",
            "within_days": 60,
        }
    ))

    assert result["intelligence_result"]["agent"] == "contract_intelligence"
    assert ("contract", "get_contract", {"contract_id": "contract-1"}) in manager.calls
    assert manager.calls[-1][0:2] == ("contract", "get_upcoming_deadlines")


def test_single_contract_mode_retrieves_only_the_selected_pdf(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "app.agents.intelligence_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    agent = ContractIntelligenceAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "mode": "single_contract",
                "request": "Find the termination notice period.",
                "contract_id": "contract-1",
                "document_path": "private/selected.pdf",
                "selected_contract": {
                    "contract_id": "contract-1",
                    "contract_name": "Test Agreement",
                    "document_path": "private/selected.pdf",
                    "extracted_data": {},
                },
            }
        )
    )

    assert (
        "document",
        "find_contract_clause",
        {
            "document_path": "private/selected.pdf",
            "query": "Find the termination notice period.",
            "max_results": 10,
        },
    ) in manager.calls
    assert not any(
        tool_name in {"list_contracts", "get_upcoming_deadlines"}
        for _, tool_name, _ in manager.calls
    )
    assert result["intelligence_result"]["sources"][0]["contract_id"] == "contract-1"
    assert result["intelligence_result"]["sources"][0]["page"] == 1


def test_all_contracts_mode_searches_collection_and_cites_contracts(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "app.agents.intelligence_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    agent = ContractIntelligenceAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "mode": "all_contracts",
                "request": "Which contracts have 30 days notice?",
            }
        )
    )

    assert any(
        server_name == "document"
        and tool_name == "search_contract_collection"
        for server_name, tool_name, _ in manager.calls
    )
    assert any(
        server_name == "contract" and tool_name == "list_contracts"
        for server_name, tool_name, _ in manager.calls
    )
    assert result["intelligence_result"]["sources"][0]["contract_id"] == "contract-1"
    assert result["intelligence_result"]["sources"][0]["page"] == 2


def test_notification_agent_requires_explicit_approval(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agents.notification_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    agent = NotificationActionAgent(manager)

    result = asyncio.run(agent.run(
        {
            "request": "Send a renewal reminder",
            "contract_id": "contract-1",
            "email_approved": False,
        }
    ))

    assert result["notification_result"]["approval_required"] is True
    assert result["notification_result"]["sent"] is None
    assert not any(
        call[1] == "send_email_reminder"
        for call in manager.calls
    )


def test_router_classifies_indirect_request_to_email_previous_answer(
    monkeypatch,
) -> None:
    class FakeRouteModel:
        def with_structured_output(self, schema):
            assert schema is RouteDecision
            return self

        def invoke(self, prompt: str) -> RouteDecision:
            assert "A previous assistant answer is available: yes." in prompt
            assert "Which contracts expire?" in prompt
            return RouteDecision(
                intent="notification",
                email_previous_answer=True,
            )

    monkeypatch.setattr(
        "app.agents.orchestrator.get_chat_model",
        lambda: FakeRouteModel(),
    )
    orchestrator = ContractGuardOrchestrator(FakeManager())

    result = asyncio.run(
        orchestrator._router(
            {
                "mode": "all_contracts",
                "request": "Could you put that comparison in my inbox?",
                "prior_assistant_question": "Which contracts expire?",
                "prior_assistant_answer": "| Contract | Expiration |\n|---|---|",
            }
        )
    )

    assert result["intent"] == "notification"
    assert result["email_previous_answer"] is True


def test_router_sends_dated_calendar_reminders_to_calendar() -> None:
    orchestrator = ContractGuardOrchestrator(FakeManager())

    result = asyncio.run(
        orchestrator._router(
            {
                "request": (
                    "Create a reminder on 2027-08-09 regarding the renewal notice"
                ),
                "prior_assistant_answer": "Previous answer",
            }
        )
    )

    assert result["intent"] == "calendar_management"
    assert result.get("email_previous_answer") is not True


def test_router_keeps_explicit_email_reminders_in_notification_workflow() -> None:
    orchestrator = ContractGuardOrchestrator(FakeManager())

    result = asyncio.run(
        orchestrator._router(
            {"request": "Send an email reminder on 2027-08-09"}
        )
    )

    assert result["intent"] == "notification"


def test_orchestrator_routes_and_finalizes(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.agents.document_agent.get_chat_model",
        lambda: FakeModel(),
    )
    monkeypatch.setattr(
        "app.agents.intelligence_agent.get_chat_model",
        lambda: FakeModel(),
    )
    manager = FakeManager()
    orchestrator = ContractGuardOrchestrator(manager)

    result = asyncio.run(orchestrator.run(
        {
            "request": "What are the upcoming renewal deadlines?",
            "intent": "contract_intelligence",
            "within_days": 60,
        }
    ))

    assert result["intent"] == "contract_intelligence"
    assert result["intelligence_result"]["agent"] == "contract_intelligence"
    assert result["final_answer"]
