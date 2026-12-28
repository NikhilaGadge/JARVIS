"""Read-only access to today's Apple Calendar events, over iCloud CalDAV."""

import os
from datetime import datetime, time, timedelta

from assistant import demo
from assistant.errors import ToolError

ICLOUD_URL = "https://caldav.icloud.com"
TIMEOUT = 15  # seconds per request


def local_midnight(day):
    return datetime.combine(day, time.min).astimezone()


def as_local(value):
    """Turn a calendar date or time into a local, timezone-aware datetime."""
    if isinstance(value, datetime):
        return value.astimezone()  # times without a zone are already local
    return local_midnight(value)


def describe_event(component, day):
    """Return an event's details, or None if it isn't happening on that day."""
    if str(component.get("STATUS", "")).upper() == "CANCELLED":
        return None
    raw_start = component["DTSTART"].dt
    all_day = not isinstance(raw_start, datetime)
    if "DTEND" in component:
        raw_end = component["DTEND"].dt
    elif "DURATION" in component:
        raw_end = raw_start + component["DURATION"].dt
    else:
        raw_end = raw_start + timedelta(days=1 if all_day else 0)

    start, end = as_local(raw_start), as_local(raw_end)
    day_start, day_end = local_midnight(day), local_midnight(day + timedelta(days=1))
    # The second test keeps events of no length that fall at midnight.
    if start >= day_end or (end <= day_start and start < day_start):
        return None

    event = {"title": " ".join(str(component.get("SUMMARY", "")).split()) or "Untitled"}
    if all_day or (start <= day_start and end >= day_end):
        event["all_day"] = True
        return event
    # Events running past midnight only show the end that falls on this day.
    if start >= day_start:
        event["start"] = f"{start:%H:%M}"
    if start < end < day_end:
        event["end"] = f"{end:%H:%M}"
    return event


def fetch_components(username, password, day):
    """Return the day's raw events, and how many calendars couldn't be read."""
    demo.forbid_real_data()
    import caldav  # slow to import, so only loaded when needed

    components, failures = [], 0
    with caldav.DAVClient(
        url=ICLOUD_URL,
        username=username,
        password=password,
        timeout=TIMEOUT,
        enable_rfc6764=False,
    ) as client:
        for calendar in client.principal().calendars():
            try:
                if "VEVENT" not in calendar.get_supported_components():
                    continue  # a reminders list
                found = calendar.search(
                    event=True,
                    start=local_midnight(day),
                    end=local_midnight(day + timedelta(days=1)),
                    expand=True,
                )
                components.extend(event.component for event in found)
            except caldav.error.AuthorizationError:
                raise
            except Exception:  # one bad calendar shouldn't hide the others
                failures += 1
    return components, failures


def get_todays_events():
    """Return today's events from every calendar, all-day ones first."""
    if demo.ACTIVE:
        return demo.get_todays_events()
    username = os.getenv("ICLOUD_USERNAME", "").strip()
    password = os.getenv("ICLOUD_APP_PASSWORD", "").strip()
    if not (username and password):
        raise ToolError(
            "The calendar needs ICLOUD_USERNAME and ICLOUD_APP_PASSWORD in the "
            ".env file."
        )
    today = datetime.now().date()
    # The original errors can contain account details, so they aren't passed on.
    try:
        components, failures = fetch_components(username, password, today)
    except Exception as e:
        if type(e).__name__ == "AuthorizationError":
            raise ToolError("iCloud rejected the calendar login.") from None
        raise ToolError("iCloud Calendar could not be reached.") from None

    events = []
    for component in components:
        try:
            event = describe_event(component, today)
        except (KeyError, TypeError, ValueError, AttributeError):
            failures += 1
            continue
        if event:
            events.append(event)
    events.sort(key=lambda e: ("all_day" not in e, e.get("start", ""), e["title"]))
    result = {"date": today.isoformat(), "events": events}
    if failures:
        result["warning"] = "Some calendar entries could not be read."
    return result
