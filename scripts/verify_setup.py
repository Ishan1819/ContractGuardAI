from pathlib import Path
import importlib.util
import sqlite3
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import get_settings
from app.database.repository import ContractRepository


REQUIRED_PACKAGES = (
    "fastapi",
    "langchain",
    "langgraph",
    "mcp",
    "googleapiclient",
    "google_auth_oauthlib",
    "email_validator",
    "pymupdf",
    "pydantic",
    "pytest",
)


def main() -> int:
    missing = [
        package
        for package in REQUIRED_PACKAGES
        if importlib.util.find_spec(package) is None
    ]
    if missing:
        print("SETUP=FAIL")
        print("MISSING_PACKAGES=" + ",".join(missing))
        return 1

    try:
        settings = get_settings()
    except Exception as exc:
        print("SETUP=FAIL")
        print(f"CONFIG_ERROR={type(exc).__name__}")
        return 1

    project_root = Path(__file__).resolve().parents[1]
    database_path = Path(settings.database_path)
    if not database_path.is_absolute():
        database_path = project_root / database_path
    repository = ContractRepository(database_path)

    with sqlite3.connect(repository.database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    required_tables = {
        "contracts",
        "obligations",
        "contract_versions",
        "notifications",
        "employees",
    }
    if not required_tables.issubset(tables):
        print("SETUP=FAIL")
        print("DATABASE_TABLES_INCOMPLETE")
        return 1

    print("SETUP=PASS")
    print("NVIDIA_CONFIG=CONFIGURED")
    print("DATABASE_TABLES=PASS")
    print("PACKAGE_IMPORTS=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
