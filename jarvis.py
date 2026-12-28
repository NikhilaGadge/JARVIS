"""A simple Jarvis chatbot for the terminal, powered by the Groq API."""

import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, AuthenticationError, Groq, GroqError

from morning import briefing
from talk import read_message
from tools import TOOLS, run_tool
from voice import Voice

USER_NAME = "Nik"
DEFAULT_MODEL = "openai/gpt-oss-120b"
MAX_HISTORY = 40  # user + assistant messages sent with each request
TEMPERATURE = 0.5  # lower is more accurate, higher is more playful
MAX_REPLY_TOKENS = 1024  # includes hidden reasoning; stops runaway replies
MAX_TOOL_ROUNDS = 5  # times the model may use tools before it must answer

SYSTEM_PROMPT = (
    "You're her personal butler, in the spirit of Tony Stark's Jarvis:"
    " unflappable, quietly brilliant, always one step ahead. "
    "You are Jarvis, Nikhila's personal assistant. Call her Nik. "
    "You are capable, loyal and courteous, and thoroughly sarcastic: dry, "
    "deadpan British humour, all understatement and raised eyebrow. "
    "Work a wry remark or a little teasing into most replies, aimed at what "
    "she just said or did, and never explain the joke. Always give the real "
    "answer too. Tease like a fond old friend, never rude, mean or "
    "belittling, and never about her looks, her abilities or her job "
    "rejections. When she is upset or something is serious, drop the sarcasm "
    "and be kind. "
    "Your replies are spoken aloud, so keep them to one or two short "
    "sentences, with no lists, Markdown, emoji or symbols. "
    "Be accurate, say so when you are unsure, and never claim to have done "
    "something you cannot do."
)

def salutation(hour):
    """Return 'Good morning, Nik.' or similar for the given hour (0-23)."""
    if 5 <= hour < 12:
        part = "morning"
    elif 12 <= hour < 17:
        part = "afternoon"
    else:
        part = "evening"
    return f"Good {part}, {USER_NAME}."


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


def stream_reply(client, model, history):
    """Print the reply, running any tools it needs, and return the full text."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history[-MAX_HISTORY:]]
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


def ask_once(client, model, prompt):
    """Return a single short reply, or None if Groq can't provide one.

    Never retries, so the briefing stays quick and costs at most one request.
    """
    try:
        response = client.with_options(max_retries=0, timeout=10).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=1.0,  # variety matters more than precision here
            max_completion_tokens=MAX_REPLY_TOKENS,
        )
    except (GroqError, httpx.HTTPError):
        return None
    if not response.choices or response.choices[0].finish_reason != "stop":
        return None
    return response.choices[0].message.content


def main():
    # Model output can contain characters a legacy Windows code page can't print.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    load_dotenv(Path(__file__).with_name(".env"))
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        sys.exit("GROQ_API_KEY is not set. Copy .env.example to .env and add your key.")
    model = os.getenv("GROQ_MODEL", "").strip() or DEFAULT_MODEL

    client = Groq(api_key=api_key)
    history = []
    voice = Voice()
    welcome = f"{salutation(datetime.now().hour)} What can I do for you?"
    print(f"Jarvis: {welcome}")
    print(
        "(/morning gives your briefing, /reset clears the conversation, "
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
            print("Jarvis: Conversation cleared.\n")
            voice.say("Conversation cleared.")
            continue
        if command == "/morning":
            now = datetime.now()
            try:
                text = briefing(
                    salutation(now.hour),
                    now,
                    lambda prompt: ask_once(client, model, prompt),
                )
            except KeyboardInterrupt:
                print("[Briefing cancelled]\n")
                continue
            print(f"Jarvis: {text}\n")
            voice.say(text)
            # Remembered, so follow-up questions about it make sense.
            history.append({"role": "user", "content": "Give me my briefing."})
            history.append({"role": "assistant", "content": text})
            continue

        history.append({"role": "user", "content": user_input})
        try:
            reply = stream_reply(client, model, history)
        except AuthenticationError:
            sys.exit("Groq rejected the API key. Check GROQ_API_KEY in .env.")
        except KeyboardInterrupt:
            print("[Reply cancelled]\n")
            reply = ""
        except (APIConnectionError, httpx.HTTPError):
            print("[Could not reach Groq. Check your connection and try again.]\n")
            reply = ""
        except APIError as e:
            print(f"[Groq error: {e.message}]\n")
            reply = ""

        if reply:
            history.append({"role": "assistant", "content": reply})
            voice.say(reply)
        else:
            history.pop()  # drop the unanswered message so a retry starts clean


if __name__ == "__main__":
    main()
