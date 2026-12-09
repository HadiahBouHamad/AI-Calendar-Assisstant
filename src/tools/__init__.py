from src.tools.manage_event import (
    check_availability,
    create_event,
    delete_event,
    get_event,
    search_events,
    update_event,
)
from src.tools.generate_report import generate_report

ALL_TOOLS = [check_availability, search_events, get_event, create_event, update_event, delete_event, generate_report]
