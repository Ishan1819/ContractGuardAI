import json
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import contracts
from app.api.routes import dashboard
from app.api.routes import obligations
from app.api.routes import notifications
from app.main import app


def test_health_endpoint_does_not_require_mcp_manager() -> None:
    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "phase": 8}


def test_frontend_is_served_from_fastapi() -> None:
    client = TestClient(app)

    response = client.get("/")

    assert response.status_code == 200
    assert "AI assistant" in response.text
    assert client.get("/assets/styles.css").status_code == 200


def test_upload_uses_unique_path_when_filename_already_exists(
    tmp_path: Path,
    monkeypatch,
) -> None:
    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            if tool_name == "extract_contract_details":
                payload = {
                    "details": {
                        "contract_title": "Sample Agreement",
                        "client_or_vendor": "Demo Vendor",
                    }
                }
            else:
                payload = {
                    "contract": {
                        "contract_id": "contract-test",
                        "contract_name": "Sample Agreement",
                    }
                }
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload),
                        }
                    ]
                },
            }

    monkeypatch.setattr(contracts, "PROJECT_ROOT", tmp_path)
    storage = tmp_path / "storage" / "contracts"
    storage.mkdir(parents=True)
    existing = storage / "sample_service_agreement_v1.pdf"
    existing.write_bytes(b"existing sample must not be overwritten")

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/upload",
            files={
                "file": (
                    "sample_service_agreement_v1.pdf",
                    b"%PDF-1.4 test upload",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 200
    assert existing.read_bytes() == b"existing sample must not be overwritten"
    uploaded_path = Path(response.json()["document_path"])
    assert uploaded_path.parent == storage
    assert uploaded_path.name != existing.name
    assert uploaded_path.read_bytes() == b"%PDF-1.4 test upload"


def test_upload_surfaces_document_mcp_error(
    tmp_path: Path,
    monkeypatch,
) -> None:
    class FailingMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            return {
                "is_error": True,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": "NVIDIA request failed: model unavailable",
                        }
                    ]
                },
            }

    monkeypatch.setattr(contracts, "PROJECT_ROOT", tmp_path)
    test_app = FastAPI()
    test_app.state.mcp_manager = FailingMCPManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/upload",
            files={
                "file": (
                    "contract.pdf",
                    b"%PDF-1.4 test upload",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 502
    assert "NVIDIA request failed: model unavailable" in response.json()["detail"]
    assert list((tmp_path / "storage" / "contracts").iterdir()) == []


def test_upload_keeps_invalid_pdf_errors_as_unprocessable_content(
    tmp_path: Path,
    monkeypatch,
) -> None:
    class InvalidPdfManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            return {
                "is_error": True,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": "PDF contains no extractable text",
                        }
                    ]
                },
            }

    monkeypatch.setattr(contracts, "PROJECT_ROOT", tmp_path)
    test_app = FastAPI()
    test_app.state.mcp_manager = InvalidPdfManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/upload",
            files={
                "file": (
                    "contract.pdf",
                    b"%PDF-1.4 test upload",
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 422
    assert "PDF contains no extractable text" in response.json()["detail"]
    assert list((tmp_path / "storage" / "contracts").iterdir()) == []


def test_reextract_updates_existing_contract_id_and_saves_obligations() -> None:
    calls = []

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            calls.append((server_name, tool_name, arguments))
            if tool_name == "get_contract":
                payload = {
                    "contract": {
                        "contract_id": "existing-contract",
                        "contract_name": "Vendor Agreement",
                        "client_or_vendor": "Example Vendor",
                        "document_path": "storage/contracts/vendor.pdf",
                        "status": "active",
                    }
                }
            elif tool_name == "extract_contract_details":
                payload = {
                    "contract_title": "Vendor Agreement",
                    "vendor_name": "Example Vendor",
                    "obligations": [
                        {
                            "description": "Provider shall submit reports.",
                            "source_page": 2,
                        }
                    ],
                }
            else:
                payload = {"contract": {"contract_id": arguments["contract_id"]}}
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload),
                        }
                    ]
                },
            }

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post("/contracts/existing-contract/reextract")

    assert response.status_code == 200
    assert calls[-1][1] == "save_contract"
    assert calls[-1][2]["contract_id"] == "existing-contract"
    assert calls[-1][2]["extracted_data"]["obligations"][0]["source_page"] == 2


def test_delete_contract_requires_approval_and_removes_managed_pdf(
    tmp_path: Path,
    monkeypatch,
) -> None:
    pdf_path = tmp_path / "storage" / "contracts" / "vendor.pdf"
    extracted_path = tmp_path / "storage" / "extracted_text" / "vendor.txt"
    pdf_path.parent.mkdir(parents=True)
    extracted_path.parent.mkdir(parents=True)
    pdf_path.write_bytes(b"%PDF-1.4 sample")
    extracted_path.write_text("extracted text", encoding="utf-8")
    monkeypatch.setattr(contracts, "PROJECT_ROOT", tmp_path)
    calls = []

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            calls.append((server_name, tool_name, arguments))
            if tool_name == "get_contract":
                payload = {
                    "contract": {
                        "contract_id": "vendor-1",
                        "contract_name": "Vendor Agreement",
                        "document_path": str(pdf_path),
                    }
                }
                return {
                    "is_error": False,
                    "content": {
                        "content": [
                            {"type": "text", "text": json.dumps(payload)}
                        ]
                    },
                }
            return {"is_error": False, "content": {}}

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        denied = client.request(
            "DELETE",
            "/contracts/vendor-1",
            json={"approved": False},
        )
        response = client.request(
            "DELETE",
            "/contracts/vendor-1",
            json={"approved": True},
        )

    assert denied.status_code == 403
    assert response.status_code == 200
    assert response.json()["pdf_deleted"] is True
    assert response.json()["warnings"] == []
    assert not pdf_path.exists()
    assert not extracted_path.exists()
    assert calls[-1] == (
        "contract",
        "delete_contract",
        {"contract_id": "vendor-1", "approved": True},
    )


def test_delete_contract_refuses_pdf_outside_managed_storage(
    tmp_path: Path,
    monkeypatch,
) -> None:
    external_pdf = tmp_path / "outside.pdf"
    external_pdf.write_bytes(b"%PDF-1.4 sample")
    project_root = tmp_path / "project"
    monkeypatch.setattr(contracts, "PROJECT_ROOT", project_root)
    calls = []

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            calls.append(tool_name)
            payload = {
                "contract": {
                    "contract_id": "vendor-1",
                    "document_path": str(external_pdf),
                }
            }
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload)}
                    ]
                },
            }

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.request(
            "DELETE",
            "/contracts/vendor-1",
            json={"approved": True},
        )

    assert response.status_code == 409
    assert calls == ["get_contract"]
    assert external_pdf.exists()


def test_delete_notification_passes_approved_action_to_mcp() -> None:
    calls = []

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            calls.append((server_name, tool_name, arguments))
            return {"is_error": False, "content": {"deleted": True}}

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(notifications.router)

    with TestClient(test_app) as client:
        denied = client.request(
            "DELETE",
            "/notifications/reminder-1",
            json={"approved": False},
        )
        response = client.request(
            "DELETE",
            "/notifications/reminder-1",
            json={"approved": True},
        )

    assert denied.status_code == 403
    assert response.status_code == 200
    assert calls == [
        (
            "notification",
            "delete_notification",
            {"notification_id": "reminder-1", "approved": True},
        )
    ]


def test_single_contract_chat_uses_stored_pdf_not_submitted_path() -> None:
    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            assert (server_name, tool_name, arguments) == (
                "contract",
                "get_contract",
                {"contract_id": "selected-contract"},
            )
            payload = {
                "contract": {
                    "contract_id": "selected-contract",
                    "contract_name": "Selected Agreement",
                    "document_path": "storage/contracts/selected.pdf",
                    "extracted_data": {},
                }
            }
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload)}
                    ]
                },
            }

    class FakeOrchestrator:
        def __init__(self) -> None:
            self.state = None

        async def run(self, state: dict) -> dict:
            self.state = state
            return {"final_answer": "Scoped answer"}

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    orchestrator = FakeOrchestrator()
    test_app.state.orchestrator = orchestrator
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/assistant",
            json={
                "mode": "single_contract",
                "contract_id": "selected-contract",
                "document_path": "storage/contracts/other.pdf",
                "request": "Find the payment clause",
                "prior_assistant_question": "Which contracts expire?",
                "prior_assistant_answer": "| Contract | Expiration |",
            },
        )

    assert response.status_code == 200
    assert orchestrator.state["mode"] == "single_contract"
    assert orchestrator.state["contract_id"] == "selected-contract"
    assert orchestrator.state["document_path"] == "storage/contracts/selected.pdf"
    assert orchestrator.state["prior_assistant_question"] == "Which contracts expire?"
    assert orchestrator.state["prior_assistant_answer"] == "| Contract | Expiration |"


def test_single_contract_chat_requires_a_valid_saved_contract() -> None:
    class MissingContractManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            return {"is_error": True, "content": {"error": "not found"}}

    test_app = FastAPI()
    test_app.state.mcp_manager = MissingContractManager()
    test_app.state.orchestrator = object()
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/assistant",
            json={
                "mode": "single_contract",
                "contract_id": "missing",
                "request": "Find the payment clause",
            },
        )

    assert response.status_code == 404


def test_all_contract_chat_clears_a_submitted_contract_id() -> None:
    class FakeOrchestrator:
        async def run(self, state: dict) -> dict:
            self.state = state
            return {"final_answer": "Collection answer"}

    test_app = FastAPI()
    test_app.state.mcp_manager = object()
    orchestrator = FakeOrchestrator()
    test_app.state.orchestrator = orchestrator
    test_app.include_router(contracts.router)

    with TestClient(test_app) as client:
        response = client.post(
            "/contracts/assistant",
            json={
                "mode": "all_contracts",
                "contract_id": "must-not-scope",
                "request": "Compare payment terms across contracts",
            },
        )

    assert response.status_code == 200
    assert orchestrator.state["mode"] == "all_contracts"
    assert orchestrator.state["contract_id"] is None
    assert orchestrator.state["document_path"] is None


def test_dashboard_summary_returns_global_contract_and_obligation_counts() -> None:
    today = date.today()
    renewal = (today + timedelta(days=10)).isoformat()
    past_due = (today - timedelta(days=2)).isoformat()
    future_due = (today + timedelta(days=20)).isoformat()

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            if tool_name == "list_contracts":
                payload = {
                    "contracts": [
                        {"contract_id": "active", "status": "active"},
                        {"contract_id": "draft", "status": "draft"},
                    ]
                }
            elif tool_name == "get_all_obligations":
                payload = {
                    "obligations": [
                        {
                            "obligation_id": "late",
                            "status": "pending",
                            "due_date": past_due,
                        },
                        {
                            "obligation_id": "future",
                            "status": "pending",
                            "due_date": future_due,
                        },
                    ]
                }
            elif tool_name == "get_upcoming_deadlines":
                payload = {
                    "deadlines": [
                        {
                            "deadline_type": "renewal",
                            "contract_id": "active",
                            "due_date": renewal,
                        }
                    ]
                }
            else:
                payload = {"notifications": []}
            return {
                "is_error": False,
                "content": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload)}
                    ]
                },
            }

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(dashboard.router)

    with TestClient(test_app) as client:
        response = client.get("/dashboard/summary")

    assert response.status_code == 200
    assert response.json()["total_contracts"] == 2
    assert response.json()["active_contracts"] == 1
    assert response.json()["upcoming_renewal_count"] == 1
    assert response.json()["pending_obligation_count"] == 1
    assert response.json()["overdue_obligation_count"] == 1


def test_obligations_endpoint_lists_global_obligations_without_contract_id() -> None:
    calls = []

    class FakeMCPManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict,
        ) -> dict:
            calls.append((server_name, tool_name, arguments))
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

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeMCPManager()
    test_app.include_router(obligations.router)

    with TestClient(test_app) as client:
        response = client.get("/obligations?limit=100")

    assert response.status_code == 200
    assert calls == [
        (
            "contract",
            "get_all_obligations",
            {"status": None, "limit": 100, "offset": 0},
        )
    ]
