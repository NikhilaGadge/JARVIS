"""How loud the low, middle and high sounds are, for the dashboard's ring.

This listens to what Windows is already playing or recording through a stream
of its own, so it can't delay or change the speech.
"""

import array
import cmath
import ctypes
import math
import threading
from ctypes import wintypes

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT

INTERVAL = 0.033  # seconds between readings
SAMPLE_RATE = 16000
WINDOW = 256  # samples analysed each time, about a sixtieth of a second
HANN = [0.5 - 0.5 * math.cos(2 * math.pi * i / WINDOW) for i in range(WINDOW)]
TWIDDLES = [cmath.exp(-2j * math.pi * i / WINDOW) for i in range(WINDOW // 2)]
# Each band's part of the spectrum, in steps of 62.5 Hz: up to about 310 Hz,
# 1,800 Hz and 7,500 Hz.
BANDS = {"low": slice(1, 5), "mid": slice(5, 29), "high": slice(29, 121)}

SPEAKERS, MICROPHONE = 0, 1
# Loudness is judged against the loudest sound of late, so that a quiet
# microphone or a low volume moves the ring as well. All in decibels.
RANGE = 26  # below the loudest, a sound no longer counts
START, LOWEST = -32, -46  # where the loudest starts, and may sink to
FADE = 0.05  # how far it sinks with each reading
BOOST = {"low": 0, "mid": 0, "high": 6}  # high sounds carry less energy

DEVICE_ENUMERATOR = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
ROLE = 0  # the default device for ordinary sound
LOOPBACK = 0x00020000  # records what the speakers play
CONVERT = 0x80000000 | 0x08000000  # Windows supplies the format asked for
BUFFER = 2_000_000  # 0.2 seconds, in units of 100 nanoseconds


class WaveFormat(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", wintypes.WORD),
        ("channels", wintypes.WORD),
        ("rate", wintypes.DWORD),
        ("bytes_per_second", wintypes.DWORD),
        ("block", wintypes.WORD),
        ("bits", wintypes.WORD),
        ("extra", wintypes.WORD),
    ]


def unused(name):
    """Stand in for a method that isn't called, to keep the others in order."""
    return COMMETHOD([], HRESULT, name)


class IAudioCaptureClient(comtypes.IUnknown):
    _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "GetBuffer",
            (["out"], ctypes.POINTER(ctypes.c_void_p), "data"),
            (["out"], ctypes.POINTER(wintypes.DWORD), "frames"),
            (["out"], ctypes.POINTER(wintypes.DWORD), "flags"),
            (["in"], ctypes.c_void_p, "position"),
            (["in"], ctypes.c_void_p, "time"),
        ),
        COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], wintypes.DWORD, "frames")),
        COMMETHOD(
            [], HRESULT, "GetNextPacketSize",
            (["out"], ctypes.POINTER(wintypes.DWORD), "frames"),
        ),
    ]


class IAudioClient(comtypes.IUnknown):
    _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "Initialize",
            (["in"], wintypes.DWORD, "mode"),
            (["in"], wintypes.DWORD, "flags"),
            (["in"], ctypes.c_longlong, "buffer"),
            (["in"], ctypes.c_longlong, "period"),
            (["in"], ctypes.POINTER(WaveFormat), "format"),
            (["in"], ctypes.c_void_p, "session"),
        ),
        *map(unused, (
            "GetBufferSize", "GetStreamLatency", "GetCurrentPadding",
            "IsFormatSupported", "GetMixFormat", "GetDevicePeriod",
        )),
        COMMETHOD([], HRESULT, "Start"),
        COMMETHOD([], HRESULT, "Stop"),
        *map(unused, ("Reset", "SetEventHandle")),
        COMMETHOD(
            [], HRESULT, "GetService",
            (["in"], ctypes.POINTER(GUID), "iid"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IAudioCaptureClient)), "service"),
        ),
    ]


class IMMDevice(comtypes.IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD(
            [], HRESULT, "Activate",
            (["in"], ctypes.POINTER(GUID), "iid"),
            (["in"], wintypes.DWORD, "context"),
            (["in"], ctypes.c_void_p, "parameters"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IAudioClient)), "client"),
        ),
    ]


class IMMDeviceEnumerator(comtypes.IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        unused("EnumAudioEndpoints"),
        COMMETHOD(
            [], HRESULT, "GetDefaultAudioEndpoint",
            (["in"], wintypes.DWORD, "flow"),
            (["in"], wintypes.DWORD, "role"),
            (["out"], ctypes.POINTER(ctypes.POINTER(IMMDevice)), "device"),
        ),
    ]


class Tap:
    """A read-only copy of the sound on the default microphone or speakers."""

    def __init__(self, flow):
        devices = comtypes.CoCreateInstance(DEVICE_ENUMERATOR, IMMDeviceEnumerator)
        device = devices.GetDefaultAudioEndpoint(flow, ROLE)
        self._client = device.Activate(IAudioClient._iid_, comtypes.CLSCTX_ALL, None)
        self._client.Initialize(
            0,  # shared with other programs
            CONVERT | (LOOPBACK if flow == SPEAKERS else 0),
            BUFFER,
            0,
            WaveFormat(1, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16, 0),
            None,
        )
        self._capture = self._client.GetService(IAudioCaptureClient._iid_)
        self._client.Start()

    def read(self):
        """Return the samples that have arrived since the last call."""
        samples = array.array("h")
        while self._capture.GetNextPacketSize():
            data, frames, _ = self._capture.GetBuffer(None, None)
            samples.frombytes(ctypes.string_at(data, frames * 2))
            self._capture.ReleaseBuffer(frames)
        return samples

    def close(self):
        self._client.Stop()


def spectrum(values, step=1):
    """Return the Fourier transform of a list whose length is a power of two."""
    if len(values) == 1:
        return values
    even, odd = spectrum(values[::2], step * 2), spectrum(values[1::2], step * 2)
    turned = [TWIDDLES[i * step] * value for i, value in enumerate(odd)]
    return [a + b for a, b in zip(even, turned)] + [a - b for a, b in zip(even, turned)]


def band_decibels(samples):
    """Return the strength of each band in the latest samples, or None if silent."""
    latest = samples[-WINDOW:]
    if len(latest) < WINDOW or not any(latest):
        return None
    transformed = spectrum([s / 32768 * w for s, w in zip(latest, HANN)])
    return {
        name: BOOST[name]
        + 10 * math.log10(
            sum(abs(value) ** 2 for value in transformed[band]) * 16 / WINDOW**2 + 1e-12
        )
        for name, band in BANDS.items()
    }


class Scale:
    """Turns the bands of one device into levels from 0 to 1."""

    def __init__(self):
        self._loudest = START

    def levels(self, samples):
        decibels = band_decibels(samples)
        if not decibels:
            return dict.fromkeys(BANDS, 0.0)
        self._loudest = max(self._loudest - FADE, LOWEST, *decibels.values())
        return {
            name: round(max(0.0, 1 + (value - self._loudest) / RANGE), 2)
            for name, value in decibels.items()
        }


class SoundMeter:
    """Reports the bands of whichever device is being followed.

    If Windows can't provide the sound, nothing is reported and the ring makes
    up its own movement.
    """

    def __init__(self, on_sound):
        self._on_sound = on_sound
        self._flow = None
        self._scales = {SPEAKERS: Scale(), MICROPHONE: Scale()}
        self._changed = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def follow(self, flow):
        """Follow SPEAKERS, MICROPHONE or, with None, neither."""
        if flow != self._flow:
            self._flow = flow
            self._changed.set()

    def _run(self):
        comtypes.CoInitialize()
        while True:
            self._changed.wait()
            self._changed.clear()
            flow = self._flow
            if flow is None:
                continue
            try:
                tap = Tap(flow)  # each time, as the device may have changed
                try:
                    while not self._changed.wait(INTERVAL):
                        self._on_sound(self._scales[flow].levels(tap.read()))
                finally:
                    tap.close()
            except (OSError, comtypes.COMError):
                pass
