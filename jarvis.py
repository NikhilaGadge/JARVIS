"""A simple Jarvis chatbot for the terminal, powered by the Groq API."""

import os
import sys
import time
from datetime import datetime

import httpx
from groq import (
    APIConnectionError,
    APIError,
    AuthenticationError,
    Groq,
    GroqError,
    RateLimitError,
)

from config import NICKNAME, USER_NAME
from morning import Line, MorningBrief, compose
from talk import read_message
from tools import TOOLS, run_tool
from voice import Voice

DEFAULT_MODEL = "openai/gpt-oss-120b"
MAX_HISTORY = 40  # user + assistant messages sent with each request
TEMPERATURE = 0.5  # lower is more accurate, higher is more playful
MAX_REPLY_TOKENS = 1024  # includes hidden reasoning; stops runaway replies
MAX_BRIEF_TOKENS = 3000  # the brief is several lines at once
MAX_RATE_LIMIT_WAIT = 10  # seconds; any longer and the brief is read plainly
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
    "sentences, with no lists, Markdown, emoji or symbols. "
    "When they ask you to do something you can do, first confirm it in a few "
    "words of your own, in the spirit of 'I'll take care of it' but never the "
    "same twice, then give the result. If you can't do it, say so instead of "
    "confirming. "
    "When you give news of their job search, slip in one short, friendly "
    "tease, not always in the same place. "
    "Be accurate, say so when you are unsure, and never claim to have done "
    "something you cannot do."
)


def stream_message(client, model, messages, allow_tools):
    """Print one model message as it arrives. Return its text and tool calls."""
    parts = []
    calls = {}  # tool calls arrive in pieces, grouped by index
    with client.chat.completions.create(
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
                print(delta.content, end="", flush=True)
            for piece in delta.tool_calls or []:
                call = calls.setdefault(
                    piece.index, {"id": "", "name": "", "arguments": ""}
                )
                call["id"] = piece.id or call["id"]
                if piece.function:
                    call["name"] += piece.function.name or ""
                    call["arguments"] += piece.function.arguments or ""
    return "".join(parts), list(calls.values())


def stream_reply(client, model, history, note=None):
    """Print the reply, running any tools it needs, and return the full text.

    note is extra guidance for this reply only.
    """
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history[-MAX_HISTORY:]]
    if note:
        messages.append({"role": "system", "content": note})
    texts = []
    print("Jarvis: ", end="", flush=True)
    try:
        for round_number in range(MAX_TOOL_ROUNDS + 1):
            text, calls = stream_message(
                client, model, messages, allow_tools=round_number < MAX_TOOL_ROUNDS
            )
            if text:
                texts.append(text)
            if not calls:
                break
            if text:
                print(" ", end="", flush=True)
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
    finally:
        print("\n")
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
    create = client.with_options(max_retries=0, timeout=15).chat.completions.create
    try:
        try:
            response = create(**request)
        except RateLimitError as e:
            wait = float(e.response.headers.get("retry-after", "inf"))
            if wait > MAX_RATE_LIMIT_WAIT:
                return None
            time.sleep(wait)
            response = create(**request)
    except (GroqError, httpx.HTTPError, ValueError):
        return None
    if not response.choices or response.choices[0].finish_reason != "stop":
        return None
    return response.choices[0].message.content


def say_plainly(text):
    """Print a line that didn't come from the model, if there is one."""
    if text:
        print(f"Jarvis: {text}\n")
    return text


def main():
    # Model output can contain characters a legacy Windows code page can't print.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and add your key.")
    model = os.getenv("GROQ_MODEL", "").strip() or DEFAULT_MODEL

    client = Groq(api_key=api_key)

    def ask(prompt, temperature=1.0):
        return ask_once(client, model, prompt, temperature)

    voice = Voice()
    brief = MorningBrief(ask)
    welcome = brief.greet(datetime.now())
    history = [{"role": "assistant", "content": welcome}]
    print(f"Jarvis: {welcome}")
    print(
        "(/morning starts your brief, /reset clears the conversation, "
        "/exit quits, Enter stops speech)"
    )
    print(
        "(To talk, hold Space on an empty line, speak, then let go. "
        "Or just type.)\n"
    )
    voice.say(welcome)

    while True:
        try:
            user_input = read_message(client, on_talk=voice.stop)
        except AuthenticationError:
            sys.exit("Groq rejected the API key. Check GROQ_API_KEY in .env.")
        except (EOFError, KeyboardInterrupt):
            print("\nJarvis: Goodbye.")
            voice.say("Goodbye.")
            voice.wait()
            return

        voice.stop()
        if not user_input:
            continue
        command = user_input.lower()
        if command in {"/exit", "/quit", "exit", "quit"}:
            print("Jarvis: Goodbye.")
            voice.say("Goodbye.")
            voice.wait()
            return
        if command == "/reset":
            history.clear()
            done = Line(
                "Confirm that you have forgotten this conversation, as asked.",
                "Conversation cleared.",
                remember=True,
            )
            text = compose(ask, "The user cleared the chat.", {"reset": done})["reset"]
            print(f"Jarvis: {text}\n")
            voice.say(text)
            continue

        last_reply = history[-1]["content"] if history else ""
        try:
            if command == "/morning":
                user_input = "Give me my brief."
                text = brief.command(datetime.now())
            else:
                text = brief.respond(user_input, last_reply)
        except KeyboardInterrupt:
            print("[Brief cancelled]\n")
            continue
        if text:
            print(f"Jarvis: {text}\n")
            voice.say(text)
            # Remembered, so follow-up questions about it make sense.
            history.append({"role": "user", "content": user_input})
            history.append({"role": "assistant", "content": text})
            continue

        history.append({"role": "user", "content": user_input})
        try:
            reply = stream_reply(client, model, history, brief.note)
            brief.replied(reply)
        except AuthenticationError:
            sys.exit("Groq rejected the API key. Check GROQ_API_KEY in .env.")
        except KeyboardInterrupt:
            print("[Reply cancelled]\n")
            reply = ""
        except (APIConnectionError, httpx.HTTPError):
            print("[Could not reach Groq. Check your connection and try again.]\n")
            reply = say_plainly(brief.offer_plainly())
        except APIError as e:
            print(f"[Groq error: {e.message}]\n")
            reply = say_plainly(brief.offer_plainly())

        if reply:
            history.append({"role": "assistant", "content": reply})
            voice.say(reply)
        else:
            history.pop()  # drop the unanswered message so a retry starts clean


if __name__ == "__main__":
    if "--hud" in sys.argv[1:]:
        import dashboard  # only needed for the window

        dashboard.run()
    else:
        main()
