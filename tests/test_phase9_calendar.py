import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError
from httplib2 import Response
from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams
import pytest

from app.agents.google_calendar_agent import CalendarAction, GoogleCalendarAgent
from app.api.routes import calendar as calendar_routes
from app.database.repository import ContractRepository
from app.mcp.servers.google_calendar_server import auth
from app.mcp.servers.google_calendar_server.config import load_calendar_config
from app.mcp.servers.google_calendar_server.server import create_server
from app.mcp.servers.google_calendar_server.services import (
    CalendarAPIError,
    CalendarService,
)


class FakeRequest:
    def __init__(self, callback) -> None:
        self.callback = callback

    def execute(self) -> Any:
        return self.callback()


class FakeGoogleCalendarAPI:
    def __init__(self) -> None:
        self.events_by_id: dict[str, dict[str, Any]] = {}
        self.busy_by_calendar: dict[str, list[dict[str, str]]] = {}
        self.insert_count = 0
        self.last_list_parameters: dict[str, Any] | None = None
        self.last_insert_parameters: dict[str, Any] | None = None
        self.last_patch_parameters: dict[str, Any] | None = None
        self.last_delete_parameters: dict[str, Any] | None = None

    def freebusy(self) -> "FakeGoogleCalendarAPI":
        return self

    def query(self, *, body: dict[str, Any]) -> FakeRequest:
        return FakeRequest(
            lambda: {
                "calendars": {
                    item["id"]: {
                        "busy": self.busy_by_calendar.get(item["id"], [])
                    }
                    for item in body["items"]
                }
            }
        )

    def events(self) -> "FakeGoogleCalendarAPI":
        return self

    def insert(self, **parameters: Any) -> FakeRequest:
        self.last_insert_parameters = parameters

        def insert_event() -> dict[str, Any]:
            self.insert_count += 1
            event = parameters["body"]
            if event["id"] in self.events_by_id:
                raise HttpError(Response({"status": 409}), b"duplicate")
            stored = {
                **event,
                "htmlLink": f"https://calendar.google.com/event?eid={event['id']}",
                "status": "confirmed",
            }
            self.events_by_id[event["id"]] = stored
            return stored

        return FakeRequest(insert_event)

    def list(self, **parameters: Any) -> FakeRequest:
        self.last_list_parameters = parameters
        return FakeRequest(
            lambda: {"items": list(self.events_by_id.values())}
        )

    def get(self, *, calendarId: str, eventId: str) -> FakeRequest:
        def get_event() -> dict[str, Any]:
            event = self.events_by_id.get(eventId)
            if event is None:
                raise HttpError(Response({"status": 404}), b"missing")
            return event

        return FakeRequest(get_event)

    def patch(self, **parameters: Any) -> FakeRequest:
        self.last_patch_parameters = parameters

        def patch_event() -> dict[str, Any]:
            event = self.events_by_id[parameters["eventId"]]
            event.update(parameters["body"])
            return event

        return FakeRequest(patch_event)

    def delete(self, **parameters: Any) -> FakeRequest:
        self.last_delete_parameters = parameters

        def delete_event() -> dict[str, Any]:
            self.events_by_id.pop(parameters["eventId"])
            return {}

        return FakeRequest(delete_event)


def create_repository(tmp_path: Path) -> ContractRepository:
    repository = ContractRepository(tmp_path / "calendar-test.db")
    repository.save_contract(
        contract_id="contract-1",
        contract_name="Northstar Services Agreement",
        client_or_vendor="Northstar",
        document_path=None,
        extracted_data={"renewal_date": "2027-01-15"},
        status="active",
    )
    return repository


def create_service(
    tmp_path: Path,
    api: FakeGoogleCalendarAPI | None = None,
) -> tuple[CalendarService, ContractRepository, FakeGoogleCalendarAPI]:
    google_api = api or FakeGoogleCalendarAPI()
    repository = create_repository(tmp_path)
    service = CalendarService(
        google_api,
        repository,
        calendar_id="company@example.com",
        time_zone="Asia/Kolkata",
    )
    return service, repository, google_api


def test_calendar_service_creates_tracks_and_deduplicates_events(
    tmp_path: Path,
) -> None:
    service, repository, api = create_service(tmp_path)
    arguments = {
        "title": "Renewal review",
        "event_date": "2027-01-10",
        "start_time": "10:00",
        "end_time": "11:00",
        "contract_id": "contract-1",
        "event_type": "meeting",
        "attendees": ["reviewer@example.com"],
        "approved": True,
    }

    created = service.create_calendar_event(**arguments)
    repeated = service.create_calendar_event(**arguments)

    assert created["event_id"] == repeated["event_id"]
    assert created["start"]["dateTime"].endswith("+05:30")
    assert repeated["duplicate"] is True
    assert api.insert_count == 1
    linked = repository.get_calendar_events_for_contract("contract-1")
    assert len(linked) == 1
    assert linked[0]["event_id"] == created["event_id"]


def test_calendar_reminder_event_uses_popup_without_email_updates(
    tmp_path: Path,
) -> None:
    service, _, api = create_service(tmp_path)

    service.create_calendar_event(
        title="Renewal notice",
        event_date="2027-08-09",
        approved=True,
    )

    assert api.last_insert_parameters["sendUpdates"] == "none"
    assert api.last_insert_parameters["body"]["reminders"] == {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 0}],
    }


def test_calendar_service_reads_updates_and_deletes_only_after_approval(
    tmp_path: Path,
) -> None:
    service, repository, api = create_service(tmp_path)
    created = service.create_calendar_event(
        title="Renewal review",
        event_date="2027-01-10",
        start_time="10:00",
        end_time="11:00",
        contract_id="contract-1",
        event_type="meeting",
        attendees=["reviewer@example.com"],
        approved=True,
    )
    event_id = created["event_id"]

    details = service.get_event_details(event_id)
    listed = service.get_calendar_events(
        start_date="2027-01-10",
        end_date="2027-01-10",
    )
    with pytest.raises(ValueError, match="approved=true"):
        service.update_calendar_event(event_id=event_id, title="New title")

    updated = service.update_calendar_event(
        event_id=event_id,
        title="Updated review",
        event_date="2027-01-11",
        start_time="12:00",
        end_time="13:00",
        description="Review contract terms",
        attendees=[],
        approved=True,
    )

    assert details["title"] == "Renewal review"
    assert listed["count"] == 1
    assert api.last_list_parameters["timeMax"].startswith("2027-01-11")
    assert updated["title"] == "Updated review"
    assert updated["start"]["dateTime"].startswith("2027-01-11T12:00")
    assert api.last_patch_parameters["sendUpdates"] == "all"
    assert repository.get_calendar_event(
        "company@example.com",
        event_id,
    )["event_data"]["title"] == "Updated review"

    with pytest.raises(ValueError, match="approved=true"):
        service.delete_calendar_event(event_id, approved=False)
    deleted = service.delete_calendar_event(event_id, approved=True)

    assert deleted["deleted"] is True
    assert event_id not in api.events_by_id
    assert repository.get_calendar_event(
        "company@example.com",
        event_id,
    )["status"] == "deleted"


def test_deadline_reminders_are_all_day_and_preserve_responsibility_boundary(
    tmp_path: Path,
) -> None:
    service, _, api = create_service(tmp_path)

    with pytest.raises(ValueError, match="approved=true"):
        service.create_deadline_reminder(
            contract_id="contract-1",
            due_date="2027-01-15",
            title="Monitor vendor delivery",
        )
    reminder = service.create_deadline_reminder(
        contract_id="contract-1",
        due_date="2027-01-15",
        title="Monitor vendor delivery",
        description="Check the monthly service report.",
        reminder_days_before=3,
        deadline_type="obligation",
        approved=True,
    )

    assert reminder["start"] == {"date": "2027-01-15"}
    assert reminder["end"] == {"date": "2027-01-16"}
    assert "calendar reminder does not change contractual responsibility" in (
        reminder["description"].lower()
    )
    assert "vendor remains responsible" not in reminder["description"].lower()
    assert api.last_insert_parameters["body"]["reminders"]["overrides"][0][
        "minutes"
    ] == 4320
    assert api.last_insert_parameters["body"]["start"]["date"] == "2027-01-15"


def test_availability_checks_calendar_and_attendee_calendars(
    tmp_path: Path,
) -> None:
    api = FakeGoogleCalendarAPI()
    api.busy_by_calendar["person@example.com"] = [
        {"start": "2027-01-10T10:00:00Z", "end": "2027-01-10T11:00:00Z"}
    ]
    service, _, _ = create_service(tmp_path, api)

    result = service.check_availability(
        "2027-01-10",
        "10:00",
        "11:00",
        attendees=["person@example.com"],
    )

    assert result["available"] is False
    assert "person@example.com" in result["busy_by_calendar"]


def test_calendar_service_rejects_bad_dates_zones_and_missing_contracts(
    tmp_path: Path,
) -> None:
    repository = create_repository(tmp_path)
    with pytest.raises(ValueError, match="Unknown IANA time zone"):
        CalendarService(FakeGoogleCalendarAPI(), repository, time_zone="Not/AZone")
    service = CalendarService(FakeGoogleCalendarAPI(), repository)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        service.get_calendar_events(start_date="2027-02-30")
    with pytest.raises(ValueError, match="after start_time"):
        service.check_availability("2027-01-10", "11:00", "10:00")
    with pytest.raises(LookupError, match="was not found"):
        service.find_contract_events("missing-contract")


def test_google_api_errors_do_not_expose_response_body() -> None:
    class FailedRequest:
        def execute(self) -> None:
            raise HttpError(
                Response({"status": 403}),
                b"private OAuth token body",
            )

    with pytest.raises(CalendarAPIError, match="HTTP 403") as error:
        CalendarService._execute(FailedRequest())
    assert "private OAuth token body" not in str(error.value)


def test_google_api_404_suggests_calendar_access_check() -> None:
    class FailedRequest:
        def execute(self) -> None:
            raise HttpError(Response({"status": 404}), b"not found")

    with pytest.raises(CalendarAPIError, match="calendar ID is correct") as error:
        CalendarService._execute(FailedRequest())
    assert error.value.status_code == 404


def test_calendar_oauth_config_reuses_existing_names_and_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_path = tmp_path / "oauth-client.json"
    token_path = tmp_path / "calendar-token.json"
    monkeypatch.setenv("GOOGLE_CALENDAR_CLIENT_SECRETS", str(client_path))
    monkeypatch.setenv("GOOGLE_CALENDAR_TOKEN_PATH", str(token_path))
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "employee@example.com")
    monkeypatch.setenv("GOOGLE_CALENDAR_TIME_ZONE", "Asia/Kolkata")

    config = load_calendar_config()

    assert config.client_secrets_path == client_path
    assert config.token_path == token_path
    assert config.calendar_id == "employee@example.com"
    assert config.time_zone == "Asia/Kolkata"


def test_calendar_oauth_loads_authorized_token_from_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ValidCredentials:
        valid = True

    credentials = ValidCredentials()
    monkeypatch.setenv("GOOGLE_CALENDAR_TOKEN_JSON", '{"token":"private"}')
    monkeypatch.setattr(
        auth.Credentials,
        "from_authorized_user_info",
        lambda info, scopes: credentials,
    )

    result = auth.load_user_credentials(
        tmp_path / "missing-oauth-client.json",
        tmp_path / "missing-calendar-token.json",
        auth.CALENDAR_SCOPES,
    )

    assert result is credentials


def test_expired_calendar_oauth_token_refreshes_without_logging_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ExpiredCredentials:
        valid = False
        expired = True
        refresh_token = "do-not-print-this-token"

        def refresh(self, request: Any) -> None:
            self.valid = True

        def to_json(self) -> str:
            return '{"token":"refreshed"}'

    token_path = tmp_path / "calendar-token.json"
    token_path.write_text("existing-token", encoding="utf-8")
    credentials = ExpiredCredentials()
    monkeypatch.setattr(
        auth.Credentials,
        "from_authorized_user_file",
        lambda path, scopes: credentials,
    )

    result = auth.load_user_credentials(
        tmp_path / "oauth-client.json",
        token_path,
        auth.CALENDAR_SCOPES,
    )

    assert result is credentials
    assert credentials.valid
    assert token_path.read_text(encoding="utf-8") == '{"token":"refreshed"}'


def test_calendar_oauth_refresh_failure_is_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ExpiredCredentials:
        valid = False
        expired = True
        refresh_token = "private-refresh-token"

        def refresh(self, request: Any) -> None:
            raise RefreshError("private-refresh-token")

    token_path = tmp_path / "calendar-token.json"
    token_path.write_text("existing-token", encoding="utf-8")
    monkeypatch.setattr(
        auth.Credentials,
        "from_authorized_user_file",
        lambda path, scopes: ExpiredCredentials(),
    )

    with pytest.raises(RuntimeError, match="could not be refreshed") as error:
        auth.load_user_credentials(
            tmp_path / "oauth-client.json",
            token_path,
            auth.CALENDAR_SCOPES,
        )
    assert "private-refresh-token" not in str(error.value)


def test_calendar_mcp_discovers_and_calls_eight_tools(tmp_path: Path) -> None:
    async def exercise() -> None:
        service, repository, api = create_service(tmp_path)
        server = create_server(calendar_service=service, repository=repository)
        names = {
            "create_calendar_event",
            "get_calendar_events",
            "get_event_details",
            "update_calendar_event",
            "delete_calendar_event",
            "check_calendar_availability",
            "create_deadline_reminder",
            "find_contract_events",
        }
        async with create_client_server_memory_streams() as (
            client_streams,
            server_streams,
        ):
            low_level_server = server._lowlevel_server
            server_task = asyncio.create_task(
                low_level_server.run(
                    *server_streams,
                    low_level_server.create_initialization_options(),
                )
            )
            try:
                async with ClientSession(*client_streams) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert {tool.name for tool in tools.tools} == names
                    create_tool = next(
                        tool
                        for tool in tools.tools
                        if tool.name == "create_calendar_event"
                    )
                    assert "approved" in create_tool.input_schema["required"]
                    result = await session.call_tool(
                        "create_calendar_event",
                        {
                            "title": "MCP protocol event",
                            "event_date": "2027-01-15",
                            "approved": True,
                            "contract_id": "contract-1",
                        },
                    )
                    assert not result.is_error
                    assert api.insert_count == 1
            finally:
                server_task.cancel()
                try:
                    await server_task
                except asyncio.CancelledError:
                    pass

    asyncio.run(exercise())


def _tool_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "is_error": False,
        "content": {
            "content": [
                {"type": "text", "text": json.dumps(payload)}
            ]
        },
    }


class FakeCalendarManager:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.discovered: list[tuple[str, str]] = []
        self.busy = False
        self.obligations: list[dict[str, Any]] = []

    def get_tool(self, server_name: str, tool_name: str) -> object:
        self.discovered.append((server_name, tool_name))
        return object()

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        self.calls.append((server_name, tool_name, arguments))
        if tool_name == "check_calendar_availability":
            return _tool_result({"available": not self.busy})
        if tool_name == "create_calendar_event":
            return _tool_result(
                {
                    "event_id": "event-1",
                    "title": arguments["title"],
                    "duplicate": False,
                }
            )
        if tool_name == "create_deadline_reminder":
            return _tool_result(
                {
                    "event_id": "deadline-1",
                    "title": arguments["title"],
                    "due_date": arguments["due_date"],
                }
            )
        if tool_name == "get_event_details":
            return _tool_result(
                {
                    "event_id": arguments["event_id"],
                    "title": "Existing event",
                    "start": {"date": "2027-01-15"},
                }
            )
        if tool_name == "get_contract":
            return _tool_result(
                {
                    "contract": {
                        "contract_id": "contract-1",
                        "contract_name": "Northstar Services Agreement",
                        "renewal_date": "2027-01-15",
                        "client_or_vendor": "Northstar",
                        "extracted_data": {"vendor_name": "Northstar"},
                    }
                }
            )
        if tool_name == "get_contract_obligations":
            return _tool_result({"obligations": self.obligations})
        if tool_name == "find_contract_events":
            return _tool_result({"contract_id": "contract-1", "events": []})
        return _tool_result({"count": 0, "events": []})


class FakeCalendarPlanner:
    def __init__(self, action: dict[str, Any]) -> None:
        self.action = action

    def with_structured_output(self, schema: type) -> "FakeCalendarPlanner":
        return self

    def invoke(self, prompt: str) -> dict[str, Any]:
        return self.action


def test_calendar_agent_proposes_then_checks_availability_and_creates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_calendar_event",
        "title": "Renewal review meeting",
        "event_date": "2027-01-15",
        "start_time": "10:00",
        "end_time": "11:00",
        "attendees": ["reviewer@example.com"],
        "event_type": "meeting",
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    agent = GoogleCalendarAgent(manager)
    request_state = {"request": "Schedule a renewal review meeting"}

    proposal = asyncio.run(agent.run(request_state))["calendar_result"]

    assert proposal["confirmation_required"] is True
    assert manager.calls == []

    result = asyncio.run(
        agent.run(
            {
                **request_state,
                "calendar_action": proposal["proposed_action"],
                "calendar_approved": True,
            }
        )
    )["calendar_result"]

    assert result["event_id"] == "event-1"
    assert [call[1] for call in manager.calls] == [
        "check_calendar_availability",
        "create_calendar_event",
    ]
    assert manager.calls[-1][2]["approved"] is True
    assert manager.discovered == [
        ("google_calendar", "check_calendar_availability"),
        ("google_calendar", "create_calendar_event"),
    ]


def test_calendar_agent_never_schedules_a_meeting_when_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_calendar_event",
        "title": "Renewal review meeting",
        "event_date": "2027-01-15",
        "start_time": "10:00",
        "end_time": "11:00",
        "event_type": "meeting",
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    manager.busy = True
    agent = GoogleCalendarAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "request": "Schedule a renewal review meeting",
                "calendar_action": action,
                "calendar_approved": True,
            }
        )
    )["calendar_result"]

    assert "not available" in result["summary"]
    assert [call[1] for call in manager.calls] == [
        "check_calendar_availability"
    ]


def test_calendar_agent_resolves_renewal_from_contract_before_proposing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_deadline_reminder",
        "contract_id": "contract-1",
        "deadline_type": "renewal",
        "reminder_days_before": 7,
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    agent = GoogleCalendarAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "request": "Create a calendar reminder for this contract renewal",
                "contract_id": "contract-1",
            }
        )
    )["calendar_result"]

    assert result["confirmation_required"] is True
    assert result["proposed_action"]["due_date"] == "2027-01-15"
    assert result["proposed_action"]["title"].startswith("Renewal reminder")
    assert manager.calls == [
        ("contract", "get_contract", {"contract_id": "contract-1"})
    ]


def test_calendar_agent_preserves_explicit_deadline_and_lead_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_deadline_reminder",
        "contract_id": "contract-1",
        "deadline_type": "renewal",
        "due_date": "2028-12-17",
        "reminder_days_before": 1,
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    agent = GoogleCalendarAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "request": (
                    "Create a calendar reminder for the contract end date, "
                    "2028-12-31, 14 days beforehand."
                ),
                "contract_id": "contract-1",
            }
        )
    )["calendar_result"]

    proposal = result["proposed_action"]
    assert proposal["due_date"] == "2028-12-31"
    assert proposal["deadline_type"] == "expiration"
    assert proposal["reminder_days_before"] == 14
    assert "deadline on 2028-12-31" in result["summary"]
    assert "notification: 2028-12-17" in result["summary"]


def test_calendar_agent_turns_dated_reminder_into_calendar_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_deadline_reminder",
        "deadline_type": "renewal",
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    agent = GoogleCalendarAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "request": (
                    "Create a reminder on 2027-08-09 regarding the renewal notice"
                )
            }
        )
    )["calendar_result"]

    assert result["confirmation_required"] is True
    assert result["proposed_action"]["action"] == "create_calendar_event"
    assert result["proposed_action"]["title"] == "Renewal notice"
    assert result["proposed_action"]["event_date"] == "2027-08-09"
    assert manager.calls == []


def test_calendar_agent_uses_only_selected_calendar_id() -> None:
    action = CalendarAction(
        action="create_calendar_event",
        title="Renewal review",
        event_date="2027-01-15",
        calendar_id="planner-invented-calendar",
    )

    default_action = GoogleCalendarAgent._apply_context(action, {})
    selected_action = GoogleCalendarAgent._apply_context(
        action,
        {"calendar_id": "selected-calendar"},
    )

    assert default_action.calendar_id is None
    assert selected_action.calendar_id == "selected-calendar"


def test_calendar_agent_keeps_vendor_obligation_with_vendor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    action = {
        "action": "create_deadline_reminder",
        "contract_id": "contract-1",
        "obligation_id": "obligation-1",
        "deadline_type": "obligation",
        "due_date": "2027-02-01",
    }
    monkeypatch.setattr(
        "app.agents.google_calendar_agent.get_chat_model",
        lambda **kwargs: FakeCalendarPlanner(action),
    )
    manager = FakeCalendarManager()
    manager.obligations = [
        {
            "obligation_id": "obligation-1",
            "due_date": "2027-02-01",
            "status": "pending",
            "obligation_data": {
                "description": "Deliver the monthly service report.",
                "responsible_party": "Northstar vendor",
            },
        }
    ]
    agent = GoogleCalendarAgent(manager)

    result = asyncio.run(
        agent.run(
            {
                "request": "Remind our team to monitor the vendor service report",
                "contract_id": "contract-1",
            }
        )
    )["calendar_result"]

    proposal = result["proposed_action"]
    assert proposal["title"].startswith("Monitor vendor obligation")
    assert "vendor remains responsible" in proposal["description"].lower()
    assert "attendees" not in proposal
    assert [call[1] for call in manager.calls] == [
        "get_contract",
        "get_contract_obligations",
    ]


def test_calendar_api_routes_list_events_and_pass_chat_to_graph() -> None:
    calls = []

    class FakeManager:
        async def call_tool(
            self,
            server_name: str,
            tool_name: str,
            arguments: dict[str, Any],
        ) -> dict[str, Any]:
            calls.append((server_name, tool_name, arguments))
            return _tool_result({"calendar_id": "primary", "events": [], "count": 0})

    class FakeOrchestrator:
        async def run(self, state: dict[str, Any]) -> dict[str, Any]:
            self.state = state
            return {"calendar_result": {"summary": "Calendar query completed"}}

    test_app = FastAPI()
    test_app.state.mcp_manager = FakeManager()
    orchestrator = FakeOrchestrator()
    test_app.state.orchestrator = orchestrator
    test_app.include_router(calendar_routes.router)

    with TestClient(test_app) as client:
        events = client.get(
            "/calendar/events?start_date=2027-01-01&calendar_id=primary"
        )
        assistant = client.post(
            "/calendar/assistant",
            json={
                "request": "Show my calendar events",
                "calendar_id": "primary",
            },
        )

    assert events.status_code == 200
    assert events.json()["count"] == 0
    assert assistant.status_code == 200
    assert orchestrator.state["intent"] == "calendar_management"
    assert calls[0][0:2] == ("google_calendar", "get_calendar_events")
