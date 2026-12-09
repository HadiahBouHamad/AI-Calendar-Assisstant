from datetime import date, datetime, timedelta
from typing import Optional

from googleapiclient.errors import HttpError
from langchain_core.tools import tool

from src.services.google_calendar import (
    CALENDAR_ID,
    get_calendar_timezone,
    get_service,
    list_events,
    simplify_event,
    to_rfc3339,
)


def _error(exc: Exception) -> dict:
    if isinstance(exc, HttpError):
        return {"success": False, "error": f"Google Calendar API error {exc.status_code}: {exc.reason}"}
    return {"success": False, "error": str(exc)}


def _time_field(value: str) -> dict:
    """Build a Calendar API start/end object from 'YYYY-MM-DD' or an ISO datetime."""
    value = value.strip()
    if len(value) == 10:
        return {"date": value}
    return {"dateTime": to_rfc3339(value), "timeZone": get_calendar_timezone()}


def _attendees(emails: Optional[list[str]]) -> list[dict]:
    return [{"email": e.strip()} for e in emails or [] if e and e.strip()]


@tool
def check_availability(start_time: str, end_time: str) -> dict:
    """
    Check whether a time slot is free, and list the events that occupy it.
    Also use this to list the events within a time range (e.g. "what do I have today 9-11 AM").

    Args:
        start_time (str): Start of the slot, ISO 8601 (e.g. "2026-12-08T09:00:00") or a date "YYYY-MM-DD".
        end_time (str): End of the slot, ISO 8601 or a date "YYYY-MM-DD" (a date means end of that day).

    Returns:
        dict: {"available": bool, "conflicts": [events overlapping the slot, with their ids]}.
    """
    try:
        events = list_events(to_rfc3339(start_time), to_rfc3339(end_time, end_of_day=True))
        # Ignore cancelled events and those the user marked as "free" (transparent).
        busy = [e for e in events if e.get("status") != "cancelled" and e.get("transparency") != "transparent"]
        return {
            "success": True,
            "available": not busy,
            "time_zone": get_calendar_timezone(),
            "conflicts": [simplify_event(e) for e in busy],
        }
    except Exception as exc:
        return _error(exc)


@tool
def search_events(query: str, start_date: Optional[str] = None, end_date: Optional[str] = None) -> dict:
    """
    Search calendar events by free text (title, description, location, attendee name or email).
    Use this to find an event's id before calling get_event, update_event or delete_event.

    Args:
        query (str): Text to search for, e.g. "Bob Johnson" or "dentist".
        start_date (str, optional): Start of the search window ("YYYY-MM-DD" or ISO 8601). Defaults to 30 days ago.
        end_date (str, optional): End of the search window ("YYYY-MM-DD" or ISO 8601). Defaults to 90 days from now.

    Returns:
        dict: {"events": [matching events with their ids]}.
    """
    try:
        start = start_date or (date.today() - timedelta(days=30)).isoformat()
        end = end_date or (date.today() + timedelta(days=90)).isoformat()
        events = list_events(to_rfc3339(start), to_rfc3339(end, end_of_day=True), query=query, max_results=50)
        return {"success": True, "count": len(events), "events": [simplify_event(e) for e in events]}
    except Exception as exc:
        return _error(exc)


@tool
def get_event(event_id: str) -> dict:
    """
    Retrieve details of a specific calendar event.

    Args:
        event_id (str): The ID of the event to retrieve (from check_availability or search_events).

    Returns:
        dict: A dictionary containing the event details.
    """
    try:
        event = get_service().events().get(calendarId=CALENDAR_ID, eventId=event_id).execute()
        return {"success": True, "event": simplify_event(event)}
    except Exception as exc:
        return _error(exc)


@tool
def create_event(
    summary: str,
    start_time: str,
    end_time: str,
    description: Optional[str] = None,
    location: Optional[str] = None,
    attendee_emails: Optional[list[str]] = None,
) -> dict:
    """
    Create a new calendar event. Invitations are emailed to attendees.

    Args:
        summary (str): Event title.
        start_time (str): Start, ISO 8601 (e.g. "2026-12-09T14:00:00"), or "YYYY-MM-DD" for an all-day event.
        end_time (str): End, ISO 8601, or "YYYY-MM-DD" for an all-day event (exclusive: the day after the last day).
        description (str, optional): Event notes/agenda.
        location (str, optional): Physical location or meeting link.
        attendee_emails (list[str], optional): Email addresses of the participants.

    Returns:
        dict: A dictionary containing the created event details.
    """
    try:
        body = {"summary": summary, "start": _time_field(start_time), "end": _time_field(end_time)}
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if attendee_emails:
            body["attendees"] = _attendees(attendee_emails)

        event = (
            get_service()
            .events()
            .insert(calendarId=CALENDAR_ID, body=body, sendUpdates="all" if attendee_emails else "none")
            .execute()
        )
        return {"success": True, "event": simplify_event(event)}
    except Exception as exc:
        return _error(exc)


@tool
def update_event(
    event_id: str,
    summary: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    description: Optional[str] = None,
    location: Optional[str] = None,
    attendee_emails: Optional[list[str]] = None,
) -> dict:
    """
    Update an existing calendar event. Only the fields you pass are changed.

    Args:
        event_id (str): The ID of the event to update (from check_availability or search_events).
        summary (str, optional): New title.
        start_time (str, optional): New start, ISO 8601 or "YYYY-MM-DD".
            If only start_time is given, the event keeps its current duration.
        end_time (str, optional): New end, ISO 8601 or "YYYY-MM-DD".
        description (str, optional): New description.
        location (str, optional): New location.
        attendee_emails (list[str], optional): Full new list of attendee emails (replaces the existing list).

    Returns:
        dict: A dictionary containing the updated event details.
    """
    try:
        patch: dict = {}
        if summary is not None:
            patch["summary"] = summary
        if start_time:
            patch["start"] = _time_field(start_time)
        if end_time:
            patch["end"] = _time_field(end_time)
        elif start_time and "dateTime" in patch["start"]:
            # Moving a timed event: keep its duration so the end isn't before the new start.
            current = get_service().events().get(calendarId=CALENDAR_ID, eventId=event_id).execute()
            old_start, old_end = current["start"].get("dateTime"), current["end"].get("dateTime")
            if old_start and old_end:
                duration = datetime.fromisoformat(old_end) - datetime.fromisoformat(old_start)
                new_end = datetime.fromisoformat(patch["start"]["dateTime"]) + duration
                patch["end"] = {"dateTime": new_end.isoformat(), "timeZone": patch["start"]["timeZone"]}
        if description is not None:
            patch["description"] = description
        if location is not None:
            patch["location"] = location
        if attendee_emails is not None:
            patch["attendees"] = _attendees(attendee_emails)
        if not patch:
            return {"success": False, "error": "No fields to update were provided."}

        event = (
            get_service()
            .events()
            .patch(calendarId=CALENDAR_ID, eventId=event_id, body=patch, sendUpdates="all")
            .execute()
        )
        return {"success": True, "event": simplify_event(event)}
    except Exception as exc:
        return _error(exc)


@tool
def delete_event(event_id: str) -> dict:
    """
    Delete (cancel) a calendar event. Attendees are notified.

    Args:
        event_id (str): The ID of the event to delete (from check_availability or search_events).

    Returns:
        dict: A dictionary indicating the success or failure of the deletion.
    """
    try:
        get_service().events().delete(calendarId=CALENDAR_ID, eventId=event_id, sendUpdates="all").execute()
        return {"success": True, "deleted_event_id": event_id}
    except Exception as exc:
        return _error(exc)
