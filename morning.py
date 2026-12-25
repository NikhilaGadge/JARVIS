"""The /morning briefing: greeting, date, today's weather and a quote."""

import random

from tools import ToolError, get_weather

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


def weather_summary():
    try:
        weather = get_weather()
    except ToolError as e:
        return f"I can't give you today's weather. {e}"
    now = weather["now"]
    return (
        f"In {weather['city']} it's {degrees(now['temperature_c'])} right now, "
        f"with {now['conditions']}. Today's forecast is {weather['conditions']}, "
        f"with a high of {weather['high_c']}, a low of {weather['low_c']} and a "
        f"{weather['rain_chance_percent']} percent chance of rain."
    )


def briefing(salutation, now):
    """Return the whole briefing as text that reads well aloud."""
    quote, author = random.choice(QUOTES)
    return (
        f"{salutation} It's {now:%A}, {now.day} {now:%B %Y}. {weather_summary()} "
        f"Here's a thought from {author}: “{quote}”"
    )
