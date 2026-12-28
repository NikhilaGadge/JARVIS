"""The parts of the dashboard that belong to Windows: title bar, icon, shortcut."""

import ctypes
import logging
import shutil
import sys
from ctypes import wintypes
from pathlib import Path

from assistant import MAIN_FOLDER, demo

# The demo has a name of its own, so opening it never brings up the real Jarvis.
TITLE = "Jarvis Demo" if demo.ACTIVE else "Jarvis"
APP = "JarvisDemo" if demo.ACTIVE else "JarvisDashboard"
LOG_FILE = MAIN_FOLDER / (".demo.log" if demo.ACTIVE else ".dashboard.log")
ICON = Path(__file__).with_name("hud") / "jarvis.ico"

DARK_MODE, BORDER_COLOUR, CAPTION_COLOUR, TEXT_COLOUR = 20, 34, 35, 36
ALREADY_EXISTS = 183
RESTORE = 9
ERROR_ICON = 0x10

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32")
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]


def already_open():
    """Bring the dashboard to the front if it is open, and say whether it was."""
    kernel32.CreateMutexW(None, False, APP)  # kept until Jarvis exits
    if ctypes.get_last_error() != ALREADY_EXISTS:
        return False
    window = user32.FindWindowW(None, TITLE)
    if window:
        if user32.IsIconic(window):
            user32.ShowWindow(window, RESTORE)
        user32.SetForegroundWindow(window)
    return True


def be_an_app():
    """Give Jarvis his own place on the taskbar, instead of Python's."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
        ctypes.c_wchar_p("Jarvis.Demo" if demo.ACTIVE else "Jarvis.Dashboard")
    )


def colour_title_bar(handle):
    """Match the title bar to the page. Windows 10 only manages plain dark."""
    for attribute, value in (
        (DARK_MODE, 1),
        (CAPTION_COLOUR, 0x100A00),  # blue, green, red
        (TEXT_COLOUR, 0xFFD45F),
        (BORDER_COLOUR, 0x5C4612),
    ):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(handle), attribute, ctypes.byref(ctypes.c_int(value)), 4
        )


def keep_log():
    """Write messages to a file, as there is no console to show them."""
    sys.stdout = sys.stderr = open(LOG_FILE, "w", encoding="utf-8", buffering=1)
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")


def show_error(text):
    user32.MessageBoxW(None, text, TITLE, ERROR_ICON)


def create_shortcut():
    """Put an icon on the desktop that opens the dashboard without a console."""
    from comtypes.client import CreateObject

    shell = CreateObject("WScript.Shell", dynamic=True)
    path = Path(shell.SpecialFolders("Desktop"), f"{TITLE}.lnk")
    shortcut = shell.CreateShortcut(str(path))
    # uvw, which comes with uv, hides the console. pythonw doesn't in some versions.
    shortcut.TargetPath = shutil.which("uvw")
    shortcut.Arguments = (
        f'run --quiet --no-project --python "{sys.executable}" "{MAIN_FOLDER / "jarvis.py"}"'
    )
    if demo.ACTIVE:
        shortcut.Arguments += " --hud --demo"
    shortcut.WorkingDirectory = str(MAIN_FOLDER)
    shortcut.IconLocation = str(ICON)
    shortcut.Description = f"Open {TITLE}"
    shortcut.Save()
    return path
