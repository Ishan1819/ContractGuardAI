import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[4]
TEMPLATE_ROOT = PROJECT_ROOT.parents[1] / "employee-productivity-mcp"
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class CalendarConfig:
    client_secrets_path: Path
    token_path: Path
    calendar_id: str
    time_zone: str


def _configured_path(
    name: str,
    default: str,
    template_values: dict[str, str | None],
) -> Path:
    environment_value = os.getenv(name, "").strip()
    if environment_value:
        path = Path(environment_value)
        return path if path.is_absolute() else PROJECT_ROOT / path

    template_value = (template_values.get(name) or "").strip()
    if template_value:
        path = Path(template_value)
        return path if path.is_absolute() else TEMPLATE_ROOT / path

    return Path(default)


def load_calendar_config() -> CalendarConfig:
    template_values = (
        dotenv_values(TEMPLATE_ROOT / ".env")
        if (TEMPLATE_ROOT / ".env").is_file()
        else {}
    )
    client_secrets = _configured_path(
        "GOOGLE_CALENDAR_CLIENT_SECRETS",
        str(TEMPLATE_ROOT / "credentials" / "google-oauth-client.json"),
        template_values,
    )

    environment_token = os.getenv("GOOGLE_CALENDAR_TOKEN_PATH", "").strip()
    template_token = (template_values.get("GOOGLE_CALENDAR_TOKEN_PATH") or "").strip()
    if environment_token:
        token_path = Path(environment_token)
        if not token_path.is_absolute():
            token_path = PROJECT_ROOT / token_path
    elif template_token:
        token_path = Path(template_token)
        if not token_path.is_absolute():
            token_path = TEMPLATE_ROOT / token_path
    else:
        local_app_data = os.getenv("LOCALAPPDATA")
        token_root = (
            Path(local_app_data)
            if local_app_data
            else Path.home() / ".local" / "share"
        )
        token_path = token_root / "employee-productivity-mcp" / "calendar-token.json"

    calendar_id = (
        os.getenv("GOOGLE_CALENDAR_ID", "").strip()
        or (template_values.get("GOOGLE_CALENDAR_ID") or "").strip()
        or "primary"
    )
    time_zone = (
        os.getenv("GOOGLE_CALENDAR_TIME_ZONE", "").strip()
        or (template_values.get("GOOGLE_CALENDAR_TIME_ZONE") or "").strip()
        or "Asia/Kolkata"
    )
    return CalendarConfig(
        client_secrets_path=client_secrets,
        token_path=token_path,
        calendar_id=calendar_id,
        time_zone=time_zone,
    )
