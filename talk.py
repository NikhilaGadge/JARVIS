"""Reads what the user types, or records and transcribes push-to-talk speech.

Holding Space on an empty line records until it is released. Once anything else
is typed, the normal Windows line editor takes over and Space is just a space.
"""

import array
import ctypes
import io
import os
import sys
import tempfile
import time
import uuid
import wave
from ctypes import wintypes

import httpx
from groq import APIConnectionError, APIError, AuthenticationError

from voice import mci

WHISPER_MODEL = "whisper-large-v3-turbo"
LANGUAGE = "en"  # naming it is more reliable than detection for short clips
SAMPLE_RATE = 16000  # what Whisper uses internally
MIN_SECONDS = 0.4  # anything shorter is a stray tap
MAX_SECONDS = 120
SILENCE_PEAK = 100  # out of 32767; Whisper invents words when given silence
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


def record_while_held():
    """Record the microphone until Space is released. Return WAV data."""
    alias = f"jarvisrec{uuid.uuid4().hex}"
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-")
    os.close(fd)
    try:
        mci(f"open new type waveaudio alias {alias}")
        try:
            mci(
                f"set {alias} time format ms format tag pcm bitspersample 16 "
                f"channels 1 samplespersec {SAMPLE_RATE} "
                f"bytespersec {SAMPLE_RATE * 2} alignment 2"
            )
            mci(f"record {alias}")
            print("\rYou: [listening]", end="", flush=True)
            deadline = time.monotonic() + MAX_SECONDS
            while space_is_down() and time.monotonic() < deadline:
                time.sleep(POLL_SECONDS)
            mci(f"stop {alias}")
            mci(f'save {alias} "{path}"')
        finally:
            mci(f"close {alias}")
        with open(path, "rb") as f:
            return f.read()
    finally:
        os.remove(path)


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
        temperature=0,
        timeout=30,
    ).text.strip()


def listen(client):
    """Record and transcribe one message. Return '' if there wasn't one."""
    text, problem = "", None
    try:
        audio = record_while_held()
        problem = problem_with(audio)
        if not problem:
            print("\rYou: [transcribing]", end="", flush=True)
            text = transcribe(client, audio)
            problem = None if text else "I didn't catch that."
    except KeyboardInterrupt:
        problem = "Cancelled"
    except AuthenticationError:
        print()
        raise
    except (APIConnectionError, httpx.HTTPError):
        problem = "Could not reach Groq. Check your connection and try again."
    except APIError as e:
        problem = f"Groq error: {e.message}"
    except OSError as e:
        problem = f"Could not record. Check your microphone. {e}"
    # The spaces wipe the status, which can be longer than the text.
    print(f"\r{' ' * 20}\rYou: {text or f'[{problem}]'}")
    return text


def read_message(client, on_talk):
    """Return the next typed or spoken message.

    on_talk runs just before recording, so Jarvis can stop speaking first.
    """
    if not sys.stdin.isatty():
        return input("You: ").strip()
    while True:
        print("You: ", end="", flush=True)
        if wait_for_key() == "type":
            return input().strip()
        on_talk()
        text = listen(client)
        if text:
            return text
