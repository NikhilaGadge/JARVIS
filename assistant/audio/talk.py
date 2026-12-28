"""Reads what the user types, or records and transcribes push-to-talk speech.

Holding Space on an empty line records until it is released. Once anything else
is typed, the normal Windows line editor takes over and Space is just a space.
"""

import array
import contextlib
import ctypes
import io
import os
import queue
import sys
import tempfile
import threading
import time
import uuid
import wave
from concurrent.futures import Future
from ctypes import wintypes

import httpx
from groq import APIConnectionError, APIError, AuthenticationError

from assistant.audio.voice import mci

WHISPER_MODEL = "whisper-large-v3"
LANGUAGE = "en"  # naming it is more reliable than detection for short clips
# Words the user says often, written as speech, which makes Whisper expect them.
VOCABULARY = (
    "Jarvis, read my morning brief. Yes, do it now. Now, please. Not now, later. "
    "What's on my to-do list? Give me the job update."
)
SAMPLE_RATE = 16000  # what Whisper uses internally
TAIL_SECONDS = 0.25  # recorded after letting go, so the last word is whole
MIN_SECONDS = 0.4 + TAIL_SECONDS  # anything shorter is a stray tap
MAX_SECONDS = 120
SILENCE_PEAK = 100  # out of 32767; Whisper invents words when given silence
REOPEN_SECONDS = 60  # how often the waiting microphone is refreshed
POLL_SECONDS = 0.02

STD_INPUT_HANDLE = -10
KEY_EVENT = 1
VK_SPACE, VK_ALT = 0x20, 0x12
# Shift, Ctrl, Alt, Caps Lock, Windows keys, Num Lock and Scroll Lock.
MODIFIERS = {0x10, 0x11, VK_ALT, 0x14, 0x5B, 0x5C, 0x90, 0x91}


class KeyEvent(ctypes.Structure):
    _fields_ = [
        ("down", wintypes.BOOL),
        ("repeat", wintypes.WORD),
        ("key", wintypes.WORD),
        ("scan", wintypes.WORD),
        ("char", wintypes.WCHAR),
        ("state", wintypes.DWORD),
    ]


class InputRecord(ctypes.Structure):
    _fields_ = [("type", wintypes.WORD), ("event", KeyEvent)]


kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetStdHandle.restype = wintypes.HANDLE
for _function in (kernel32.PeekConsoleInputW, kernel32.ReadConsoleInputW):
    _function.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(InputRecord),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]


def space_is_down():
    return bool(ctypes.windll.user32.GetAsyncKeyState(VK_SPACE) & 0x8000)


def wait_for_key():
    """Return 'talk' once Space is held, or 'type' once a line is started.

    The first typed key is left in the queue for input() to pick up.
    """
    handle = kernel32.GetStdHandle(STD_INPUT_HANDLE)
    record, count = InputRecord(), wintypes.DWORD()
    while True:
        if not kernel32.PeekConsoleInputW(handle, record, 1, count):
            return "type"  # not a real console, so only typing can work
        if not count.value:
            time.sleep(POLL_SECONDS)
            continue
        event = record.event
        is_space = False
        if record.type == KEY_EVENT:
            is_space = event.down and event.char == " "
            starts_line = event.down and event.key not in MODIFIERS
            # Alt+number codes deliver their character when Alt is released.
            alt_code = not event.down and event.key == VK_ALT and event.char != "\0"
            if (starts_line and not is_space) or alt_code:
                return "type"
        kernel32.ReadConsoleInputW(handle, record, 1, count)
        if is_space and space_is_down():
            return "talk"


class Microphone:
    """A microphone kept ready, so the first word isn't cut off.

    Opening one can take over half a second, so that is done ahead of time.
    Windows doesn't switch it on until recording starts. The Windows recorder
    only answers to the thread that opened it, so one thread does all the work.
    """

    def __init__(self):
        self._requests = queue.Queue()
        self._thread = None

    def prepare(self):
        if not self._thread:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def record_while(self, held, on_start):
        """Record for as long as held() is true. Return WAV data."""
        self.prepare()
        cancelled = threading.Event()
        result = Future()
        self._requests.put((lambda: held() and not cancelled.is_set(), on_start, result))
        try:
            while not result.done():
                time.sleep(POLL_SECONDS)  # lets Ctrl+C through
        except KeyboardInterrupt:
            cancelled.set()
            raise
        return result.result()

    def _run(self):
        while True:
            try:
                alias = self._open()
            except OSError:
                alias = None  # reported if it still fails when needed
            try:
                request = self._requests.get(timeout=REOPEN_SECONDS)
            except queue.Empty:
                self._close(alias)  # another microphone may be plugged in now
                continue
            held, on_start, result = request
            try:
                try:
                    if not alias:
                        raise OSError("not ready")
                    mci(f"record {alias}")
                except OSError:  # unplugged, or the laptop has been asleep
                    self._close(alias)
                    alias = self._open()
                    mci(f"record {alias}")
                on_start()
                result.set_result(self._record(alias, held))
            except Exception as e:
                result.set_exception(e)
            finally:
                self._close(alias)

    def _open(self):
        alias = f"jarvisrec{uuid.uuid4().hex}"
        mci(f"open new type waveaudio alias {alias}")
        try:
            mci(
                f"set {alias} time format ms format tag pcm bitspersample 16 "
                f"channels 1 samplespersec {SAMPLE_RATE} "
                f"bytespersec {SAMPLE_RATE * 2} alignment 2"
            )
            mci(f"cue {alias} input")
        except OSError:
            self._close(alias)
            raise
        return alias

    def _close(self, alias):
        if alias:
            with contextlib.suppress(OSError):
                mci(f"close {alias}")

    def _record(self, alias, held):
        deadline = time.monotonic() + MAX_SECONDS
        while held() and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        time.sleep(TAIL_SECONDS)
        mci(f"stop {alias}")
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-")
        os.close(fd)
        try:
            mci(f'save {alias} "{path}"')
            self._close(alias)  # Windows holds on to the file until then
            with open(path, "rb") as f:
                return f.read()
        finally:
            os.remove(path)


microphone = Microphone()


def problem_with(audio):
    """Return why a recording isn't worth transcribing, or None if it is."""
    with wave.open(io.BytesIO(audio)) as recording:
        seconds = recording.getnframes() / recording.getframerate()
        samples = array.array("h", recording.readframes(recording.getnframes()))
    if seconds < MIN_SECONDS:
        return "Hold Space while you speak, then let go."
    if max(max(samples), -min(samples)) < SILENCE_PEAK:
        return "I couldn't hear anything. Check your microphone."
    return None


def transcribe(client, audio):
    return client.audio.transcriptions.create(
        file=("speech.wav", audio),
        model=WHISPER_MODEL,
        language=LANGUAGE,
        prompt=VOCABULARY,
        temperature=0,
        timeout=30,
    ).text.strip()


def capture(client, held, on_status):
    """Record and transcribe one message. Return (text, problem).

    on_status is told when Jarvis is 'listening' and then 'transcribing'.
    """
    text = ""
    try:
        audio = microphone.record_while(
            held, on_start=lambda: on_status("listening")
        )
        problem = problem_with(audio)
        if not problem:
            on_status("transcribing")
            text = transcribe(client, audio)
            problem = None if text else "I didn't catch that."
    except AuthenticationError:
        raise
    except (APIConnectionError, httpx.HTTPError):
        problem = "Could not reach Groq. Check your connection and try again."
    except APIError as e:
        problem = f"Groq error: {e.message}"
    except OSError as e:
        problem = f"Could not record. Check your microphone. {e}"
    return text, problem


def listen(client):
    """Take one message while Space is held. Return '' if there wasn't one."""
    try:
        text, problem = capture(
            client,
            held=space_is_down,
            on_status=lambda status: print(f"\rYou: [{status}]", end="", flush=True),
        )
    except KeyboardInterrupt:
        text, problem = "", "Cancelled"
    except AuthenticationError:
        print()
        raise
    # The spaces wipe the status, which can be longer than the text.
    print(f"\r{' ' * 20}\rYou: {text or f'[{problem}]'}")
    return text


def read_message(client, on_talk):
    """Return the next message, and whether it was spoken.

    on_talk runs just before recording, so Jarvis can stop speaking first.
    """
    if not sys.stdin.isatty():
        return input("You: ").strip(), False
    while True:
        print("You: ", end="", flush=True)
        if wait_for_key() == "type":
            return input().strip(), False
        on_talk()
        text = listen(client)
        if text:
            return text, True
