import sqlite3
from typing import Annotated, Any, Callable, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from .services import CalendarAPIError, CalendarService


CalendarDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
ClockTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]
CalendarId = Annotated[str | None, Field(min_length=1, max_length=256)]
EventId = Annotated[str, Field(min_length=1, max_length=1024)]
ContractId = Annotated[str, Field(min_length=1, max_length=200)]
Attendees = Annotated[
    list[Annotated[str, Field(min_length=3, max_length=254)]],
    Field(max_length=100),
]
DeadlineType = Literal["renewal", "expiration", "payment", "obligation"]
EventType = Literal[
    "general",
    "meeting",
    "renewal",
    "expiration",
    "payment",
    "obligation",
]


def register_tools(server: MCPServer, service: CalendarService) -> None:
    @server.tool(
        name="create_calendar_event",
        description=(
            "Create an all-day or timed event in the selected employee/company "
            "calendar. Requires approved=true. Attendees receive invitations."
        ),
    )
    def create_calendar_event(
        title: Annotated[str, Field(min_length=1, max_length=255)],
        event_date: CalendarDate,
        approved: bool,
        start_time: ClockTime | None = None,
        end_time: ClockTime | None = None,
        description: Annotated[str, Field(max_length=8192)] = "",
        attendees: Attendees | None = None,
        contract_id: ContractId | None = None,
        event_type: EventType = "general",
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.create_calendar_event,
            title=title,
            event_date=event_date,
            approved=approved,
            start_time=start_time,
            end_time=end_time,
            description=description,
            attendees=attendees,
            contract_id=contract_id,
            event_type=event_type,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="get_calendar_events",
        description="List calendar events within an inclusive date range.",
    )
    def get_calendar_events(
        start_date: CalendarDate | None = None,
        end_date: CalendarDate | None = None,
        max_results: Annotated[int, Field(ge=1, le=250)] = 100,
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.get_calendar_events,
            start_date=start_date,
            end_date=end_date,
            max_results=max_results,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="get_event_details",
        description="Retrieve details for one event in the selected calendar.",
    )
    def get_event_details(
        event_id: EventId,
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.get_event_details,
            event_id,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="update_calendar_event",
        description=(
            "Update an existing event. Requires approved=true; at least one "
            "field must be supplied. Attendee changes send updated invitations."
        ),
    )
    def update_calendar_event(
        event_id: EventId,
        approved: bool,
        title: Annotated[str, Field(min_length=1, max_length=255)] | None = None,
        description: Annotated[str, Field(max_length=8192)] | None = None,
        event_date: CalendarDate | None = None,
        start_time: ClockTime | None = None,
        end_time: ClockTime | None = None,
        attendees: Attendees | None = None,
        contract_id: ContractId | None = None,
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.update_calendar_event,
            event_id=event_id,
            approved=approved,
            title=title,
            description=description,
            event_date=event_date,
            start_time=start_time,
            end_time=end_time,
            attendees=attendees,
            contract_id=contract_id,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="delete_calendar_event",
        description=(
            "Permanently delete an event and notify attendees. "
            "Requires approved=true."
        ),
    )
    def delete_calendar_event(
        event_id: EventId,
        approved: bool,
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.delete_calendar_event,
            event_id,
            approved=approved,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="check_calendar_availability",
        description=(
            "Check a time slot on the selected calendar and any supplied "
            "attendee calendars before scheduling."
        ),
    )
    def check_calendar_availability(
        event_date: CalendarDate,
        start_time: ClockTime,
        end_time: ClockTime,
        calendar_id: CalendarId = None,
        attendees: Attendees | None = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.check_availability,
            event_date,
            start_time,
            end_time,
            calendar_id=calendar_id,
            attendees=attendees,
        )

    @server.tool(
        name="create_deadline_reminder",
        description=(
            "Create an all-day Google Calendar reminder for a contract renewal, "
            "expiration, payment, or obligation due date. Requires approved=true. "
            "Obligation reminders are for internal monitoring; they do not assign "
            "the vendor's contractual responsibility to an employee."
        ),
    )
    def create_deadline_reminder(
        contract_id: ContractId,
        due_date: CalendarDate,
        title: Annotated[str, Field(min_length=1, max_length=255)],
        approved: bool,
        description: Annotated[str, Field(max_length=8192)] = "",
        reminder_days_before: Annotated[int, Field(ge=0, le=30)] = 1,
        deadline_type: DeadlineType = "obligation",
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.create_deadline_reminder,
            contract_id=contract_id,
            due_date=due_date,
            title=title,
            approved=approved,
            description=description,
            reminder_days_before=reminder_days_before,
            deadline_type=deadline_type,
            calendar_id=calendar_id,
        )

    @server.tool(
        name="find_contract_events",
        description="Find active calendar events associated with a saved contract ID.",
    )
    def find_contract_events(
        contract_id: ContractId,
        calendar_id: CalendarId = None,
    ) -> dict[str, Any]:
        return _invoke(
            service.find_contract_events,
            contract_id,
            calendar_id=calendar_id,
        )


def _invoke(
    operation: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    try:
        return operation(*args, **kwargs)
    except (CalendarAPIError, ValueError, LookupError) as exc:
        raise ToolError(str(exc)) from exc
    except sqlite3.Error:
        raise ToolError("Calendar event tracking failed in the local database.") from None
