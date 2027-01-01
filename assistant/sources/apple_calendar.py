"""Read-only access to Apple Calendar events from today on, over iCloud CalDAV."""

import os
from datetime import date, datetime, time, timedelta

from assistant import demo
from assistant.errors import ToolError

ICLOUD_URL = "https://caldav.icloud.com"
TIMEOUT = 15  # seconds per request
MAX_DAYS = 31  # most days read at once
FURTHEST = 366  # days ahead that can be asked about

NEAR_DAYS = ("today", "tomorrow", "day_after_tomorrow")
WEEKDAYS = (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
)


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


def fetch_components(username, password, day, count=1):
    """Return the raw events of some days, and how many calendars couldn't be read."""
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
                    end=local_midnight(day + timedelta(days=count)),
                    expand=True,
                )
                components.extend(event.component for event in found)
            except caldav.error.AuthorizationError:
                raise
            except Exception:  # one bad calendar shouldn't hide the others
                failures += 1
    return components, failures


def read_days(first, count=1):
    """Return the events of each day by date, and how many couldn't be read."""
    days = [first + timedelta(days=i) for i in range(count)]
    if demo.ACTIVE:
        return {day: demo.events_on(day) for day in days}, 0
    username = os.getenv("ICLOUD_USERNAME", "").strip()
    password = os.getenv("ICLOUD_APP_PASSWORD", "").strip()
    if not (username and password):
        raise ToolError(
            "The calendar needs ICLOUD_USERNAME and ICLOUD_APP_PASSWORD in the "
            ".env file."
        )
    # The original errors can contain account details, so they aren't passed on.
    try:
        components, failures = fetch_components(username, password, first, count)
    except Exception as e:
        if type(e).__name__ == "AuthorizationError":
            raise ToolError("iCloud rejected the calendar login.") from None
        raise ToolError("iCloud Calendar could not be reached.") from None

    found = {day: [] for day in days}
    for component in components:
        try:
            for day in days:
                event = describe_event(component, day)
                if event:
                    found[day].append(event)
        except (KeyError, TypeError, ValueError, AttributeError):
            failures += 1
    for events in found.values():
        events.sort(key=lambda e: ("all_day" not in e, e.get("start", ""), e["title"]))
    return found, failures


def with_warning(result, failures):
    if failures:
        result["warning"] = "Some calendar entries could not be read."
    return result


def get_todays_events():
    """Return today's events from every calendar, all-day ones first."""
    today = datetime.now().date()
    found, failures = read_days(today)
    return with_warning({"date": today.isoformat(), "events": found[today]}, failures)


def find_day(text, today):
    """Turn 'tomorrow', 'friday' or '2030-05-15' into a date."""
    text = text.strip().casefold()
    if text in NEAR_DAYS:
        return today + timedelta(days=NEAR_DAYS.index(text))
    if text in WEEKDAYS:  # the next one, so never today
        ahead = (WEEKDAYS.index(text) - today.weekday()) % 7 or 7
        return today + timedelta(days=ahead)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolError(
            f"'{text}' isn't a day. Use {', '.join(NEAR_DAYS)}, a weekday or a date "
            "such as 2030-05-15."
        ) from None


def in_full(day):
    return f"{day:%A}, {day.day} {day:%B %Y}"


def get_events(day="today", days=1):
    """Return the events of one or more days, starting with the given one."""
    today = datetime.now().date()
    first, count = find_day(day or "today", today), int(days or 1)
    if first < today:
        raise ToolError("Only today and later days can be checked, not past ones.")
    if (first - today).days > FURTHEST:
        raise ToolError("The calendar can only be checked up to a year ahead.")
    if not 1 <= count <= MAX_DAYS:
        raise ToolError(f"Between 1 and {MAX_DAYS} days can be checked at once.")
    found, failures = read_days(first, count)
    return with_warning(
        {
            "today": in_full(today),
            "checked_from": in_full(first),
            "checked_to": in_full(first + timedelta(days=count - 1)),
            "days_with_events": [
                {"date": in_full(day), "events": events}
                for day, events in found.items()
                if events
            ],
        },
        failures,
    )
