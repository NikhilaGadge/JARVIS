"""Uses everything in demo mode and reports what it touched, as JSON.

test_demo.py runs this in a process of its own, because demo mode is chosen
before anything is loaded. The "real" settings here are invented too.
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

REAL = {
    "JARVIS_USER_NAME": "Realname",
    "JARVIS_NICKNAME": "Realnick",
    "JARVIS_CITY": "Realcity",
    "ICLOUD_USERNAME": "real@example.com",
    "ICLOUD_APP_PASSWORD": "real-password",
    "GOOGLE_SERVICE_ACCOUNT_FILE": __file__,  # a file that exists
    "JOB_SHEET_ID": "real-sheet",
}

files, connections = set(), []


def audit(event, details):
    """Python calls this for every file opened and every connection made."""
    if event == "open":
        files.add(Path(str(details[0])).name)
    elif event == "socket.getaddrinfo":
        connections.append(str(details[0]))
    elif event == "socket.connect" and details[1][0] != "127.0.0.1":
        connections.append(str(details[1]))


sys.addaudithook(audit)
sys.argv = ["jarvis.py", "--hud", "--demo"]
del os.environ["GROQ_API_KEY"]  # blanked by the tests package
os.environ.update(REAL)  # as if set in Windows, and in .env as well
patch("dotenv.dotenv_values", return_value={**REAL, "GROQ_API_KEY": "key"}).start()
patch("dotenv.load_dotenv", side_effect=AssertionError("loaded all of .env")).start()

import caldav
from google.auth.transport import requests as google

calls = []
for owner, name in ((caldav, "DAVClient"), (google, "AuthorizedSession")):
    patch.object(owner, name, side_effect=lambda *_, name=name, **__: calls.append(name)).start()

from assistant import chat, config, tools
from assistant.errors import ToolError
from assistant.sources import apple_calendar, sheets
from assistant.window import dashboard, desktop

prompts, places = [], []


def fetch_weather(url, params):
    """Answer as Open-Meteo does, noting which city was asked for."""
    if url == tools.GEOCODING_URL:
        places.append(params["name"])
        return {"results": [{"name": "London", "latitude": 51.5, "longitude": -0.1}]}
    return {
        "current": {
            "temperature_2m": 8, "apparent_temperature": 6,
            "weather_code": 61, "wind_speed_10m": 10,
        },
        "daily": {
            "time": ["2030-05-15"], "weather_code": [61], "temperature_2m_max": [12],
            "temperature_2m_min": [6], "precipitation_probability_max": [70],
            "uv_index_max": [1],
        },
    }


def ask(prompt, temperature=1.0):
    prompts.append(prompt)  # and no answer, so the plain wording is used


patch.object(tools, "fetch", fetch_weather).start()

api = dashboard.Api()
panels = {name: getattr(api, name)() for name in ("weather", "events", "tasks", "jobs")}
graph_at_first = api.graph_wanted()
api.remember_graph(False)

talk = chat.Chat(MagicMock())
talk.brief.ask_model = ask
history_at_first = list(talk.history)
said = [talk.greet(), talk.brief.command(None), talk.brief.respond("yes", "")]

refused = []
for fetch, arguments in (
    (sheets.fetch_rows, ("Jobs", "A:R")),
    (apple_calendar.fetch_components, ("name", "password", None)),
):
    try:
        fetch(*arguments)
    except ToolError as e:
        refused.append(str(e))

print(json.dumps({
    "files": sorted(files),
    "connections": connections,
    "calls": calls,
    "refused": refused,
    "panels": panels,
    "tools": {
        name: json.loads(tools.run_tool(name, "{}"))
        for name in ("get_weather", "get_events", "get_to_do_list", "get_job_search_summary")
    },
    "coming_week": json.loads(tools.run_tool("get_events", '{"days": 7}')),
    "said": said,
    "seen_by_model": [chat.SYSTEM_PROMPT, json.dumps(tools.TOOLS), *prompts],
    "places": places,
    "history": history_at_first,
    "name": config.NICKNAME,
    "real_values": [value for name, value in REAL.items() if value != __file__],
    "settings_left": [name for name in REAL if name in os.environ],
    "key": os.environ["GROQ_API_KEY"],
    "graph": [graph_at_first, api.graph_wanted()],
    "window": [desktop.TITLE, desktop.APP, desktop.LOG_FILE.name],
}))
