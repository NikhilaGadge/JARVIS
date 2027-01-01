"""Tools the model can call: time, weather, calendar, tasks, job search and shares."""

import json
import logging
from contextlib import contextmanager
from datetime import datetime

import httpx

from assistant.config import DEFAULT_CITY
from assistant.errors import ToolError
from assistant.sources.apple_calendar import MAX_DAYS, get_events
from assistant.sources.job_search import get_job_search_summary
from assistant.sources.markets import get_market_overview, get_stock_report
from assistant.sources.todo import get_to_do_list

DAYS = ("today", "tomorrow", "day_after_tomorrow")
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Weather codes used by Open-Meteo (WMO 4677).
CONDITIONS = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "light freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain",
    66: "light freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers",
    85: "light snow showers", 86: "heavy snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with heavy hail",
}


def get_current_time():
    """Return the date and time on this computer."""
    now = datetime.now().astimezone()
    return {
        "time": f"{now:%H:%M}",
        "date": f"{now:%A}, {now.day} {now:%B %Y}",
        "utc_offset": f"{now:%z}",
    }


def fetch(url, params):
    try:
        response = httpx.get(url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ToolError("The weather service could not be reached.") from e


def find_place(city):
    """Look up a city. Accepts a bare name or a form like 'Paris, Texas, USA'."""
    name, *regions = (part.strip().casefold() for part in city.split(","))
    results = fetch(GEOCODING_URL, {"name": name, "count": 10}).get("results")
    if not results:
        raise ToolError(f"No place called {city} was found.")

    def matching_regions(place):
        fields = (place.get(k, "") for k in ("country", "country_code", "admin1"))
        return len({field.casefold() for field in fields} & set(regions))

    # Results come most relevant first, and max() keeps the first of any tie.
    return max(results, key=matching_regions)


def get_weather(city=DEFAULT_CITY, day="today"):
    """Return one day's forecast in Celsius, plus current conditions for today."""
    if day not in DAYS:
        raise ToolError(f"Forecasts are only available for: {', '.join(DAYS)}.")
    place = find_place(city or DEFAULT_CITY)
    data = fetch(
        FORECAST_URL,
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,uv_index_max",
            "timezone": "auto",
            "forecast_days": len(DAYS),
        },
    )
    now, daily, index = data["current"], data["daily"], DAYS.index(day)
    weather = {
        "city": place["name"],
        "region": place.get("admin1", ""),
        "country": place.get("country", ""),
        "day": day,
        "date": daily["time"][index],
        "conditions": CONDITIONS.get(daily["weather_code"][index], "unknown"),
        "high_c": round(daily["temperature_2m_max"][index]),
        "low_c": round(daily["temperature_2m_min"][index]),
        "rain_chance_percent": daily["precipitation_probability_max"][index],
        "uv_index_max": daily["uv_index_max"][index],
    }
    if day == "today":
        weather["now"] = {
            "conditions": CONDITIONS.get(now["weather_code"], "unknown"),
            "temperature_c": round(now["temperature_2m"]),
            "feels_like_c": round(now["apparent_temperature"]),
            "wind_kmh": round(now["wind_speed_10m"]),
        }
    return weather


FUNCTIONS = {
    "get_current_time": get_current_time,
    "get_weather": get_weather,
    "get_events": get_events,
    "get_to_do_list": get_to_do_list,
    "get_job_search_summary": get_job_search_summary,
    "get_market_overview": get_market_overview,
    "get_stock_report": get_stock_report,
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_time",
            "description": "Get the user's current local date and time.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "Get the weather in a city for one day. Today's result includes "
                "current conditions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": (
                            "City, optionally with a country, such as 'Paris, "
                            f"France'. Omit it to use {DEFAULT_CITY}, the user's city."
                        ),
                    },
                    "day": {
                        "type": "string",
                        "enum": list(DAYS),
                        "description": "Which day. Omit it for today.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_events",
            "description": (
                "Get events from the user's Apple Calendar, for today or later days. "
                "It is read-only. For several days, such as a weekend or a week, "
                "make one call with the first day and the number of days. Any day "
                "that was checked but isn't in the result has no events. The result "
                "gives today's date too."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "day": {
                        "type": "string",
                        "description": (
                            "The first day: 'today', 'tomorrow', "
                            "'day_after_tomorrow', a weekday such as 'friday' for "
                            "the next one after today, or a date such as "
                            "'2030-05-15'. Omit it for today."
                        ),
                    },
                    "days": {
                        "type": "integer",
                        "description": (
                            f"How many days to check, from 1 to {MAX_DAYS}. Omit it "
                            "for one day."
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_to_do_list",
            "description": (
                "Get every open task on the user's to-do list. It is read-only. The "
                "tasks are in the order of the list, which isn't an order of "
                "priority, and nothing marks how urgent they are except their own "
                "wording."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_search_summary",
            "description": (
                "Summarise the user's job search from their tracker: new jobs, "
                "total applications, new rejections and replies since the last "
                "check, and what is waiting for them to act on."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_market_overview",
            "description": (
                "Get the stock market figures on the user's dashboard: the S&P 500, "
                "DAX and Nifty 50, with each one's change and date. Use it when the "
                "user asks about the markets in general, never your own memory. "
                "Give every index's level and change, and the day they are from. "
                "Give no predictions, and no advice on investing."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_report",
            "description": (
                "Get the share price of any listed company, or the level of a stock "
                "market index such as the DAX, and how it has changed over a day, "
                "30 days and a year. Use it whenever the user asks how a company or one "
                "particular index is doing, never your own memory. Give the price and two changes at "
                "most, unless they want more. If the result is a different company "
                "from the one they asked about, say so, but don't guess who owns "
                "whom. Give no advice on buying or selling."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "company": {
                        "type": "string",
                        "description": "The company or index, such as 'Siemens'.",
                    },
                },
                "required": ["company"],
            },
        },
    },
]


# Each is called with a tool's name and whether it is running, as Jarvis starts
# and finishes using it. They must return quickly.
watchers = []


def tell_watchers(name, running):
    for watcher in watchers:
        try:
            watcher(name, running)
        except Exception:  # watching must never stop the tool itself
            logging.exception("A tool watcher failed")


@contextmanager
def using(name):
    """Let the watchers know that Jarvis is using a tool."""
    tell_watchers(name, True)
    try:
        yield
    finally:
        tell_watchers(name, False)


def run_tool(name, arguments):
    """Run a tool the model asked for and return its result as JSON."""
    try:
        with using(name):
            result = FUNCTIONS[name](**(json.loads(arguments or "{}") or {}))
    except ToolError as e:
        result = {"error": str(e)}
    except (KeyError, TypeError, ValueError) as e:
        result = {"error": f"The {name} tool failed: {e!r}"}
    return json.dumps(result, ensure_ascii=False)
