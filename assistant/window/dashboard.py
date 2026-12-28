"""The Jarvis dashboard: a desktop window showing a local page.

The page calls the methods of Api directly, so there is no web server and
nothing for other devices to connect to.
"""

import json
import logging
import queue
import threading
from pathlib import Path

import webview

from assistant import MAIN_FOLDER, demo
from assistant.conversation import Conversation
from assistant.errors import ToolError
from assistant.sources.apple_calendar import get_todays_events
from assistant.sources.job_search import get_job_search
from assistant.sources.markets import get_markets
from assistant.sources.todo import get_open_tasks
from assistant.tools import TOOLS, get_weather, watchers
from assistant.window import desktop

PAGE = Path(__file__).with_name("hud") / "index.html"
# Kept here because the window forgets everything the page stores itself.
SETTINGS_FILE = MAIN_FOLDER / ".hud_settings.json"


def result_of(function, **options):
    """Return a function's result, or its problem for the page to show."""
    try:
        return function(**options)
    except ToolError as e:
        logging.warning("Skipped on the dashboard: %s", e)
        return {"error": str(e)}


class Api:
    """What the page may ask for. None of it changes the calendar or sheet.

    pywebview runs each call in a thread of its own. Names starting with an
    underscore are hidden from the page.
    """

    def __init__(self):
        self._window = None
        self._events = queue.Queue()  # for the page, in order
        self._conversation = Conversation(self._events.put, close=self._close)
        self._started = False
        self._closing = threading.Event()

    def start(self):
        """Begin the conversation, once the page is ready to show it."""
        if self._started:
            return
        self._started = True
        watchers.append(self._tool_used)
        threading.Thread(target=self._send_events, daemon=True).start()
        self._conversation.start()

    def send(self, message):
        return self._conversation.send(message)

    def talk(self, press):
        return self._conversation.talk(press)

    def release(self, press):
        self._conversation.release(press)

    def interrupt(self):
        self._conversation.interrupt()

    def weather(self):
        return result_of(get_weather)

    def events(self):
        return result_of(get_todays_events)

    def tasks(self):
        return result_of(get_open_tasks, limit=None)

    def jobs(self):
        return result_of(get_job_search)

    def markets(self):
        return result_of(get_markets)

    def tools(self):
        """Name the tools the model can really call."""
        return [
            {key: tool["function"][key] for key in ("name", "description")}
            for tool in TOOLS
        ]

    def graph_wanted(self):
        """Tell whether the graph was left on. It starts on."""
        if demo.ACTIVE:
            return True
        try:
            settings = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return settings["graph"] is not False
        except (OSError, ValueError, KeyError, TypeError):
            return True

    def remember_graph(self, on):
        if demo.ACTIVE:
            return
        try:
            SETTINGS_FILE.write_text(json.dumps({"graph": bool(on)}), encoding="utf-8")
        except OSError as e:
            logging.warning("The graph setting was not saved: %s", e)

    def _tool_used(self, name, running):
        self._events.put({"type": "tool", "name": name, "running": running})

    def _send_events(self):
        while True:
            event = self._events.get()
            if self._closing.is_set():
                return  # the page is going away
            self._window.run_js(f"receive({json.dumps(event)})")

    def _shut_down(self):
        self._closing.set()
        self._conversation.shut_down()

    def _close(self):
        # Closing waits a moment, so the page's own call can finish first.
        threading.Timer(0.2, self._window.destroy).start()


def run():
    """Open the dashboard and wait until it is closed."""
    desktop.be_an_app()
    api = Api()
    window = api._window = webview.create_window(
        desktop.TITLE,
        PAGE.as_uri(),
        js_api=api,
        width=1280,
        height=800,
        min_size=(960, 720),
        background_color="#000000",
    )
    window.events.closing += api._shut_down
    window.events.shown += lambda: desktop.colour_title_bar(
        window.native.Handle.ToInt64()
    )
    webview.start(icon=str(desktop.ICON))
