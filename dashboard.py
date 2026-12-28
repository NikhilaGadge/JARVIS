"""The Jarvis dashboard: a desktop window showing a local page.

The page calls the methods of Api directly, so there is no web server and
nothing for other devices to connect to.
"""

from pathlib import Path

import webview

from apple_calendar import get_todays_events
from errors import ToolError
from job_search import get_job_search_summary
from todo import get_open_tasks
from tools import get_weather

PAGE = Path(__file__).with_name("hud") / "index.html"


def result_of(function, **options):
    """Return a function's result, or its problem for the page to show."""
    try:
        return function(**options)
    except ToolError as e:
        return {"error": str(e)}


class Api:
    """What the page may ask for. None of it changes the calendar or sheet."""

    def weather(self):
        return result_of(get_weather)

    def events(self):
        return result_of(get_todays_events)

    def tasks(self):
        return result_of(get_open_tasks, limit=None)

    def jobs(self):
        return result_of(get_job_search_summary)


def run():
    """Open the dashboard and wait until it is closed."""
    webview.create_window(
        "Jarvis",
        PAGE.as_uri(),
        js_api=Api(),
        width=1280,
        height=800,
        min_size=(960, 640),
        background_color="#000000",
    )
    webview.start()
