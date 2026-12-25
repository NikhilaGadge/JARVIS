"""The /morning briefing: greeting, date, weather, advice, events and a quote."""

import json
import random
from pathlib import Path

from apple_calendar import get_todays_events
from errors import ToolError
from tools import get_weather

# Recent advice, kept so the model can avoid repeating itself.
ADVICE_LOG = Path(__file__).with_name(".advice_log.json")
ADVICE_REMEMBERED = 14

QUOTES = (
    ("The best way out is always through.", "Robert Frost"),
    ("How we spend our days is, of course, how we spend our lives.", "Annie Dillard"),
    ("We suffer more often in imagination than in reality.", "Seneca"),
    ("Hope is the thing with feathers that perches in the soul.", "Emily Dickinson"),
    ("I am no bird; and no net ensnares me.", "Charlotte Brontë"),
    (
        "To travel hopefully is a better thing than to arrive.",
        "Robert Louis Stevenson",
    ),
    (
        "The cure for anything is salt water: sweat, tears or the sea.",
        "Isak Dinesen",
    ),
    ("Chance favours only the prepared mind.", "Louis Pasteur"),
)


def degrees(value):
    return f"{value} degree{'' if abs(value) == 1 else 's'}"


def weather_summary(weather):
    now = weather["now"]
    return (
        f"In {weather['city']} it's {degrees(now['temperature_c'])} right now, "
        f"with {now['conditions']}. Today's forecast is {weather['conditions']}, "
        f"with a high of {weather['high_c']}, a low of {weather['low_c']} and a "
        f"{weather['rain_chance_percent']} percent chance of rain."
    )


def choose_advice(weather):
    """Return what to advise, and a built-in line that says it.

    The rules live here rather than in the prompt so the advice always fits
    the weather. The model only chooses the wording.
    """
    conditions = weather["conditions"]
    rain_chance = weather["rain_chance_percent"] or 0
    wet = any(word in conditions for word in ("rain", "drizzle", "shower"))
    if "thunder" in conditions:
        return "stay indoors during the storms", "Best stay indoors during the storms."
    if "snow" in conditions or "freezing" in conditions:
        return (
            "wear sturdy shoes because it may be slippery",
            "Wear sturdy shoes, it may be slippery.",
        )
    if rain_chance >= 50 or (wet and rain_chance >= 30):
        return "take an umbrella", "Take an umbrella."
    if weather["now"]["wind_kmh"] >= 40:
        return "wear something windproof", "Wear something windproof."
    if (weather["uv_index_max"] or 0) >= 3:
        return "put on sunscreen", "Put on some sunscreen."
    if weather["high_c"] >= 28:
        return "drink plenty of water in the heat", "Drink plenty of water."
    if weather["high_c"] <= 7:
        return "wear a warm coat", "Wear a warm coat."
    if "clear" in conditions:
        return "take sunglasses", "Take your sunglasses."
    return (
        "no special precautions are needed for the weather",
        "No special precautions needed today.",
    )


def load_recent_advice():
    try:
        lines = json.loads(ADVICE_LOG.read_text(encoding="utf-8"))
        return [str(line) for line in lines][-ADVICE_REMEMBERED:]
    except (OSError, ValueError, TypeError):
        return []


def is_usable(line):
    """Reject empty, rambling or garbled model output."""
    readable = sum(c.isalpha() or c.isspace() for c in line)
    return 10 <= len(line) <= 200 and readable >= 0.8 * len(line)


def weather_advice(weather, ask_model):
    """Return one line of advice, worded by the model when it is available."""
    advice, built_in = choose_advice(weather)
    recent = load_recent_advice()
    prompt = (
        f"Today's weather: {weather['conditions']}, high of {weather['high_c']} "
        f"Celsius. Write one sentence of 10 to 20 words that gives me this "
        f"advice: {advice}. Work in a deadpan joke about the weather or about me "
        "ignoring you. Bare advice without the joke is not acceptable, but the "
        "advice must still be clear. Don't greet me, use my name, quote any figures or add other advice."
    )
    if recent:
        prompt += (
            " You have already used the lines below, so use a clearly different "
            "joke and sentence structure:\n" + "\n".join(recent)
        )
    line = " ".join((ask_model(prompt) or "").split()).strip('"“”')
    if not is_usable(line) or line in recent:
        return built_in
    try:
        ADVICE_LOG.write_text(
            json.dumps([*recent, line][-ADVICE_REMEMBERED:], ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass  # only costs some variety
    return line


def describe_event(event):
    if "all_day" in event:
        return f"{event['title']}, all day"
    if "start" in event and "end" in event:
        return f"{event['title']}, from {event['start']} to {event['end']}"
    if "start" in event:
        return f"{event['title']}, at {event['start']}"
    if "end" in event:
        return f"{event['title']}, until {event['end']}"
    return event["title"]


def events_summary():
    try:
        calendar = get_todays_events()
    except ToolError as e:
        return f"I can't check your calendar. {e}"
    events, warning = calendar["events"], calendar.get("warning")
    if events:
        count = "one event" if len(events) == 1 else f"{len(events)} events"
        listed = "; ".join(describe_event(event) for event in events)
        summary = f"You have {count} today: {listed}."
    elif warning:
        summary = "I found no events today."
    else:
        summary = "Your calendar is clear today."
    return f"{summary} {warning}" if warning else summary


def briefing(salutation, now, ask_model):
    """Return the whole briefing as text that reads well aloud.

    ask_model takes a prompt and returns the reply, or None if unavailable.
    """
    try:
        weather = get_weather()
    except ToolError as e:
        outlook = f"I can't give you today's weather. {e}"
    else:
        outlook = f"{weather_summary(weather)} {weather_advice(weather, ask_model)}"
    quote, author = random.choice(QUOTES)
    return (
        f"{salutation} It's {now:%A}, {now.day} {now:%B %Y}. {outlook} "
        f"{events_summary()} Here's a thought from {author}: “{quote}”"
    )
