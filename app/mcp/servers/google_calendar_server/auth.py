import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
from collections.abc import Sequence

from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .config import CalendarConfig


CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def _save_credentials(credentials: Credentials, token_path: Path) -> None:
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    if os.name != "nt":
        token_path.chmod(0o600)


def load_user_credentials(
    client_secrets_path: Path,
    token_path: Path,
    scopes: Sequence[str],
) -> Credentials:
    credentials: Credentials
    if token_path.exists():
        try:
            credentials = Credentials.from_authorized_user_file(
                str(token_path), list(scopes)
            )
        except (OSError, ValueError, GoogleAuthError):
            raise RuntimeError(
                "The saved Google Calendar token is unreadable. "
                "Reauthorize using the configured OAuth client."
            ) from None
    else:
        token_json = os.getenv("GOOGLE_CALENDAR_TOKEN_JSON", "").strip()
        if token_json:
            try:
                token_info = json.loads(token_json)
                if not isinstance(token_info, dict):
                    raise ValueError("OAuth token must be a JSON object")
                credentials = Credentials.from_authorized_user_info(
                    token_info,
                    list(scopes),
                )
            except (GoogleAuthError, TypeError, ValueError):
                raise RuntimeError(
                    "GOOGLE_CALENDAR_TOKEN_JSON is invalid. Provide the "
                    "authorized-user token JSON for the configured Google account."
                ) from None
        else:
            if not client_secrets_path.is_file():
                raise FileNotFoundError(
                    "Google Calendar OAuth client JSON is unavailable. Configure "
                    "GOOGLE_CALENDAR_CLIENT_SECRETS with the existing Desktop app "
                    "OAuth client file, or provide GOOGLE_CALENDAR_TOKEN_JSON."
                )

            try:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(client_secrets_path),
                    list(scopes),
                )
                with redirect_stdout(sys.stderr):
                    credentials = flow.run_local_server(port=0, open_browser=True)
            except (GoogleAuthError, OSError, ValueError):
                raise RuntimeError(
                    "Google Calendar authorization did not complete. "
                    "Finish the browser consent flow and retry."
                ) from None
            _save_credentials(credentials, token_path)
            return credentials

    if credentials.valid:
        return credentials
    if credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except (RefreshError, GoogleAuthError, OSError):
            raise RuntimeError(
                "Google Calendar authorization could not be refreshed. "
                "Reauthorize the existing Google account."
            ) from None
        _save_credentials(credentials, token_path)
        return credentials
    raise RuntimeError(
        "The saved Google Calendar token is invalid or cannot be refreshed. "
        "Reauthorize the existing Google account."
    )


def load_calendar_credentials(config: CalendarConfig) -> Credentials:
    return load_user_credentials(
        config.client_secrets_path,
        config.token_path,
        CALENDAR_SCOPES,
    )
