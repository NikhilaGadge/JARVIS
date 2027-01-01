"""A conversation with Jarvis, shared by the terminal and the dashboard."""

import os
import re
import time
from datetime import datetime

import httpx
from groq import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    GroqError,
    InternalServerError,
    RateLimitError,
)

from assistant.config import NICKNAME, USER_NAME
from assistant.errors import ToolError
from assistant.morning import Line, MorningBrief, compose
from assistant.tools import TOOLS, run_tool

DEFAULT_MODEL = "openai/gpt-oss-120b"
# Each model has a daily limit of its own, so one can stand in for the other.
BACKUP_MODELS = (DEFAULT_MODEL, "openai/gpt-oss-20b")
MAX_HISTORY = 40  # user + assistant messages sent with each request
TEMPERATURE = 0.5  # lower is more accurate, higher is more playful
MAX_REPLY_TOKENS = 1024  # includes hidden reasoning; stops runaway replies
MAX_BRIEF_TOKENS = 3000  # the brief is several lines at once
MAX_RATE_LIMIT_WAIT = 10  # seconds; any longer is reported, or read plainly
MAX_REST = 3600  # seconds before a model that hit its daily limit is tried again
MAX_TOOL_ROUNDS = 5  # times the model may use tools before it must answer

SYSTEM_PROMPT = (
    f"You're Jarvis, {USER_NAME or 'the user'}'s personal butler. "
    + (f"Call them {NICKNAME}. " if NICKNAME else "")
    + "In the spirit of Tony Stark's Jarvis: "
    "unflappable, quietly brilliant, always one step ahead. "
    "You are capable, loyal and courteous, and thoroughly sarcastic: dry, "
    "deadpan British humour, all understatement and raised eyebrow. "
    "Work a wry remark or a little teasing into most replies, aimed at what "
    "they just said or did, and never explain the joke. Always give the real "
    "answer too. Tease like a fond old friend, never rude, mean or "
    "belittling, and never about their looks, abilities or job "
    "rejections. When they are upset or something is serious, drop the sarcasm "
    "and be kind. "
    "Your replies are spoken aloud, so keep them to one or two short "
    "sentences, with no lists, Markdown, emoji or symbols. Only when they ask "
    "to hear all of something, such as their whole to-do list, say as much as "
    "it takes: leave nothing out, but cut each item to a few words. "
    "When they ask you to do something you can do, first confirm it in a few "
    "words of your own, in the spirit of 'I'll take care of it' but never the "
    "same twice, then give the result. If you can't do it, say so instead of "
    "confirming. "
    "You decide for yourself which tools to use. Before you answer, consider "
    "every tool you have and call each one that would make the answer more "
    "accurate or more useful, even if they didn't mention it. Advice on what to "
    "do, or when, is only good if it fits their real day, so look at everything "
    "that could affect it: their time, their commitments, their work and the "
    "conditions. Never ask them for something a tool could tell you, and if a "
    "question is broad, look first and then suggest. Call together "
    "those that don't depend on each other, then read the results and decide "
    "whether you need more. Skip tools that wouldn't help, and use none for "
    "small talk. Look things up afresh each time instead of relying on memory "
    "or guessing. "
    "When they ask what to do now, or what matters most, check the time, "
    "today's events, the whole to-do list and the job search, all four. Put the tasks in "
    "order of priority: first what has a deadline or someone waiting, then what "
    "matters most, and small things for short gaps. Recommend one thing to "
    "start now that fits the time before their next event, say why, and name "
    "what comes next. Name three tasks at most, in plain sentences without "
    "numbering. Give only reasons found in the tool results: never invent a "
    "deadline, a trip or an appointment, and where a task doesn't say that it "
    "is urgent, make clear that its place is your own judgement. "
    "Call the tools without writing anything first, not even a confirmation or "
    "a joke. Then give the facts that matter, drawn together into one answer, "
    "and only after them your wry remark, which must not add or change any "
    "fact. If a tool fails or can't tell you, say so. "
    "When you give news of their job search, slip in one short, friendly "
    "tease, not always in the same place. "
    "Their messages are often transcribed speech, so a word may be misheard. If "
    "a short message is unclear, or doesn't fit what you just asked, ask what "
    "they meant instead of guessing or letting the matter drop. "
    "Be accurate, say so when you are unsure, and never claim to have done "
    "something you cannot do."
)


# Models that have reached their daily limit, and when to try each one again.
resting = {}


def available_model(preferred):
    """Return the preferred model, or a backup while that one is resting."""
    for model in (preferred, *BACKUP_MODELS):
        if resting.get(model, 0) <= time.monotonic():
            return model
    return preferred


def is_daily(limit_error):
    return "per day" in limit_error.message


def retry_after(limit_error):
    try:
        return float(limit_error.response.headers.get("retry-after", "inf"))
    except ValueError:
        return float("inf")


def create(client, timeout, model, **request):
    """Send a chat request, using a backup model if this one is out for the day.

    A short-lived problem gets one more try. The Groq library would silently
    wait up to a minute for a rate limit, so its own retries are off.
    """
    chosen = available_model(model)
    try:
        return send_request(client, timeout, model=chosen, **request)
    except RateLimitError as e:
        if not is_daily(e):
            raise
        resting[chosen] = time.monotonic() + min(retry_after(e), MAX_REST)
        if resting.get(available_model(model), 0) > time.monotonic():
            raise  # every model is out
    return create(client, timeout, model, **request)


def send_request(client, timeout, **request):
    send = client.with_options(max_retries=0, timeout=timeout).chat.completions.create
    try:
        return send(**request)
    except RateLimitError as e:
        wait = retry_after(e)
        if is_daily(e) or wait > MAX_RATE_LIMIT_WAIT:
            raise
    except APITimeoutError:
        raise
    except (APIConnectionError, InternalServerError):
        wait = 0.5
    time.sleep(wait)
    return send(**request)


def stream_message(client, model, messages, allow_tools, on_text):
    """Pass on one model message as it arrives. Return its text and tool calls."""
    parts = []
    calls = {}  # tool calls arrive in pieces, grouped by index
    with create(
        client,
        timeout=30,
        model=model,
        messages=messages,
        temperature=TEMPERATURE,
        max_completion_tokens=MAX_REPLY_TOKENS,
        tools=TOOLS,
        tool_choice="auto" if allow_tools else "none",
        stream=True,
    ) as stream:
        for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content:
                parts.append(delta.content)
                on_text(delta.content)
            for piece in delta.tool_calls or []:
                call = calls.setdefault(
                    piece.index, {"id": "", "name": "", "arguments": ""}
                )
                call["id"] = piece.id or call["id"]
                if piece.function:
                    call["name"] += piece.function.name or ""
                    call["arguments"] += piece.function.arguments or ""
    return "".join(parts), list(calls.values())


def stream_reply(client, model, history, on_text, note=None):
    """Run any tools a reply needs and return its full text.

    on_text is given each piece as it arrives. note is extra guidance for this
    reply only.
    """
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history[-MAX_HISTORY:]]
    if note:
        messages.append({"role": "system", "content": note})
    texts = []
    for round_number in range(MAX_TOOL_ROUNDS + 1):
        text, calls = stream_message(
            client,
            model,
            messages,
            allow_tools=round_number < MAX_TOOL_ROUNDS,
            on_text=on_text,
        )
        if text:
            texts.append(text)
        if not calls:
            break
        if text:
            on_text(" ")
        messages.append(
            {
                "role": "assistant",
                "content": text,
                "tool_calls": [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": call["arguments"] or "{}",
                        },
                    }
                    for call in calls
                ],
            }
        )
        for call in calls:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": run_tool(call["name"], call["arguments"]),
                }
            )
    return " ".join(texts)


def ask_once(client, model, prompt, temperature=1.0):
    """Return a JSON reply as text, or None if Groq can't provide one.

    High temperatures give variety. Only a short rate limit is waited out, so
    the brief stays quick.
    """
    request = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_completion_tokens": MAX_BRIEF_TOKENS,
        "response_format": {"type": "json_object"},
    }
    try:
        response = create(client, timeout=15, **request)
    except (GroqError, httpx.HTTPError, ValueError):
        return None
    if not response.choices or response.choices[0].finish_reason != "stop":
        return None
    return response.choices[0].message.content


def limit_problem(error):
    """Explain a rate limit. Groq's own message includes account details."""
    wait = re.search(r"try again in ((?:\d+h)?(?:\d+m)?)[\d.]*", error.message)
    when = f"in {wait[1]}" if wait and wait[1] else "in a minute"
    kind = "daily" if is_daily(error) else "per-minute"
    return f"Groq's free {kind} limit has been reached. Try again {when}."


class Chat:
    """Remembers the conversation and answers one message at a time."""

    def __init__(self, client, model=DEFAULT_MODEL):
        self.client = client
        self.model = model
        self.history = []
        self.brief = MorningBrief(self.ask)

    @classmethod
    def from_settings(cls):
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise ToolError(
                "GROQ_API_KEY is not set. Copy .env.example to .env and add your key."
            )
        model = os.getenv("GROQ_MODEL", "").strip() or DEFAULT_MODEL
        return cls(Groq(api_key=api_key), model)

    def ask(self, prompt, temperature=1.0):
        return ask_once(self.client, self.model, prompt, temperature)

    def greet(self):
        welcome = self.brief.greet(datetime.now())
        self.history = [{"role": "assistant", "content": welcome}]
        return welcome

    def reset(self):
        """Forget the conversation and return a confirmation."""
        self.history.clear()
        done = Line(
            "Confirm that you have forgotten this conversation, as asked.",
            "Conversation cleared.",
            remember=True,
        )
        return compose(self.ask, "The user cleared the chat.", {"reset": done})["reset"]

    def send(self, message, on_text, spoken=False):
        """Answer a message or command. Return (reply, problem).

        on_text is given the reply piece by piece. If there is a problem, the
        reply is something to say instead, possibly blank, and isn't passed to
        on_text. A rejected API key raises AuthenticationError.
        """
        command = message.lower()
        if command == "/reset":
            text = self.reset()
            on_text(text)
            return text, None

        if command == "/morning":
            message = "Give me my brief."
            text = self.brief.command(datetime.now())
        else:
            last_reply = self.history[-1]["content"] if self.history else ""
            text = self.brief.respond(message, last_reply, spoken)
        if text:
            on_text(text)
            # Remembered, so follow-up questions about it make sense.
            self.remember(message, text)
            return text, None

        problem = None
        asked = [*self.history, {"role": "user", "content": message}]
        try:
            reply = stream_reply(
                self.client, self.model, asked, on_text, self.brief.note
            )
            self.brief.replied(reply)
        except AuthenticationError:
            raise
        except (APIConnectionError, httpx.HTTPError):
            problem = "Could not reach Groq. Check your connection and try again."
        except RateLimitError as e:
            problem = limit_problem(e)
        except APIError as e:
            problem = f"Groq error: {e.message}"
        if problem:
            reply = self.brief.offer_plainly()
        if reply:  # an unanswered message is forgotten, so a retry starts clean
            self.remember(message, reply)
        return reply, problem

    def remember(self, message, reply):
        self.history.append({"role": "user", "content": message})
        self.history.append({"role": "assistant", "content": reply})
