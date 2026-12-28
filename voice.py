"""Text-to-speech using Microsoft's online neural voices, via edge-tts.

Falls back to a voice built into Windows when the online one can't be reached.
"""

import asyncio
import contextlib
import ctypes
import os
import queue
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path

import comtypes
import comtypes.client
import edge_tts

VOICE = "en-GB-RyanNeural"
ONLINE_TIMEOUT = 8  # seconds to wait for one sentence before going offline
FETCHERS = 2  # sentences fetched at once, to stay ahead of the one playing

PAUSE = 0.25  # seconds kept after a sentence; the files end in a long silence
TICKS_PER_SECOND = 10_000_000  # the unit edge-tts gives times in
MIN_SENTENCE = 12  # characters; anything shorter joins the next sentence
SENTENCE_END = re.compile(r"""[.!?…]+["'”’)]*\s+|\n+""")
# Full stops that don't end a sentence, such as in 'Dr. Who', '5 a.m. sharp'.
ABBREVIATION = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Prof|St|No|vs|etc|approx|\w(?:\.\w)*|\d+)\.$", re.IGNORECASE
)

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


async def fetch_audio(text, wanted):
    """Return spoken text as MP3 data, and the second at which its last word ends.

    Gives up early once wanted() is false.
    """
    audio, end = bytearray(), 0
    speech = edge_tts.Communicate(text, VOICE, boundary="WordBoundary")
    async with contextlib.aclosing(speech.stream()) as stream:
        async for chunk in stream:
            if not wanted():
                break
            if chunk["type"] == "audio":
                audio += chunk["data"]
            else:
                end = (chunk["offset"] + chunk["duration"]) / TICKS_PER_SECOND
    return bytes(audio), end


def mci(command):
    """Send a command to the Windows media player interface."""
    result = ctypes.create_unicode_buffer(256)
    error = ctypes.windll.winmm.mciSendStringW(command, result, 256, None)
    if error:
        raise OSError(f"Windows audio error {error}")
    return result.value


def play_mp3(audio, end, cancelled, on_start):
    """Play MP3 data up to a given second, or until cancelled."""
    alias = f"jarvis{uuid.uuid4().hex}"
    fd, path = tempfile.mkstemp(suffix=".mp3", prefix="jarvis-")
    try:
        with open(fd, "wb") as f:
            f.write(audio)
        mci(f'open "{path}" type mpegvideo alias {alias}')
        try:
            mci(f"set {alias} time format milliseconds")
            length = int(mci(f"status {alias} length"))
            stop_at = min(round((end + PAUSE) * 1000), length) if end else length
            mci(f"play {alias} to {stop_at}")
            on_start()
            while (
                not cancelled.wait(0.02) and mci(f"status {alias} mode") == "playing"
            ):
                pass
        finally:
            mci(f"close {alias}")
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


def speak_offline(text, cancelled, on_start):
    engine = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
    token = find_offline_voice()
    if token is not None:
        engine.Voice = token
    engine.Speak(text, ASYNC | NOT_XML)
    on_start()
    while not engine.WaitUntilDone(50):
        if cancelled.is_set():
            engine.Speak("", ASYNC | PURGE)
            return


def split_sentences(text):
    """Return the complete sentences in text, and the unfinished rest."""
    sentences, start = [], 0
    for match in SENTENCE_END.finditer(text):
        sentence = text[start : match.end()].strip()
        if len(sentence) >= MIN_SENTENCE and not ABBREVIATION.search(sentence):
            sentences.append(sentence)
            start = match.end()
    return sentences, text[start:]


class Clip:
    """One sentence and, once it has been fetched, its audio."""

    def __init__(self, text):
        self.text = text
        self.audio = None
        self.end = 0  # when the last word ends, in seconds
        self.problem = None
        self.ready = threading.Event()


class Speech:
    """One reply, spoken a sentence at a time while it is still being written.

    Sentences are fetched ahead of the one being played. If one can't be
    fetched, the rest of the reply is spoken by the offline voice.
    """

    def __init__(self, on_change, on_notice):
        self._on_change = on_change
        self._on_notice = on_notice
        self._lock = threading.Lock()  # keeps changes in order
        self._state = "silent"
        self._cancelled = threading.Event()
        self._offline = False
        self._rest = ""  # text that isn't a whole sentence yet
        self._to_fetch = queue.Queue()
        self._to_play = queue.Queue()
        self._player = threading.Thread(target=self._play_all, daemon=True)
        self._player.start()
        for _ in range(FETCHERS):
            threading.Thread(target=self._fetch_all, daemon=True).start()

    def add(self, text):
        """Add the next piece of the reply, however short."""
        sentences, self._rest = split_sentences(self._rest + text)
        for sentence in sentences:
            self._queue(sentence)

    def end(self):
        """Say that the reply is complete."""
        self._queue(self._rest.strip())
        self._rest = ""
        self._to_play.put(None)
        for _ in range(FETCHERS):
            self._to_fetch.put(None)

    def stop(self):
        with self._lock:
            self._cancelled.set()
            self._report("silent")
        # Wakes any thread that is waiting for more.
        self._to_play.put(None)
        for _ in range(FETCHERS):
            self._to_fetch.put(None)

    def is_playing(self):
        return self._player.is_alive()

    def join(self, timeout):
        self._player.join(timeout)

    def _queue(self, sentence):
        if self._cancelled.is_set() or not re.search(r"\w", sentence):
            return
        self._changed("preparing", only_from="silent")
        clip = Clip(sentence)
        self._to_play.put(clip)
        self._to_fetch.put(clip)

    def _report(self, state):
        if state != self._state:
            self._state = state
            self._on_change(state)

    def _changed(self, state, only_from=None):
        """Report a change, unless this speech has already been stopped."""
        with self._lock:
            if not self._cancelled.is_set() and only_from in (None, self._state):
                self._report(state)

    def _wanted(self):
        return not (self._cancelled.is_set() or self._offline)

    def _fetch_all(self):
        while (clip := self._to_fetch.get()) and self._wanted():
            try:
                clip.audio, clip.end = asyncio.run(
                    asyncio.wait_for(
                        fetch_audio(clip.text, self._wanted), ONLINE_TIMEOUT
                    )
                )
            except Exception as e:  # any failure should mean "use the backup"
                clip.problem = e
            clip.ready.set()

    def _play_all(self):
        while (clip := self._to_play.get()) and not self._cancelled.is_set():
            try:
                self._play(clip)
            except Exception as e:
                self._on_notice(
                    f"Speech is unavailable, continuing with text only: {e!r}"
                )
                break
            if self._to_play.empty():
                self._changed("preparing")  # quiet until more is written
        self._changed("silent")

    def _play(self, clip):
        def on_start():
            self._changed("speaking")

        if not self._offline:
            deadline = time.monotonic() + ONLINE_TIMEOUT
            while not clip.ready.wait(0.02) and time.monotonic() < deadline:
                if self._cancelled.is_set():
                    return
            try:
                if not clip.audio:
                    raise clip.problem or TimeoutError()
                play_mp3(clip.audio, clip.end, self._cancelled, on_start)
                return
            except Exception as e:
                if self._cancelled.is_set():
                    return
                self._offline = True
                self._on_notice(
                    f"Online voice unavailable, using the offline one: {e!r}"
                )
        comtypes.CoInitialize()
        try:
            speak_offline(clip.text, self._cancelled, on_start)
        finally:
            comtypes.CoUninitialize()


class Voice:
    """Speaks in the background so the chat never has to wait.

    on_change is told 'preparing', 'speaking' or 'silent' as that changes. It
    must return quickly. on_notice is given any problem straight away; without
    it, problems are printed when that won't disturb what the user is typing.
    """

    def __init__(self, on_change=lambda state: None, on_notice=None):
        self._on_change = on_change
        self._on_notice = on_notice
        self._speech = None
        self._notices = queue.Queue()  # to print at the next safe moment
        self._reported = set()
        # Quitting mid-sentence can leave an audio file behind; clear old ones.
        for old in Path(tempfile.gettempdir()).glob("jarvis-*.*"):
            try:
                old.unlink()
            except OSError:
                pass  # in use by another running Jarvis

    def start(self):
        """Begin a reply, replacing anything still being spoken.

        Add its text to the Speech this returns as it is written, then end it.
        """
        self.stop()
        self._speech = Speech(self._on_change, self._notice)
        return self._speech

    def say(self, text):
        """Speak something that is already complete."""
        speech = self.start()
        speech.add(text)
        speech.end()

    def stop(self):
        if self._speech:
            self._speech.stop()
        self._print_notices()

    def wait(self):
        """Block until speech finishes. Ctrl+C cuts it short."""
        try:
            while self._speech and self._speech.is_playing():
                self._speech.join(0.1)
        except KeyboardInterrupt:
            self._speech.stop()
            self._speech.join(1)
        self._print_notices()

    def _notice(self, notice):
        """Pass on a problem, once per kind."""
        kind = notice.split(":")[0]
        if kind not in self._reported:
            self._reported.add(kind)
            (self._on_notice or self._notices.put)(notice)

    def _print_notices(self):
        # Left to the main thread, so a notice never lands in the middle of
        # what the user is typing.
        while not self._notices.empty():
            print(f"[{self._notices.get()}]\n")
