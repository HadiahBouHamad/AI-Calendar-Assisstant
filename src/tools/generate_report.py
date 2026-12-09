from collections import defaultdict
from datetime import date, datetime, timedelta

from langchain_core.tools import tool

from src.calendar_assisstant_agent.config import REPORTS_DIR
from src.services.google_calendar import get_calendar_timezone, list_events, simplify_event, to_rfc3339


def _minutes(event: dict) -> int:
    if event["all_day"]:
        return 0
    start = datetime.fromisoformat(event["start"])
    end = datetime.fromisoformat(event["end"])
    return int((end - start).total_seconds() // 60)


def _fmt_duration(minutes: int) -> str:
    """45 -> '45 min', 60 -> '1 h', 135 -> '2 h 15 min'."""
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _fmt_time(value: str) -> str:
    return datetime.fromisoformat(value).strftime("%H:%M")


@tool
def generate_report(start_date: str, end_date: str) -> dict:
    """
    Generate a day-by-day report of the user's events and save it as a Markdown file.

    Args:
        start_date (str): The first day of the report, "YYYY-MM-DD".
        end_date (str): The last day of the report (inclusive), "YYYY-MM-DD".

    Returns:
        dict: Per-day summary (event count, busy minutes, events) and the path of the saved report.
    """
    try:
        events = [
            simplify_event(e)
            for e in list_events(to_rfc3339(start_date), to_rfc3339(end_date, end_of_day=True))
            if e.get("status") != "cancelled"
        ]

        by_day: dict[str, list[dict]] = defaultdict(list)
        for ev in events:
            by_day[ev["start"][:10]].append(ev)

        days = []
        first, last = date.fromisoformat(start_date[:10]), date.fromisoformat(end_date[:10])
        if last < first:
            return {"success": False, "error": "end_date must be on or after start_date."}
        lines = [f"# Calendar report: {first} to {last}", "", f"Time zone: {get_calendar_timezone()}", ""]
        for offset in range((last - first).days + 1):
            day = (first + timedelta(days=offset)).isoformat()
            day_events = by_day.get(day, [])
            busy_min = sum(_minutes(e) for e in day_events)
            days.append(
                {
                    "date": day,
                    "event_count": len(day_events),
                    "busy_minutes": busy_min,
                    "events": [
                        {k: e[k] for k in ("id", "summary", "start", "end", "all_day", "location")}
                        | {"duration_minutes": _minutes(e)}
                        for e in day_events
                    ],
                }
            )
            if not day_events:
                lines += [f"## {day}", "- No events", ""]
                continue
            lines.append(f"## {day} ({_plural(len(day_events), 'event')}, {_fmt_duration(busy_min)} busy)")
            for e in day_events:
                if e["all_day"]:
                    when = "All day"
                else:
                    when = f"{_fmt_time(e['start'])}-{_fmt_time(e['end'])} ({_fmt_duration(_minutes(e))})"
                where = f" @ {e['location']}" if e.get("location") else ""
                who = ", ".join(a["name"] or a["email"] for a in e["attendees"])
                lines.append(f"- **{when}** {e['summary']}{where}" + (f" (with {who})" if who else ""))
            lines.append("")

        # Totals come from the listed days, so they always match the report body.
        total_events = sum(d["event_count"] for d in days)
        total_min = sum(d["busy_minutes"] for d in days)
        lines += ["## Totals", f"- Events: {total_events}", f"- Busy time: {_fmt_duration(total_min)}"]

        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORTS_DIR / f"report_{first.isoformat()}_to_{last.isoformat()}.md"
        path.write_text("\n".join(lines), encoding="utf-8")

        return {
            "success": True,
            "total_events": total_events,
            "total_busy_minutes": total_min,
            "days": days,
            "report_file": str(path),
        }
    except Exception as exc:
        return {"success": False, "error": str(exc)}
