from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import uuid
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from email_validator import EmailNotValidError, validate_email
from googleapiclient.errors import HttpError

from app.database.repository import ContractRepository


class CalendarAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CalendarService:
    def __init__(
        self,
        api: Any,
        repository: ContractRepository,
        calendar_id: str = "primary",
        time_zone: str = "Asia/Kolkata",
    ) -> None:
        self.api = api
        self.repository = repository
        self.calendar_id = self._validate_calendar_id(calendar_id)
        try:
            self.time_zone = ZoneInfo(time_zone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA time zone: {time_zone}") from exc

    def check_availability(
        self,
        event_date: str,
        start_time: str,
        end_time: str,
        *,
        calendar_id: str | None = None,
        attendees: list[str] | None = None,
    ) -> dict[str, Any]:
        target_calendar = self._calendar_id(calendar_id)
        start, end = self._time_range(event_date, start_time, end_time)
        attendee_emails = self._normalize_attendees(attendees or [])
        calendar_ids = list(dict.fromkeys([target_calendar, *attendee_emails]))
        response = self._execute(
            self.api.freebusy().query(
                body={
                    "timeMin": start.isoformat(timespec="seconds"),
                    "timeMax": end.isoformat(timespec="seconds"),
                    "timeZone": str(self.time_zone),
                    "items": [{"id": item} for item in calendar_ids],
                }
            )
        )
        calendars = response.get("calendars", {})
        errors = [
            calendar
            for calendar in calendar_ids
            if calendars.get(calendar, {}).get("errors")
        ]
        if errors:
            raise CalendarAPIError(
                "Google Calendar could not check availability for every requested calendar."
            )
        busy_by_calendar = {
            calendar: [
                {"start": item.get("start"), "end": item.get("end")}
                for item in calendars.get(calendar, {}).get("busy", [])
            ]
            for calendar in calendar_ids
        }
        return {
            "available": not any(busy_by_calendar.values()),
            "calendar_id": target_calendar,
            "busy_by_calendar": busy_by_calendar,
        }

    def create_calendar_event(
        self,
        *,
        title: str,
        event_date: str,
        start_time: str | None = None,
        end_time: str | None = None,
        description: str = "",
        attendees: list[str] | None = None,
        contract_id: str | None = None,
        event_type: str = "general",
        calendar_id: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        if not approved:
            raise ValueError("approved=true is required to create a calendar event")
        title = self._required_text(title, "title", 255)
        target_calendar = self._calendar_id(calendar_id)
        clean_attendees = self._normalize_attendees(attendees or [])
        contract_id = self._optional_text(contract_id, "contract_id", 200)
        event_type = self._validate_event_type(event_type)
        body = self._event_body(
            title=title,
            event_date=event_date,
            start_time=start_time,
            end_time=end_time,
            description=description,
            attendees=clean_attendees,
        )
        return self._create_event(
            body=body,
            calendar_id=target_calendar,
            contract_id=contract_id,
            event_type=event_type,
        )

    def create_deadline_reminder(
        self,
        *,
        contract_id: str,
        due_date: str,
        title: str,
        description: str = "",
        reminder_days_before: int = 1,
        deadline_type: str = "obligation",
        calendar_id: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        if not approved:
            raise ValueError(
                "approved=true is required to create a deadline reminder"
            )
        contract_id = self._required_text(contract_id, "contract_id", 200)
        due = self._parse_date(due_date, "due_date")
        title = self._required_text(title, "title", 255)
        if reminder_days_before < 0 or reminder_days_before > 30:
            raise ValueError("reminder_days_before must be between 0 and 30")
        if deadline_type not in {"renewal", "expiration", "payment", "obligation"}:
            raise ValueError(
                "deadline_type must be renewal, expiration, payment, or obligation"
            )

        description = description.strip()
        if (
            deadline_type == "obligation"
            and "calendar reminder does not change contractual responsibility"
            not in description.casefold()
        ):
            description = (
                "Internal review reminder; this calendar reminder does not change "
                "contractual responsibility.\n\n"
                + description
            ).strip()
        body: dict[str, Any] = {
            "summary": title,
            "description": description,
            "start": {"date": due.isoformat()},
            "end": {"date": (due + timedelta(days=1)).isoformat()},
            "reminders": self._reminder_settings(reminder_days_before),
        }
        return self._create_event(
            body=body,
            calendar_id=self._calendar_id(calendar_id),
            contract_id=contract_id,
            event_type=deadline_type,
        )

    def get_calendar_events(
        self,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        max_results: int = 100,
        calendar_id: str | None = None,
    ) -> dict[str, Any]:
        if max_results < 1 or max_results > 250:
            raise ValueError("max_results must be between 1 and 250")
        target_calendar = self._calendar_id(calendar_id)
        lower = self._parse_date(start_date, "start_date") if start_date else (
            datetime.now(self.time_zone).date()
        )
        upper = self._parse_date(end_date, "end_date") if end_date else (
            lower + timedelta(days=60)
        )
        if upper < lower:
            raise ValueError("end_date must be on or after start_date")

        response = self._execute(
            self.api.events().list(
                calendarId=target_calendar,
                timeMin=self._at_start_of_day(lower).isoformat(),
                timeMax=self._at_start_of_day(
                    upper + timedelta(days=1)
                ).isoformat(),
                timeZone=str(self.time_zone),
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
        )
        events = [
            self._event_summary(event, target_calendar)
            for event in response.get("items", [])
        ]
        links = self.repository.get_calendar_event_links(
            target_calendar,
            [event["event_id"] for event in events],
        )
        for event in events:
            stored = links.get(event["event_id"])
            if stored:
                event["contract_id"] = stored["contract_id"]
                event["event_type"] = stored["event_type"]
        return {
            "calendar_id": target_calendar,
            "time_zone": str(self.time_zone),
            "count": len(events),
            "events": events,
        }

    def get_event_details(
        self,
        event_id: str,
        *,
        calendar_id: str | None = None,
    ) -> dict[str, Any]:
        event_id = self._validate_event_id(event_id)
        target_calendar = self._calendar_id(calendar_id)
        event = self._execute(
            self.api.events().get(
                calendarId=target_calendar,
                eventId=event_id,
            )
        )
        return self._event_summary(event, target_calendar, include_description=True)

    def update_calendar_event(
        self,
        *,
        event_id: str,
        title: str | None = None,
        description: str | None = None,
        event_date: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        attendees: list[str] | None = None,
        contract_id: str | None = None,
        calendar_id: str | None = None,
        approved: bool = False,
    ) -> dict[str, Any]:
        if not approved:
            raise ValueError("approved=true is required to update a calendar event")
        event_id = self._validate_event_id(event_id)
        target_calendar = self._calendar_id(calendar_id)
        if not any(
            value is not None
            for value in (
                title,
                description,
                event_date,
                start_time,
                end_time,
                attendees,
                contract_id,
            )
        ):
            raise ValueError("Provide at least one event field to update")

        existing = self._execute(
            self.api.events().get(
                calendarId=target_calendar,
                eventId=event_id,
            )
        )
        patch: dict[str, Any] = {}
        if title is not None:
            patch["summary"] = self._required_text(title, "title", 255)
        if description is not None:
            patch["description"] = description.strip()
        if attendees is not None:
            clean_attendees = self._normalize_attendees(attendees)
            patch["attendees"] = [
                {"email": email} for email in clean_attendees
            ]
        if any(value is not None for value in (event_date, start_time, end_time)):
            patch.update(
                self._updated_time_fields(
                    existing,
                    event_date=event_date,
                    start_time=start_time,
                    end_time=end_time,
                )
            )

        current_private = (
            existing.get("extendedProperties", {}).get("private", {})
        )
        saved_contract_id = (
            self._optional_text(contract_id, "contract_id", 200)
            if contract_id is not None
            else current_private.get("contract_id") or None
        )
        if saved_contract_id is not None:
            patch["extendedProperties"] = {
                "private": {
                    **current_private,
                    "contract_id": saved_contract_id,
                }
            }

        response = self._execute(
            self.api.events().patch(
                calendarId=target_calendar,
                eventId=event_id,
                body=patch,
                sendUpdates="all" if attendees is not None else "none",
            )
        )
        event_type = current_private.get("event_type", "general")
        duplicate_key = self._external_duplicate_key(target_calendar, event_id)
        record = self._event_summary(
            response,
            target_calendar,
            include_description=True,
        )
        self.repository.save_calendar_event_record(
            calendar_id=target_calendar,
            event_id=event_id,
            contract_id=saved_contract_id,
            event_type=event_type,
            duplicate_key=duplicate_key,
            event_data=record,
        )
        return record

    def delete_calendar_event(
        self,
        event_id: str,
        *,
        approved: bool,
        calendar_id: str | None = None,
    ) -> dict[str, Any]:
        if not approved:
            raise ValueError(
                "approved=true is required to delete a calendar event"
            )
        event_id = self._validate_event_id(event_id)
        target_calendar = self._calendar_id(calendar_id)
        self._execute(
            self.api.events().delete(
                calendarId=target_calendar,
                eventId=event_id,
                sendUpdates="all",
            )
        )
        self.repository.mark_calendar_event_deleted(target_calendar, event_id)
        return {
            "calendar_id": target_calendar,
            "event_id": event_id,
            "deleted": True,
        }

    def find_contract_events(
        self,
        contract_id: str,
        *,
        calendar_id: str | None = None,
    ) -> dict[str, Any]:
        contract_id = self._required_text(contract_id, "contract_id", 200)
        if self.repository.get_contract(contract_id) is None:
            raise LookupError(f"Contract {contract_id} was not found")
        target_calendar = self._calendar_id(calendar_id)
        records = self.repository.get_calendar_events_for_contract(
            contract_id,
            calendar_id=target_calendar,
        )
        return {
            "contract_id": contract_id,
            "calendar_id": target_calendar,
            "count": len(records),
            "events": [record["event_data"] for record in records],
        }

    def _create_event(
        self,
        *,
        body: dict[str, Any],
        calendar_id: str,
        contract_id: str | None,
        event_type: str,
    ) -> dict[str, Any]:
        duplicate_key = self._duplicate_key(
            calendar_id=calendar_id,
            contract_id=contract_id,
            event_type=event_type,
            body=body,
        )
        reservation = self.repository.reserve_calendar_event(
            record_id=str(uuid.uuid4()),
            calendar_id=calendar_id,
            event_id=uuid.uuid4().hex,
            contract_id=contract_id,
            event_type=event_type,
            duplicate_key=duplicate_key,
            event_data={},
        )
        reserved = reservation["event"]
        if not reservation["created"] and reserved["status"] == "active":
            try:
                existing = self._execute(
                    self.api.events().get(
                        calendarId=calendar_id,
                        eventId=reserved["event_id"],
                    )
                )
            except CalendarAPIError as exc:
                if exc.status_code != 404:
                    raise
                self.repository.mark_calendar_event_deleted(
                    calendar_id,
                    reserved["event_id"],
                )
                return self._create_event(
                    body=body,
                    calendar_id=calendar_id,
                    contract_id=contract_id,
                    event_type=event_type,
                )
            result = self._event_summary(
                existing,
                calendar_id,
                include_description=True,
            )
            result["duplicate"] = True
            return result

        event_body = {
            **body,
            "id": reserved["event_id"],
            "extendedProperties": {
                "private": {
                    "contract_id": contract_id or "",
                    "event_type": event_type,
                    "duplicate_key": duplicate_key,
                }
            },
        }
        try:
            response = self._execute(
                self.api.events().insert(
                    calendarId=calendar_id,
                    body=event_body,
                    sendUpdates="all" if body.get("attendees") else "none",
                )
            )
        except CalendarAPIError as exc:
            if exc.status_code != 409:
                raise
            response = self._execute(
                self.api.events().get(
                    calendarId=calendar_id,
                    eventId=reserved["event_id"],
                )
            )
            private = response.get("extendedProperties", {}).get("private", {})
            if private.get("duplicate_key") != duplicate_key:
                raise CalendarAPIError(
                    "The Google Calendar event ID is already in use."
                ) from None

        result = self._event_summary(
            response,
            calendar_id,
            include_description=True,
        )
        self.repository.complete_calendar_event(
            reserved["record_id"],
            result,
        )
        result["duplicate"] = not reservation["created"]
        return result

    def _event_body(
        self,
        *,
        title: str,
        event_date: str,
        start_time: str | None,
        end_time: str | None,
        description: str,
        attendees: list[str],
    ) -> dict[str, Any]:
        parsed_date = self._parse_date(event_date, "event_date")
        body: dict[str, Any] = {
            "summary": title,
            "description": description.strip(),
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": 0}],
            },
        }
        if (start_time is None) != (end_time is None):
            raise ValueError("start_time and end_time must be provided together")
        if start_time is None:
            body["start"] = {"date": parsed_date.isoformat()}
            body["end"] = {
                "date": (parsed_date + timedelta(days=1)).isoformat()
            }
        else:
            start, end = self._time_range(event_date, start_time, end_time or "")
            body["start"] = {
                "dateTime": start.isoformat(timespec="seconds"),
                "timeZone": str(self.time_zone),
            }
            body["end"] = {
                "dateTime": end.isoformat(timespec="seconds"),
                "timeZone": str(self.time_zone),
            }
        if attendees:
            body["attendees"] = [{"email": email} for email in attendees]
        return body

    def _updated_time_fields(
        self,
        event: dict[str, Any],
        *,
        event_date: str | None,
        start_time: str | None,
        end_time: str | None,
    ) -> dict[str, Any]:
        original_start = event.get("start", {})
        original_end = event.get("end", {})
        if "date" in original_start:
            if start_time is not None or end_time is not None:
                raise ValueError(
                    "All-day events can only be updated by date"
                )
            if event_date is None:
                raise ValueError("event_date is required for an all-day event")
            old_start = self._parse_date(original_start["date"], "event start")
            old_end = self._parse_date(original_end["date"], "event end")
            new_start = self._parse_date(event_date, "event_date")
            duration = old_end - old_start
            return {
                "start": {"date": new_start.isoformat()},
                "end": {"date": (new_start + duration).isoformat()},
            }

        old_start = self._parse_event_datetime(original_start.get("dateTime"))
        old_end = self._parse_event_datetime(original_end.get("dateTime"))
        start_local = old_start.astimezone(self.time_zone)
        end_local = old_end.astimezone(self.time_zone)
        duration = old_end - old_start
        if event_date is not None:
            new_date = self._parse_date(event_date, "event_date")
            day_offset = end_local.date() - start_local.date()
            start_local = self._at_date_and_time(
                new_date,
                start_local.timetz().replace(tzinfo=None),
            )
            end_local = self._at_date_and_time(
                new_date + day_offset,
                end_local.timetz().replace(tzinfo=None),
            )
        if start_time is not None:
            parsed_start = self._parse_time(start_time, "start_time")
            start_local = self._at_date_and_time(start_local.date(), parsed_start)
            if end_time is None:
                end_local = start_local + duration
        if end_time is not None:
            parsed_end = self._parse_time(end_time, "end_time")
            end_local = self._at_date_and_time(end_local.date(), parsed_end)
        if end_local <= start_local:
            raise ValueError("The new event end must be after its start")
        return {
            "start": {
                "dateTime": start_local.isoformat(timespec="seconds"),
                "timeZone": str(self.time_zone),
            },
            "end": {
                "dateTime": end_local.isoformat(timespec="seconds"),
                "timeZone": str(self.time_zone),
            },
        }

    def _event_summary(
        self,
        event: dict[str, Any],
        calendar_id: str,
        *,
        include_description: bool = False,
    ) -> dict[str, Any]:
        private = event.get("extendedProperties", {}).get("private", {})
        result = {
            "event_id": event.get("id"),
            "calendar_id": calendar_id,
            "title": event.get("summary", ""),
            "start": event.get("start"),
            "end": event.get("end"),
            "status": event.get("status", "confirmed"),
            "html_link": event.get("htmlLink"),
            "contract_id": private.get("contract_id") or None,
            "event_type": private.get("event_type", "general"),
            "attendees": [
                attendee.get("email")
                for attendee in event.get("attendees", [])
                if attendee.get("email")
            ],
        }
        if include_description:
            result["description"] = event.get("description", "")
        stored = self.repository.get_calendar_event(
            calendar_id,
            str(event.get("id", "")),
        )
        if stored and stored["status"] == "active":
            result["contract_id"] = stored["contract_id"]
            result["event_type"] = stored["event_type"]
        return result

    def _time_range(
        self,
        event_date: str,
        start_time: str,
        end_time: str,
    ) -> tuple[datetime, datetime]:
        parsed_date = self._parse_date(event_date, "event_date")
        parsed_start = self._parse_time(start_time, "start_time")
        parsed_end = self._parse_time(end_time, "end_time")
        start = self._at_date_and_time(parsed_date, parsed_start)
        end = self._at_date_and_time(parsed_date, parsed_end)
        if end <= start:
            raise ValueError("end_time must be after start_time on the same date")
        return start, end

    def _at_start_of_day(self, value: date) -> datetime:
        return self._at_date_and_time(value, time.min)

    def _at_date_and_time(self, day: date, clock: time) -> datetime:
        local = datetime.combine(day, clock, tzinfo=self.time_zone)
        round_trip = (
            local.astimezone(timezone.utc)
            .astimezone(self.time_zone)
            .replace(tzinfo=None)
        )
        if round_trip != local.replace(tzinfo=None):
            raise ValueError("The selected local time does not exist in this time zone")
        return local

    @staticmethod
    def _parse_date(value: str, field_name: str) -> date:
        try:
            parsed = date.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} must use YYYY-MM-DD format") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"{field_name} must use YYYY-MM-DD format")
        return parsed

    @staticmethod
    def _parse_time(value: str, field_name: str) -> time:
        try:
            parsed = time.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} must use HH:MM 24-hour format") from exc
        if parsed.strftime("%H:%M") != value:
            raise ValueError(f"{field_name} must use HH:MM 24-hour format")
        return parsed

    @staticmethod
    def _parse_event_datetime(value: str | None) -> datetime:
        if not value:
            raise ValueError("The event contains no date/time")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("The event contains an invalid date/time") from exc
        if parsed.tzinfo is None:
            raise ValueError("The event date/time is missing a timezone")
        return parsed

    @staticmethod
    def _required_text(value: str, field_name: str, max_length: int) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field_name} must be text")
        result = value.strip()
        if not result:
            raise ValueError(f"{field_name} must not be empty")
        if len(result) > max_length:
            raise ValueError(f"{field_name} must be at most {max_length} characters")
        return result

    @classmethod
    def _optional_text(
        cls,
        value: str | None,
        field_name: str,
        max_length: int,
    ) -> str | None:
        if value is None:
            return None
        return cls._required_text(value, field_name, max_length)

    @staticmethod
    def _normalize_attendees(attendees: list[str]) -> list[str]:
        normalized: list[str] = []
        for attendee in attendees:
            try:
                email = validate_email(
                    attendee.strip(),
                    check_deliverability=False,
                ).normalized
            except (EmailNotValidError, AttributeError) as exc:
                raise ValueError("attendees must contain valid email addresses") from exc
            if len(email) > 254:
                raise ValueError("attendee email addresses must be at most 254 characters")
            normalized.append(email)
        return list(dict.fromkeys(normalized))

    @classmethod
    def _validate_calendar_id(cls, calendar_id: str) -> str:
        return cls._required_text(calendar_id, "calendar_id", 256)

    def _calendar_id(self, calendar_id: str | None) -> str:
        return self._validate_calendar_id(calendar_id or self.calendar_id)

    @staticmethod
    def _validate_event_id(event_id: str) -> str:
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("event_id must not be empty")
        if len(event_id.strip()) > 1024:
            raise ValueError("event_id must be at most 1024 characters")
        return event_id.strip()

    @staticmethod
    def _validate_event_type(event_type: str) -> str:
        allowed = {
            "general",
            "meeting",
            "renewal",
            "expiration",
            "payment",
            "obligation",
        }
        if event_type not in allowed:
            raise ValueError("event_type is not supported")
        return event_type

    @staticmethod
    def _reminder_settings(days_before: int) -> dict[str, Any]:
        if days_before == 0:
            return {"useDefault": True}
        return {
            "useDefault": False,
            "overrides": [
                {"method": "popup", "minutes": days_before * 24 * 60}
            ],
        }

    @staticmethod
    def _duplicate_key(
        *,
        calendar_id: str,
        contract_id: str | None,
        event_type: str,
        body: dict[str, Any],
    ) -> str:
        canonical = {
            "calendar_id": calendar_id,
            "contract_id": contract_id,
            "event_type": event_type,
            "title": body.get("summary", "").strip().casefold(),
            "start": body.get("start"),
            "end": body.get("end"),
            "attendees": sorted(
                item.get("email", "").casefold()
                for item in body.get("attendees", [])
            ),
        }
        serialized = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @staticmethod
    def _external_duplicate_key(calendar_id: str, event_id: str) -> str:
        value = f"external:{calendar_id}:{event_id}"
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _execute(request: Any) -> Any:
        try:
            return request.execute()
        except HttpError as exc:
            status = getattr(exc.resp, "status", None)
            if status == 401:
                raise CalendarAPIError(
                    "Google Calendar authorization is invalid (HTTP 401). "
                    "Reauthorize the existing account.",
                    status_code=status,
                ) from None
            if status == 403:
                raise CalendarAPIError(
                    "Google Calendar access was denied (HTTP 403). Confirm the "
                    "authorized account can access this calendar and has Calendar "
                    "event permission.",
                    status_code=status,
                ) from None
            if status == 404:
                raise CalendarAPIError(
                    "Google Calendar could not find the target calendar or event "
                    "(HTTP 404). Confirm the calendar ID is correct and accessible "
                    "to the authorized account; event creation also requires "
                    "editor permission.",
                    status_code=status,
                ) from None
            suffix = f" (HTTP {status})" if status is not None else ""
            raise CalendarAPIError(
                f"Google Calendar API request failed{suffix}.",
                status_code=status,
            ) from exc
