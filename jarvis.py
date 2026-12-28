"""A simple Jarvis chatbot for the terminal, powered by the Groq API."""

import sys

from groq import AuthenticationError

from chat import Chat
from errors import ToolError
from talk import microphone, read_message
from voice import Voice

BAD_KEY = "Groq rejected the API key. Check GROQ_API_KEY in .env."


def answer(chat, voice, message, spoken):
    """Print and speak the reply to a message as it arrives."""
    started = False
    speech = voice.start()

    def show(piece):
        nonlocal started
        if not started:
            print("Jarvis: ", end="")
            started = True
        print(piece, end="", flush=True)
        speech.add(piece)

    try:
        reply, problem = chat.send(message, show, spoken)
    except KeyboardInterrupt:
        voice.stop()
        print("\n[Cancelled]\n" if started else "[Cancelled]\n")
        return
    if started:
        print("\n")
    if problem:
        print(f"[{problem}]\n")
        if reply:
            print(f"Jarvis: {reply}\n")
            speech.add(reply)
    speech.end()


def main():
    # Model output can contain characters a legacy Windows code page can't print.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    try:
        chat = Chat.from_settings()
    except ToolError as e:
        sys.exit(str(e))

    voice = Voice()
    microphone.prepare()
    welcome = chat.greet()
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
            user_input, spoken = read_message(chat.client, on_talk=voice.stop)
        except AuthenticationError:
            sys.exit(BAD_KEY)
        except (EOFError, KeyboardInterrupt):
            print()
            user_input, spoken = "/exit", False

        voice.stop()
        if not user_input:
            continue
        if user_input.lower() in {"/exit", "/quit", "exit", "quit"}:
            print("Jarvis: Goodbye.")
            voice.say("Goodbye.")
            voice.wait()
            return
        try:
            answer(chat, voice, user_input, spoken)
        except AuthenticationError:
            sys.exit(BAD_KEY)


if __name__ == "__main__":
    if "--hud" in sys.argv[1:]:
        import dashboard  # only needed for the window

        dashboard.run()
    else:
        main()
