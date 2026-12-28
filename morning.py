"""The /morning briefing: greeting, date, weather, advice, events, job search, quote."""

import json
import random
from datetime import date
from pathlib import Path

from apple_calendar import get_todays_events
from errors import ToolError
from job_search import GOOD_FIT, get_job_search_summary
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


def counted(number, singular, plural=None):
    return f"{number or 'no'} {singular if number == 1 else plural or singular + 's'}"


def name_list(names, limit=3):
    """Join names for speech, shortening long lists."""
    names = list(dict.fromkeys(names))
    if len(names) > limit:
        names = [*names[:limit], f"{len(names) - limit} more"]
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def jobs_by_fit(jobs):
    """Name jobs grouped by score: 'Fit 8: Acme (2 jobs), Globex; fit 7.5: Initech'."""
    groups = {}
    for job in jobs:
        companies = groups.setdefault(job["fit"], {})
        companies[job["company"]] = companies.get(job["company"], 0) + 1
    text = "; ".join(
        f"fit {fit:g}: "
        + ", ".join(
            name if count == 1 else f"{name} ({count} jobs)"
            for name, count in companies.items()
        )
        for fit, companies in groups.items()
    )
    return text[:1].upper() + text[1:]


def jobs_summary(today):
    try:
        jobs = get_job_search_summary()
    except ToolError as e:
        return f"I can't check your job search. {e}"
    since = date.fromisoformat(jobs["since"])
    days = (today - since).days
    when = "yesterday" if days == 1 else f"{since:%A}" if days < 7 else (
        f"{since.day} {since:%B}"
    )
    text = (
        f"On the job hunt, {counted(jobs['new_jobs_found'], 'new job')} found since "
        f"{when}, and you've applied to {jobs['total_applied']} in total."
    )
    rejections, replies = jobs["new_rejections"], jobs["new_replies"]
    if rejections:
        text += f" {counted(len(rejections), 'new rejection')}: {name_list(rejections)}."
    if replies:
        text += (
            f" {counted(len(replies), 'new reply', 'new replies')}: {name_list(replies)}."
        )
    if not (rejections or replies):
        text += " No new rejections or replies."

    waiting = jobs["waiting_for_user"]
    total, best = waiting["good_fit_open_jobs"], waiting["best_open_jobs"]
    if not total:
        return f"{text} No open jobs with a fit of {GOOD_FIT} or higher are waiting for you."
    text += (
        f" Waiting for you: {counted(total, 'open job')} with a fit of {GOOD_FIT} "
        f"or higher. {jobs_by_fit(best)}"
    )
    return f"{text}, and {total - len(best)} more." if total > len(best) else f"{text}."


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
        f"{events_summary()} {jobs_summary(now.date())} Here's a thought from {author}: “{quote}”"
    )
