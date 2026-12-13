import sqlite3


def initialize_database(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS contracts (
            contract_id TEXT PRIMARY KEY,
            contract_name TEXT NOT NULL,
            client_or_vendor TEXT,
            document_path TEXT,
            extracted_data TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'active',
            start_date TEXT,
            end_date TEXT,
            renewal_date TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS obligations (
            obligation_id TEXT PRIMARY KEY,
            contract_id TEXT NOT NULL,
            obligation_data TEXT NOT NULL DEFAULT '{}',
            due_date TEXT,
            assigned_employee_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
                ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS contract_versions (
            version_id TEXT PRIMARY KEY,
            contract_id TEXT NOT NULL,
            version_number INTEGER NOT NULL,
            document_path TEXT,
            extracted_data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
                ON DELETE CASCADE,
            UNIQUE(contract_id, version_number)
        );

        CREATE TABLE IF NOT EXISTS notifications (
            notification_id TEXT PRIMARY KEY,
            contract_id TEXT,
            notification_data TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            sent_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
                ON DELETE SET NULL
        );

        CREATE TABLE IF NOT EXISTS employees (
            employee_id TEXT PRIMARY KEY,
            employee_data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS calendar_events (
            record_id TEXT PRIMARY KEY,
            calendar_id TEXT NOT NULL,
            event_id TEXT NOT NULL,
            contract_id TEXT,
            event_type TEXT NOT NULL,
            duplicate_key TEXT NOT NULL,
            event_data TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
                ON DELETE SET NULL
        );

        CREATE INDEX IF NOT EXISTS idx_contracts_status ON contracts(status);
        CREATE INDEX IF NOT EXISTS idx_contracts_end_date ON contracts(end_date);
        CREATE INDEX IF NOT EXISTS idx_contracts_renewal_date ON contracts(renewal_date);
        CREATE INDEX IF NOT EXISTS idx_obligations_contract ON obligations(contract_id);
        CREATE INDEX IF NOT EXISTS idx_obligations_status ON obligations(status);
        CREATE INDEX IF NOT EXISTS idx_obligations_due_date ON obligations(due_date);
        CREATE INDEX IF NOT EXISTS idx_notifications_status ON notifications(status);
        CREATE INDEX IF NOT EXISTS idx_notifications_contract ON notifications(contract_id);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_calendar_events_external
            ON calendar_events(calendar_id, event_id);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_calendar_events_duplicate
            ON calendar_events(calendar_id, duplicate_key)
            WHERE status IN ('pending', 'active');
        CREATE INDEX IF NOT EXISTS idx_calendar_events_contract
            ON calendar_events(contract_id, status);
        """
    )
