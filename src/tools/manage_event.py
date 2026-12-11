from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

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


def _field_value(field: dict) -> str:
    """'dateTime' or 'date' value of a Calendar API start/end object."""
    return field.get("dateTime") or field.get("date")


def _find_conflicts(start: str, end: str, exclude_id: Optional[str] = None) -> list[dict]:
    """Busy events overlapping [start, end), optionally ignoring the event being moved."""
    events = list_events(to_rfc3339(start), to_rfc3339(end))
    return [
        simplify_event(e)
        for e in events
        if e.get("status") != "cancelled"
        and e.get("transparency") != "transparent"  # marked as "free"
        and not (exclude_id and exclude_id in (e.get("id"), e.get("recurringEventId")))
    ]


def _check_range(start: str, end: str) -> Optional[str]:
    """Error message if the slot is in the past or the end is not after the start, else None."""
    now = datetime.now(ZoneInfo(get_calendar_timezone()))
    start_dt = datetime.fromisoformat(to_rfc3339(start))
    is_past = start_dt.date() < now.date() if len(start.strip()) == 10 else start_dt < now
    if is_past:
        return (
            f"The start ({start}) is in the past (now: {now.strftime('%A %Y-%m-%d %H:%M')}). Nothing was changed. "
            "If the user named a weekday, they most likely mean its next occurrence (e.g. next week); "
            "ask them which date they mean."
        )
    if datetime.fromisoformat(to_rfc3339(end)) <= start_dt:
        return f"The end ({end}) must be after the start ({start})."
    return None


_CONFLICT_OPTIONS = (
    "The new time overlaps the events in 'conflicts'. Name them to the user and ask them to choose: "
    "1) keep both (move it; the meetings overlap), 2) cancel the existing meeting(s) and move it, "
    "or 3) pick another free time. Their choice of 1 or 2 is the confirmation: "
    "1 -> update_event(confirmed=true, allow_conflicts=true); "
    "2 -> update_event(confirmed=true, allow_conflicts=true), then delete_event(confirmed=true) for each conflict."
)

_NOT_CONFIRMED = (
    "NOTHING WAS CHANGED YET. Show this preview to the user (including any conflicts) and ask for an "
    "explicit yes. Only after they confirm, call this tool again with the same arguments and confirmed=true."
)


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
        end = end_time if len(end_time.strip()) > 10 else to_rfc3339(end_time, end_of_day=True)
        busy = _find_conflicts(start_time, end)
        return {"success": True, "available": not busy, "time_zone": get_calendar_timezone(), "conflicts": busy}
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
    confirmed: bool = False,
) -> dict:
    """
    Create a new calendar event. Invitations are emailed to attendees.
    Two-step: call with confirmed=false to get a preview (and conflicts), ask the user,
    then call again with confirmed=true only after the user explicitly agrees.

    Args:
        summary (str): Event title.
        start_time (str): Start, ISO 8601 (e.g. "2026-12-09T14:00:00"), or "YYYY-MM-DD" for an all-day event.
        end_time (str): End, ISO 8601, or "YYYY-MM-DD" for an all-day event (exclusive: the day after the last day).
        description (str, optional): Event notes/agenda.
        location (str, optional): Physical location or meeting link.
        attendee_emails (list[str], optional): Email addresses of the participants.
        confirmed (bool): Set to true ONLY after the user explicitly confirmed this exact event.

    Returns:
        dict: A preview awaiting confirmation, or the created event details.
    """
    try:
        if error := _check_range(start_time, end_time):
            return {"success": False, "error": error}
        body = {"summary": summary, "start": _time_field(start_time), "end": _time_field(end_time)}
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if attendee_emails:
            body["attendees"] = _attendees(attendee_emails)

        if not confirmed:
            return {
                "success": False,
                "needs_confirmation": True,
                "message": _NOT_CONFIRMED,
                "action": "create",
                "preview": simplify_event(body),
                "conflicts": _find_conflicts(start_time, end_time),
            }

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
    confirmed: bool = False,
    allow_conflicts: bool = False,
) -> dict:
    """
    Update an existing calendar event (rename, reschedule, change location/attendees...).
    Only the fields you pass are changed.
    Two-step: call with confirmed=false to get a before/after preview and, when the time changes,
    the conflicting events. Ask the user, then call again with confirmed=true only after they explicitly agree.
    If the new time overlaps other events, ask the user to choose: keep both, cancel the existing meeting(s)
    (then delete them with delete_event), or pick another time. A reschedule onto a busy slot is refused
    unless allow_conflicts=true.

    Args:
        event_id (str): The ID of the event to update (from check_availability or search_events).
        summary (str, optional): New title.
        start_time (str, optional): New start, ISO 8601 or "YYYY-MM-DD".
            If only start_time is given, the event keeps its current duration.
        end_time (str, optional): New end, ISO 8601 or "YYYY-MM-DD".
        description (str, optional): New description.
        location (str, optional): New location.
        attendee_emails (list[str], optional): Full new list of attendee emails (replaces the existing list).
        confirmed (bool): Set to true ONLY after the user explicitly confirmed these exact changes.
        allow_conflicts (bool): Set to true ONLY if the user chose to keep both meetings or to cancel the existing one.

    Returns:
        dict: A preview awaiting confirmation, a conflict refusal, or the updated event details.
    """
    try:
        current = get_service().events().get(calendarId=CALENDAR_ID, eventId=event_id).execute()

        patch: dict = {}
        if summary is not None:
            patch["summary"] = summary
        if start_time:
            patch["start"] = _time_field(start_time)
        if end_time:
            patch["end"] = _time_field(end_time)
        elif start_time and "dateTime" in patch["start"]:
            # Moving a timed event: keep its duration so the end isn't before the new start.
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

        # Rescheduling: validate the new range and look for overlapping events.
        conflicts: list[dict] = []
        if "start" in patch or "end" in patch:
            new_start = _field_value(patch.get("start", current["start"]))
            new_end = _field_value(patch.get("end", current["end"]))
            if error := _check_range(new_start, new_end):
                return {"success": False, "error": error}
            conflicts = _find_conflicts(new_start, new_end, exclude_id=event_id)

        if not confirmed:
            return {
                "success": False,
                "needs_confirmation": True,
                "message": _CONFLICT_OPTIONS if conflicts else _NOT_CONFIRMED,
                "action": "update",
                "before": simplify_event(current),
                "after": simplify_event({**current, **patch}),
                "conflicts": conflicts,
            }

        if conflicts and not allow_conflicts:
            return {
                "success": False,
                "error": "Nothing was changed. " + _CONFLICT_OPTIONS,
                "conflicts": conflicts,
            }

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
def delete_event(event_id: str, confirmed: bool = False) -> dict:
    """
    Delete (cancel) a calendar event. Attendees are notified.
    Two-step: call with confirmed=false to get the event to show the user, ask them,
    then call again with confirmed=true only after they explicitly agree.

    Args:
        event_id (str): The ID of the event to delete (from check_availability or search_events).
        confirmed (bool): Set to true ONLY after the user explicitly confirmed deleting this exact event.

    Returns:
        dict: A preview awaiting confirmation, or the result of the deletion.
    """
    try:
        if not confirmed:
            event = get_service().events().get(calendarId=CALENDAR_ID, eventId=event_id).execute()
            return {
                "success": False,
                "needs_confirmation": True,
                "message": _NOT_CONFIRMED,
                "action": "delete",
                "event": simplify_event(event),
            }
        get_service().events().delete(calendarId=CALENDAR_ID, eventId=event_id, sendUpdates="all").execute()
        return {"success": True, "deleted_event_id": event_id}
    except Exception as exc:
        return _error(exc)
