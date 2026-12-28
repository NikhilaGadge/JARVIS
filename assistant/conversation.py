"""Talking to Jarvis from the dashboard, by voice or by typing."""

import random
import threading
import traceback

from groq import AuthenticationError

from assistant import demo
from assistant.audio.levels import MICROPHONE, SPEAKERS, SoundMeter
from assistant.audio.talk import capture, microphone
from assistant.audio.voice import Voice
from assistant.chat import Chat
from assistant.errors import ToolError
from assistant.morning import Line, compose, load_log

EXIT_COMMANDS = {"/exit", "/quit", "exit", "quit"}

# The line under the ring in each state, which the model puts in its own words.
STATUS_LINES = {
    "idle": ("that all systems are ready", "All systems ready"),
    "listening": ("that you are listening", "Listening"),
    "thinking": ("that you are thinking", "One moment"),
    "speaking": ("that you are speaking", "Speaking"),
}
STATUS_LENGTH = 34  # characters that fit under the ring
STATUS_VARIETY = 3  # wordings of each to collect before reusing them


def word_status_lines(ask):
    """Return each status line in Jarvis's own words.

    Groq allows few free requests a day, so earlier wordings are soon reused.
    """
    if demo.ACTIVE:  # it remembers no wordings, so every launch would cost a request
        return {name: plain for name, (_, plain) in STATUS_LINES.items()}
    earlier = load_log()["lines"]
    if all(len(earlier.get(name, [])) >= STATUS_VARIETY for name in STATUS_LINES):
        return {name: random.choice(earlier[name]) for name in STATUS_LINES}
    return compose(
        ask,
        "These lines are different: tiny status labels on your screen, not "
        "spoken. Each is two to five words, with no full stop.",
        {
            name: Line(f"Say {task}.", plain, max_length=STATUS_LENGTH, remember=True)
            for name, (task, plain) in STATUS_LINES.items()
        },
    )


class Interrupted(Exception):
    """The user stopped the reply while it was being written."""


class Conversation:
    """Runs one turn at a time and reports what happens as events.

    show is given each event as a dictionary and must return quickly.
    """

    def __init__(self, show, close):
        self._show = show
        self._close = close
        self._chat = None
        self._busy = threading.Lock()  # held for the whole of a turn
        self._interrupted = threading.Event()  # stops the current turn
        self._released = 0  # number of the last Talk press that was let go
        self._state_lock = threading.Lock()
        self._activity = None  # 'listening' or 'thinking' during a turn
        self._voice_state = "silent"
        self._meter = SoundMeter(self._show_sound)
        self._voice = Voice(on_change=self._voice_changed, on_notice=self._notice)

    def start(self):
        """Greet the user, then put the status lines in Jarvis's own words."""
        try:
            self._chat = Chat.from_settings()
        except ToolError as e:
            self._show({"type": "problem", "text": str(e)})
            self._show_state()
            return
        microphone.prepare()
        self._show({"type": "status", "lines": {
            name: plain for name, (_, plain) in STATUS_LINES.items()
        }})
        self._take_turn(self._greet)
        self._show({"type": "status", "lines": word_status_lines(self._chat.ask)})

    def send(self, message):
        """Answer a typed message. Return False if Jarvis is busy."""
        message = message.strip()
        if message.lower() in EXIT_COMMANDS:
            self._close()
            return True
        return self._take_turn(lambda: self._answer(message))

    def talk(self, press):
        """Listen until release() is called with the same number, then answer.

        Numbering the presses means a quick tap can't leave the microphone on,
        even if its release arrives first.
        """
        return self._take_turn(lambda: self._listen(press))

    def release(self, press):
        self._released = max(self._released, press)

    def interrupt(self):
        """Stop Jarvis speaking, and writing if he hasn't finished."""
        self._interrupted.set()
        self._voice.stop()

    def shut_down(self):
        self._released = float("inf")
        self._voice.stop()

    def _take_turn(self, action):
        if not self._chat or not self._busy.acquire(blocking=False):
            return False
        self._interrupted.clear()
        try:
            action()
        except Interrupted:
            pass
        except AuthenticationError:
            self._problem("Groq rejected the API key. Check GROQ_API_KEY in .env.")
        except Exception:  # the window must stay usable whatever happens
            traceback.print_exc()
            self._problem("Something went wrong. Please try again.")
        finally:
            self._show({"type": "end"})
            self._set_activity(None)
            self._busy.release()
        return True

    def _greet(self):
        self._set_activity("thinking")
        welcome = self._chat.greet()
        self._speak(lambda on_text: on_text(welcome))

    def _listen(self, press):
        self._voice.stop()
        text, problem = capture(
            self._chat.client,
            held=lambda: self._released < press,
            on_status=lambda status: self._set_activity(
                "listening" if status == "listening" else "thinking"
            ),
        )
        if problem:
            self._problem(problem)
        else:
            self._answer(text, spoken=True)

    def _answer(self, message, spoken=False):
        self._voice.stop()
        self._set_activity("thinking")
        if message.lower() == "/reset":
            self._show({"type": "clear"})
        else:
            self._show({"type": "user", "text": message})

        def reply(on_text):
            text, problem = self._chat.send(message, on_text, spoken)
            if problem:
                self._problem(problem)
                if text:
                    on_text(text)

        self._speak(reply)

    def _speak(self, write):
        """Show and speak what write passes on, as it arrives."""
        speech = self._voice.start()

        def on_text(piece):
            if self._interrupted.is_set():
                raise Interrupted
            self._show({"type": "text", "text": piece})
            speech.add(piece)

        try:
            write(on_text)
        finally:
            speech.end()

    def _problem(self, text):
        self._show({"type": "problem", "text": text})

    def _notice(self, notice):
        self._problem(notice.split(":")[0] + ".")

    def _voice_changed(self, state):
        with self._state_lock:
            self._voice_state = state
        self._show_state()

    def _set_activity(self, activity):
        with self._state_lock:
            self._activity = activity
        self._show_state()

    def _show_sound(self, bands):
        self._show({"type": "sound", "bands": bands})

    def _show_state(self):
        with self._state_lock:
            if self._voice_state == "speaking":  # perhaps while still writing
                state = "speaking"
            elif self._voice_state == "preparing":  # fetching the voice
                state = self._activity or "thinking"
            else:
                state = self._activity or "idle"
            self._meter.follow(
                {"speaking": SPEAKERS, "listening": MICROPHONE}.get(state)
            )
            self._show({
                "type": "state",
                "state": state if self._chat else "offline",
                "ready": self._chat is not None and self._activity is None,
                "interruptible": self._voice_state != "silent"
                or self._activity == "thinking",
            })
