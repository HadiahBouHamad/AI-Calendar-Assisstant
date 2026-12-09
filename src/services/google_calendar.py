"""Shared Google Calendar API client + small helpers used by the tools."""
from __future__ import annotations

from datetime import date, datetime, time
from functools import lru_cache
from zoneinfo import ZoneInfo

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from src.calendar_assisstant_agent.config import PROJECT_ROOT

# Full read/write access (needed for create/update/delete).
SCOPES = ["https://www.googleapis.com/auth/calendar"]
CALENDAR_ID = "primary"

CREDENTIALS_FILE = PROJECT_ROOT / "credentials.json"
TOKEN_FILE = PROJECT_ROOT / "token.json"


def _load_credentials() -> Credentials:
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE))
        # An old token with fewer scopes (e.g. calendar.readonly) must be re-issued.
        if not creds.has_scopes(SCOPES):
            creds = None

    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            # Refresh token expired or was revoked (in testing mode it lasts 7 days).
            creds = None

    if not creds or not creds.valid:
        if not CREDENTIALS_FILE.exists():
            raise FileNotFoundError(
                f"{CREDENTIALS_FILE.name} not found. Download your OAuth client from Google Cloud Console "
                "(see README, step 5)."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
        creds = flow.run_local_server(port=0)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


@lru_cache(maxsize=1)
def get_service():
    return build("calendar", "v3", credentials=_load_credentials(), cache_discovery=False)


@lru_cache(maxsize=1)
def get_calendar_timezone() -> str:
    return get_service().calendars().get(calendarId=CALENDAR_ID).execute().get("timeZone", "UTC")


def to_rfc3339(value: str, end_of_day: bool = False) -> str:
    """Normalize 'YYYY-MM-DD' or ISO datetimes (with or without offset) to RFC3339.

    Naive values are interpreted in the calendar's own time zone.
    """
    value = value.strip().replace("Z", "+00:00")
    if len(value) == 10:  # plain date
        d = date.fromisoformat(value)
        dt = datetime.combine(d, time.max if end_of_day else time.min)
    else:
        dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(get_calendar_timezone()))
    return dt.isoformat()


def simplify_event(event: dict) -> dict:
    """Keep only the fields the LLM needs."""
    start = event.get("start", {})
    end = event.get("end", {})
    return {
        "id": event.get("id"),
        "summary": event.get("summary", "(no title)"),
        "start": start.get("dateTime", start.get("date")),
        "end": end.get("dateTime", end.get("date")),
        "all_day": "date" in start,
        "location": event.get("location"),
        "description": event.get("description"),
        "attendees": [
            {
                "email": a.get("email"),
                "name": a.get("displayName"),
                "response": a.get("responseStatus"),
            }
            for a in event.get("attendees", [])
        ],
        "status": event.get("status"),
        "link": event.get("htmlLink"),
    }


def list_events(time_min: str, time_max: str, query: str | None = None, max_results: int = 250) -> list[dict]:
    """Return raw events between two RFC3339 timestamps (recurring events expanded)."""
    params = dict(
        calendarId=CALENDAR_ID,
        timeMin=time_min,
        timeMax=time_max,
        singleEvents=True,
        orderBy="startTime",
        maxResults=max_results,
    )
    if query:
        params["q"] = query
    return get_service().events().list(**params).execute().get("items", [])
