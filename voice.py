"""Text-to-speech using Microsoft's online neural voices, via edge-tts.

Falls back to a voice built into Windows when the online one can't be reached.
"""

import asyncio
import contextlib
import ctypes
import os
import tempfile
import threading
import uuid
from pathlib import Path

import comtypes
import comtypes.client
import edge_tts

VOICE = "en-GB-RyanNeural"
ONLINE_TIMEOUT = 20  # seconds allowed to fetch the audio for one reply

# Offline fallback. Modern Windows voices such as George live in the OneCore
# list, which ordinary speech programs don't search by default.
OFFLINE_VOICE_LISTS = (
    r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices",
    r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices",
)
# Best match first: British male, then any British voice, then any male voice.
OFFLINE_PREFERENCES = (
    "Name=Microsoft George",
    "Language=809;Gender=Male",
    "Language=809",
    "Language=409;Gender=Male",
)
ASYNC, PURGE, NOT_XML = 1, 2, 16


async def fetch_audio(text, path, cancelled):
    """Save spoken text as an MP3, giving up early if cancelled."""
    stream = edge_tts.Communicate(text, VOICE).stream()
    async with contextlib.aclosing(stream):
        with open(path, "wb") as f:
            async for chunk in stream:
                if cancelled.is_set():
                    return
                if chunk["type"] == "audio":
                    f.write(chunk["data"])


def mci(command):
    """Send a command to the Windows media player interface."""
    result = ctypes.create_unicode_buffer(256)
    error = ctypes.windll.winmm.mciSendStringW(command, result, 256, None)
    if error:
        raise OSError(f"Windows audio error {error}")
    return result.value


def play_mp3(path, cancelled):
    """Play an MP3, returning when it ends or is cancelled."""
    alias = f"jarvis{uuid.uuid4().hex}"
    mci(f'open "{path}" type mpegvideo alias {alias}')
    try:
        mci(f"play {alias}")
        while not cancelled.wait(0.05) and mci(f"status {alias} mode") == "playing":
            pass
    finally:
        mci(f"close {alias}")


def speak_online(text, cancelled):
    fd, path = tempfile.mkstemp(suffix=".mp3", prefix="jarvis-")
    os.close(fd)
    try:
        asyncio.run(
            asyncio.wait_for(fetch_audio(text, path, cancelled), ONLINE_TIMEOUT)
        )
        if not cancelled.is_set():
            play_mp3(path, cancelled)
    finally:
        os.remove(path)


def find_offline_voice():
    """Return the best installed voice, or None to use the Windows default."""
    for wanted in OFFLINE_PREFERENCES:
        for path in OFFLINE_VOICE_LISTS:
            try:
                category = comtypes.client.CreateObject(
                    "SAPI.SpObjectTokenCategory", dynamic=True
                )
                category.SetId(path, False)
                tokens = category.EnumerateTokens(wanted, "")
                if tokens.Count:
                    return tokens.Item(0)
            except OSError:
                continue
    return None


def speak_offline(text, cancelled):
    engine = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
    token = find_offline_voice()
    if token is not None:
        engine.Voice = token
    engine.Speak(text, ASYNC | NOT_XML)
    while not engine.WaitUntilDone(50):
        if cancelled.is_set():
            engine.Speak("", ASYNC | PURGE)
            return


class Voice:
    """Speaks in the background so the chat never has to wait."""

    def __init__(self):
        self._cancelled = threading.Event()
        self._thread = None
        self._notice = None  # problem to report at the next safe moment
        self._reported = set()
        # Quitting mid-sentence can leave an audio file behind; clear old ones.
        for old in Path(tempfile.gettempdir()).glob("jarvis-*.mp3"):
            try:
                old.unlink()
            except OSError:
                pass  # in use by another running Jarvis

    def say(self, text):
        """Start speaking, replacing anything still being spoken."""
        self.stop()
        self._cancelled = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(text, self._cancelled), daemon=True
        )
        self._thread.start()

    def stop(self):
        self._cancelled.set()
        self._show_notice()

    def wait(self):
        """Block until speech finishes. Ctrl+C cuts it short."""
        try:
            while self._thread and self._thread.is_alive():
                self._thread.join(0.1)
        except KeyboardInterrupt:
            self._cancelled.set()
            self._thread.join(1)
        self._show_notice()

    def _run(self, text, cancelled):
        try:
            speak_online(text, cancelled)
            return
        except Exception as e:  # any failure here should mean "use the backup"
            if cancelled.is_set():
                return
            self._notice = f"Online voice unavailable, using the offline one: {e!r}"
        comtypes.CoInitialize()
        try:
            speak_offline(text, cancelled)
        except Exception as e:
            self._notice = f"Speech is unavailable, continuing with text only: {e!r}"
        finally:
            comtypes.CoUninitialize()

    def _show_notice(self):
        # Printed from the main thread, once per problem, so it never lands in
        # the middle of what the user is typing.
        notice, self._notice = self._notice, None
        kind = notice and notice.split(":")[0]
        if notice and kind not in self._reported:
            self._reported.add(kind)
            print(f"[{notice}]\n")
