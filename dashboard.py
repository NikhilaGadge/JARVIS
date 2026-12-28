"""The Jarvis dashboard: a desktop window showing a local page.

The page calls the methods of Api directly, so there is no web server and
nothing for other devices to connect to.
"""

from pathlib import Path

import webview

from errors import ToolError
from tools import get_weather

PAGE = Path(__file__).with_name("hud") / "index.html"


class Api:
    """What the page may ask for. Everything here is read-only."""

    def weather(self):
        try:
            return get_weather()
        except ToolError as e:
            return {"error": str(e)}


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
