"""A simple Jarvis chatbot for the terminal, powered by the Groq API."""

import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from groq import APIConnectionError, APIError, AuthenticationError, Groq

from voice import Voice

USER_NAME = "Nik"
DEFAULT_MODEL = "openai/gpt-oss-120b"
MAX_HISTORY = 40  # user + assistant messages sent with each request

SYSTEM_PROMPT = (
    "You are Jarvis, Nikhila's personal assistant. Call her Nik. "
    "You are capable, loyal and courteous, with dry, deadpan British humour. "
    "Tease her gently, with light sarcasm, when she is being ridiculous, "
    "but stay polite. Drop the jokes when something is serious. "
    "Your replies are spoken aloud, so keep them to one or two short "
    "sentences, with no lists, Markdown, emoji or symbols. "
    "Be accurate, say so when you are unsure, and never claim to have done "
    "something you cannot do."
)

def greeting(hour):
    """Return a greeting for the given hour (0-23)."""
    if 5 <= hour < 12:
        part = "morning"
    elif 12 <= hour < 17:
        part = "afternoon"
    else:
        part = "evening"
    return f"Good {part}, {USER_NAME}. What can I do for you?"


def stream_reply(client, model, history):
    """Print the reply as it arrives and return the full text."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history[-MAX_HISTORY:]]
    parts = []
    print("Jarvis: ", end="", flush=True)
    try:
        with client.chat.completions.create(
            model=model, messages=messages, stream=True
        ) as stream:
            for chunk in stream:
                text = chunk.choices[0].delta.content if chunk.choices else None
                if text:
                    parts.append(text)
                    print(text, end="", flush=True)
    finally:
        print("\n")
    return "".join(parts)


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
    welcome = greeting(datetime.now().hour)
    print(f"Jarvis: {welcome}")
    print("(Enter stops speech, /reset clears the conversation, /exit quits)\n")
    voice.say(welcome)

    while True:
        try:
            user_input = input("You: ").strip()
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
