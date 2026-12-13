import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .connection import open_connection
from .initialization import initialize_database


class ContractRepository:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with open_connection(self.database_path) as connection:
            initialize_database(connection)

    def save_contract(
        self,
        *,
        contract_id: str | None,
        contract_name: str,
        client_or_vendor: str | None,
        document_path: str | None,
        extracted_data: dict[str, Any],
        status: str,
    ) -> dict[str, Any]:
        contract_id = contract_id or str(uuid.uuid4())
        now = self._utc_now()
        extracted_json = json.dumps(extracted_data, ensure_ascii=False)
        start_date = self._date_value(extracted_data, "start_date")
        end_date = self._date_value(extracted_data, "end_date")
        renewal_date = self._date_value(extracted_data, "renewal_date")

        with open_connection(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO contracts (
                    contract_id, contract_name, client_or_vendor, document_path,
                    extracted_data, status, start_date, end_date, renewal_date,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(contract_id) DO UPDATE SET
                    contract_name = excluded.contract_name,
                    client_or_vendor = excluded.client_or_vendor,
                    document_path = excluded.document_path,
                    extracted_data = excluded.extracted_data,
                    status = excluded.status,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    renewal_date = excluded.renewal_date,
                    updated_at = excluded.updated_at
                """,
                (
                    contract_id,
                    contract_name,
                    client_or_vendor,
                    document_path,
                    extracted_json,
                    status,
                    start_date,
                    end_date,
                    renewal_date,
                    now,
                    now,
                ),
            )
            self._sync_extracted_obligations(
                connection, contract_id, extracted_data, now
            )
            row = connection.execute(
                "SELECT * FROM contracts WHERE contract_id = ?", (contract_id,)
            ).fetchone()
        return self._contract_row(row)

    def get_contract(self, contract_id: str) -> dict[str, Any] | None:
        with open_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM contracts WHERE contract_id = ?", (contract_id,)
            ).fetchone()
        return self._contract_row(row) if row else None

    def delete_contract(self, contract_id: str) -> dict[str, Any] | None:
        with open_connection(self.database_path) as connection:
            row = connection.execute(
                "SELECT * FROM contracts WHERE contract_id = ?",
                (contract_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "DELETE FROM contracts WHERE contract_id = ?",
                (contract_id,),
            )
        return self._contract_row(row)

    def reserve_calendar_event(
        self,
        *,
        record_id: str,
        calendar_id: str,
        event_id: str,
        contract_id: str | None,
        event_type: str,
        duplicate_key: str,
        event_data: dict[str, Any],
    ) -> dict[str, Any]:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            if contract_id is not None and connection.execute(
                "SELECT 1 FROM contracts WHERE contract_id = ?",
                (contract_id,),
            ).fetchone() is None:
                raise LookupError(f"Contract {contract_id} was not found")

            existing = connection.execute(
                """
                SELECT * FROM calendar_events
                WHERE calendar_id = ? AND duplicate_key = ?
                  AND status IN ('pending', 'active')
                """,
                (calendar_id, duplicate_key),
            ).fetchone()
            if existing is not None:
                return {
                    "created": False,
                    "event": self._calendar_event_row(existing),
                }

            try:
                connection.execute(
                    """
                    INSERT INTO calendar_events (
                        record_id, calendar_id, event_id, contract_id, event_type,
                        duplicate_key, event_data, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                    """,
                    (
                        record_id,
                        calendar_id,
                        event_id,
                        contract_id,
                        event_type,
                        duplicate_key,
                        json.dumps(event_data, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError:
                existing = connection.execute(
                    """
                    SELECT * FROM calendar_events
                    WHERE calendar_id = ? AND duplicate_key = ?
                      AND status IN ('pending', 'active')
                    """,
                    (calendar_id, duplicate_key),
                ).fetchone()
                if existing is None:
                    raise
                return {
                    "created": False,
                    "event": self._calendar_event_row(existing),
                }
            row = connection.execute(
                "SELECT * FROM calendar_events WHERE record_id = ?",
                (record_id,),
            ).fetchone()
        return {
            "created": True,
            "event": self._calendar_event_row(row),
        }

    def complete_calendar_event(
        self,
        record_id: str,
        event_data: dict[str, Any],
    ) -> dict[str, Any]:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE calendar_events
                SET event_data = ?, status = 'active', updated_at = ?
                WHERE record_id = ? AND status IN ('pending', 'active')
                """,
                (json.dumps(event_data, ensure_ascii=False), now, record_id),
            )
            if cursor.rowcount == 0:
                raise LookupError("Calendar event reservation was not found")
            row = connection.execute(
                "SELECT * FROM calendar_events WHERE record_id = ?",
                (record_id,),
            ).fetchone()
        return self._calendar_event_row(row)

    def get_calendar_event(
        self,
        calendar_id: str,
        event_id: str,
    ) -> dict[str, Any] | None:
        with open_connection(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM calendar_events
                WHERE calendar_id = ? AND event_id = ?
                """,
                (calendar_id, event_id),
            ).fetchone()
        return self._calendar_event_row(row) if row else None

    def save_calendar_event_record(
        self,
        *,
        calendar_id: str,
        event_id: str,
        contract_id: str | None,
        event_type: str,
        duplicate_key: str,
        event_data: dict[str, Any],
    ) -> dict[str, Any]:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            if contract_id is not None and connection.execute(
                "SELECT 1 FROM contracts WHERE contract_id = ?",
                (contract_id,),
            ).fetchone() is None:
                raise LookupError(f"Contract {contract_id} was not found")

            existing = connection.execute(
                """
                SELECT record_id FROM calendar_events
                WHERE calendar_id = ? AND event_id = ?
                """,
                (calendar_id, event_id),
            ).fetchone()
            if existing is None:
                record_id = str(uuid.uuid4())
                connection.execute(
                    """
                    INSERT INTO calendar_events (
                        record_id, calendar_id, event_id, contract_id, event_type,
                        duplicate_key, event_data, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)
                    """,
                    (
                        record_id,
                        calendar_id,
                        event_id,
                        contract_id,
                        event_type,
                        duplicate_key,
                        json.dumps(event_data, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
            else:
                connection.execute(
                    """
                    UPDATE calendar_events
                    SET contract_id = ?, event_type = ?, event_data = ?,
                        status = 'active', updated_at = ?
                    WHERE calendar_id = ? AND event_id = ?
                    """,
                    (
                        contract_id,
                        event_type,
                        json.dumps(event_data, ensure_ascii=False),
                        now,
                        calendar_id,
                        event_id,
                    ),
                )
            row = connection.execute(
                """
                SELECT * FROM calendar_events
                WHERE calendar_id = ? AND event_id = ?
                """,
                (calendar_id, event_id),
            ).fetchone()
        return self._calendar_event_row(row)

    def get_calendar_events_for_contract(
        self,
        contract_id: str,
        *,
        calendar_id: str | None = None,
    ) -> list[dict[str, Any]]:
        conditions = ["contract_id = ?", "status = 'active'"]
        parameters: list[Any] = [contract_id]
        if calendar_id:
            conditions.append("calendar_id = ?")
            parameters.append(calendar_id)
        with open_connection(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM calendar_events WHERE "
                + " AND ".join(conditions)
                + " ORDER BY updated_at DESC",
                parameters,
            ).fetchall()
        return [self._calendar_event_row(row) for row in rows]

    def get_calendar_event_links(
        self,
        calendar_id: str,
        event_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        if not event_ids:
            return {}
        placeholders = ",".join("?" for _ in event_ids)
        with open_connection(self.database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM calendar_events "
                "WHERE calendar_id = ? AND event_id IN ("
                + placeholders
                + ") AND status = 'active'",
                [calendar_id, *event_ids],
            ).fetchall()
        return {
            row["event_id"]: self._calendar_event_row(row)
            for row in rows
        }

    def update_calendar_event_record(
        self,
        calendar_id: str,
        event_id: str,
        event_data: dict[str, Any],
    ) -> dict[str, Any]:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE calendar_events
                SET event_data = ?, status = 'active', updated_at = ?
                WHERE calendar_id = ? AND event_id = ? AND status = 'active'
                """,
                (
                    json.dumps(event_data, ensure_ascii=False),
                    now,
                    calendar_id,
                    event_id,
                ),
            )
            if cursor.rowcount == 0:
                raise LookupError("Tracked calendar event was not found")
            row = connection.execute(
                """
                SELECT * FROM calendar_events
                WHERE calendar_id = ? AND event_id = ?
                """,
                (calendar_id, event_id),
            ).fetchone()
        return self._calendar_event_row(row)

    def mark_calendar_event_deleted(
        self,
        calendar_id: str,
        event_id: str,
    ) -> dict[str, Any] | None:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            connection.execute(
                """
                UPDATE calendar_events
                SET status = 'deleted', updated_at = ?
                WHERE calendar_id = ? AND event_id = ?
                """,
                (now, calendar_id, event_id),
            )
            row = connection.execute(
                """
                SELECT * FROM calendar_events
                WHERE calendar_id = ? AND event_id = ?
                """,
                (calendar_id, event_id),
            ).fetchone()
        return self._calendar_event_row(row) if row else None

    def list_contracts(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        parameters: list[Any] = []
        if status:
            conditions.append("status = ?")
            parameters.append(status)
        if search:
            conditions.append(
                "(contract_name LIKE ? OR client_or_vendor LIKE ?)"
            )
            pattern = f"%{search}%"
            parameters.extend((pattern, pattern))
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        parameters.extend((limit, offset))
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                "SELECT * FROM contracts"
                + where
                + " ORDER BY created_at DESC LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return [self._contract_row(row) for row in rows]

    def get_contract_obligations(
        self,
        contract_id: str,
        *,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        conditions = ["contract_id = ?"]
        parameters: list[Any] = [contract_id]
        if status:
            conditions.append("status = ?")
            parameters.append(status)
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                "SELECT * FROM obligations WHERE "
                + " AND ".join(conditions)
                + " ORDER BY COALESCE(due_date, '9999-12-31'), obligation_id",
                parameters,
            ).fetchall()
        return [self._obligation_row(row) for row in rows]

    def get_all_obligations(
        self,
        *,
        status: str | None = None,
        limit: int = 5000,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        parameters: list[Any] = []
        if status:
            conditions.append("o.status = ?")
            parameters.append(status)
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        parameters.extend((limit, offset))
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                """
                SELECT o.*, c.contract_name, c.client_or_vendor
                FROM obligations o
                JOIN contracts c ON c.contract_id = o.contract_id
                """
                + where
                + " ORDER BY COALESCE(o.due_date, '9999-12-31'), o.obligation_id"
                + " LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return [self._obligation_row(row) for row in rows]

    def update_obligation_status(
        self, obligation_id: str, status: str
    ) -> dict[str, Any] | None:
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            cursor = connection.execute(
                """
                UPDATE obligations
                SET status = ?, updated_at = ?
                WHERE obligation_id = ?
                """,
                (status, now, obligation_id),
            )
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM obligations WHERE obligation_id = ?", (obligation_id,)
            ).fetchone()
        return self._obligation_row(row)

    def get_upcoming_deadlines(
        self, *, within_days: int, include_overdue: bool = False
    ) -> list[dict[str, Any]]:
        today = date.today()
        end = today + timedelta(days=within_days)
        deadlines: list[dict[str, Any]] = []

        with open_connection(self.database_path) as connection:
            obligation_rows = connection.execute(
                """
                SELECT obligation_id, contract_id, obligation_data,
                       due_date, status, assigned_employee_id
                FROM obligations
                WHERE due_date IS NOT NULL
                  AND status != 'completed'
                  AND due_date <= ?
                """,
                (end.isoformat(),),
            ).fetchall()
            contract_rows = connection.execute(
                """
                SELECT contract_id, contract_name, extracted_data,
                       end_date, renewal_date, status
                FROM contracts
                WHERE status = 'active'
                  AND (end_date <= ? OR renewal_date <= ?)
                """,
                (end.isoformat(), end.isoformat()),
            ).fetchall()

        for row in obligation_rows:
            due = row["due_date"]
            if include_overdue or due >= today.isoformat():
                deadlines.append(
                    {
                        "deadline_type": "obligation",
                        "contract_id": row["contract_id"],
                        "item_id": row["obligation_id"],
                        "due_date": due,
                        "status": row["status"],
                        "assigned_employee_id": row["assigned_employee_id"],
                        "details": json.loads(row["obligation_data"]),
                    }
                )

        for row in contract_rows:
            extracted = json.loads(row["extracted_data"])
            for field_name, deadline_type in (
                ("end_date", "contract_expiration"),
                ("renewal_date", "renewal"),
            ):
                due = row[field_name]
                if due and due <= end.isoformat():
                    if include_overdue or due >= today.isoformat():
                        deadlines.append(
                            {
                                "deadline_type": deadline_type,
                                "contract_id": row["contract_id"],
                                "item_id": row["contract_id"],
                                "contract_name": row["contract_name"],
                                "due_date": due,
                                "status": row["status"],
                                "details": extracted,
                            }
                        )
        deadlines.sort(key=lambda item: item["due_date"])
        return deadlines

    def save_contract_version(
        self,
        *,
        contract_id: str,
        version_number: int,
        document_path: str | None,
        extracted_data: dict[str, Any],
    ) -> dict[str, Any]:
        if self.get_contract(contract_id) is None:
            raise LookupError(f"Contract {contract_id} was not found")
        version_id = str(uuid.uuid4())
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            connection.execute(
                """
                INSERT INTO contract_versions (
                    version_id, contract_id, version_number,
                    document_path, extracted_data, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(contract_id, version_number) DO UPDATE SET
                    document_path = excluded.document_path,
                    extracted_data = excluded.extracted_data
                """,
                (
                    version_id,
                    contract_id,
                    version_number,
                    document_path,
                    json.dumps(extracted_data, ensure_ascii=False),
                    now,
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM contract_versions
                WHERE contract_id = ? AND version_number = ?
                """,
                (contract_id, version_number),
            ).fetchone()
        return self._version_row(row)

    def get_contract_versions(self, contract_id: str) -> list[dict[str, Any]]:
        if self.get_contract(contract_id) is None:
            raise LookupError(f"Contract {contract_id} was not found")
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                """
                SELECT * FROM contract_versions
                WHERE contract_id = ?
                ORDER BY version_number DESC
                """,
                (contract_id,),
            ).fetchall()
        return [self._version_row(row) for row in rows]

    def create_notification(
        self,
        *,
        contract_id: str | None,
        notification_data: dict[str, Any],
    ) -> dict[str, Any]:
        if contract_id is not None and self.get_contract(contract_id) is None:
            raise LookupError(f"Contract {contract_id} was not found")

        duplicate_key = notification_data.get("duplicate_key")
        now = self._utc_now()
        with open_connection(self.database_path) as connection:
            if duplicate_key:
                existing = connection.execute(
                    """
                    SELECT * FROM notifications
                    WHERE json_extract(notification_data, '$.duplicate_key') = ?
                      AND status = 'pending'
                    """,
                    (str(duplicate_key),),
                ).fetchone()
                if existing:
                    return self._notification_row(existing)

            notification_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO notifications (
                    notification_id, contract_id, notification_data,
                    status, sent_at, created_at
                ) VALUES (?, ?, ?, 'pending', NULL, ?)
                """,
                (
                    notification_id,
                    contract_id,
                    json.dumps(notification_data, ensure_ascii=False),
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM notifications WHERE notification_id = ?",
                (notification_id,),
            ).fetchone()
        return self._notification_row(row)

    def get_pending_notifications(
        self,
        *,
        contract_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        conditions = ["status = 'pending'"]
        parameters: list[Any] = []
        if contract_id is not None:
            conditions.append("contract_id = ?")
            parameters.append(contract_id)
        parameters.append(limit)
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                "SELECT * FROM notifications WHERE "
                + " AND ".join(conditions)
                + " ORDER BY created_at DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [self._notification_row(row) for row in rows]

    def mark_reminder_sent(
        self,
        notification_id: str,
        *,
        sent_at: str | None = None,
        delivery_channel: str | None = None,
    ) -> dict[str, Any] | None:
        timestamp = sent_at or self._utc_now()
        with open_connection(self.database_path) as connection:
            if delivery_channel:
                cursor = connection.execute(
                    """
                    UPDATE notifications
                    SET status = 'sent', sent_at = ?,
                        notification_data = json_set(
                            notification_data, '$.delivery_channel', ?
                        )
                    WHERE notification_id = ? AND status = 'pending'
                    """,
                    (timestamp, delivery_channel, notification_id),
                )
            else:
                cursor = connection.execute(
                    """
                    UPDATE notifications
                    SET status = 'sent', sent_at = ?
                    WHERE notification_id = ? AND status = 'pending'
                    """,
                    (timestamp, notification_id),
                )
            if cursor.rowcount == 0:
                row = connection.execute(
                    "SELECT * FROM notifications WHERE notification_id = ?",
                    (notification_id,),
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT * FROM notifications WHERE notification_id = ?",
                    (notification_id,),
                ).fetchone()
        return self._notification_row(row) if row else None

    def get_notification_history(
        self,
        *,
        contract_id: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        parameters: list[Any] = []
        if status is None:
            conditions.append("status != 'deleted'")
        if contract_id is not None:
            conditions.append("contract_id = ?")
            parameters.append(contract_id)
        if status is not None:
            conditions.append("status = ?")
            parameters.append(status)
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        parameters.append(limit)
        with open_connection(self.database_path) as connection:
            rows: Iterable[sqlite3.Row] = connection.execute(
                "SELECT * FROM notifications"
                + where
                + " ORDER BY created_at DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [self._notification_row(row) for row in rows]

    def delete_notification(
        self,
        notification_id: str,
    ) -> dict[str, Any] | None:
        with open_connection(self.database_path) as connection:
            connection.execute(
                """
                UPDATE notifications
                SET status = 'deleted'
                WHERE notification_id = ? AND status != 'deleted'
                """,
                (notification_id,),
            )
            row = connection.execute(
                "SELECT * FROM notifications WHERE notification_id = ?",
                (notification_id,),
            ).fetchone()
        return self._notification_row(row) if row else None

    def _sync_extracted_obligations(
        self,
        connection: sqlite3.Connection,
        contract_id: str,
        extracted_data: dict[str, Any],
        now: str,
    ) -> None:
        obligations = extracted_data.get("obligations")
        if not isinstance(obligations, list):
            return
        for index, item in enumerate(obligations, start=1):
            if not isinstance(item, dict):
                continue
            description = str(item.get("description") or item.get("obligation") or "")
            if not description:
                continue
            obligation_id = str(
                item.get("obligation_id") or f"{contract_id}-obligation-{index}"
            )
            due_date = self._date_value(item, "due_date")
            assigned = item.get("assigned_employee_id")
            status = item.get("status", "pending")
            if status not in {"pending", "in_progress", "completed", "overdue"}:
                status = "pending"
            connection.execute(
                """
                INSERT INTO obligations (
                    obligation_id, contract_id, obligation_data, due_date,
                    assigned_employee_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(obligation_id) DO UPDATE SET
                    obligation_data = excluded.obligation_data,
                    due_date = excluded.due_date,
                    assigned_employee_id = excluded.assigned_employee_id,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    obligation_id,
                    contract_id,
                    json.dumps(item, ensure_ascii=False),
                    due_date,
                    str(assigned) if assigned else None,
                    status,
                    now,
                    now,
                ),
            )

    @staticmethod
    def _date_value(data: dict[str, Any], field_name: str) -> str | None:
        value = data.get(field_name)
        if not isinstance(value, str):
            return None
        try:
            parsed = date.fromisoformat(value.strip())
        except ValueError:
            return None
        return parsed.isoformat()

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _contract_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["extracted_data"] = json.loads(result["extracted_data"])
        return result

    @staticmethod
    def _obligation_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["obligation_data"] = json.loads(result["obligation_data"])
        return result

    @staticmethod
    def _version_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["extracted_data"] = json.loads(result["extracted_data"])
        return result

    @staticmethod
    def _notification_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["notification_data"] = json.loads(result["notification_data"])
        return result

    @staticmethod
    def _calendar_event_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["event_data"] = json.loads(result["event_data"])
        return result
