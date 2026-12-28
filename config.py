"""Personal settings, read from .env when Jarvis starts."""

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

import demo

ENV_FILE = Path(__file__).with_name(".env")
PERSONAL = (
    "JARVIS_USER_NAME", "JARVIS_NICKNAME", "JARVIS_CITY", "ICLOUD_USERNAME",
    "ICLOUD_APP_PASSWORD", "GOOGLE_SERVICE_ACCOUNT_FILE", "JOB_SHEET_ID",
)

if demo.ACTIVE:  # only the Groq settings are kept
    for _name in PERSONAL:
        os.environ.pop(_name, None)
    _settings = dotenv_values(ENV_FILE)
    for _name in ("GROQ_API_KEY", "GROQ_MODEL"):
        if _settings.get(_name):
            os.environ.setdefault(_name, _settings[_name])
    del _settings
else:
    load_dotenv(ENV_FILE)


def setting(name, default=""):
    """Return a setting, using the default when it is missing or blank."""
    return os.getenv(name, "").strip() or default


USER_NAME = setting("JARVIS_USER_NAME")
NICKNAME = setting("JARVIS_NICKNAME", USER_NAME)  # what Jarvis calls the user
DEFAULT_CITY = setting("JARVIS_CITY", "London")
if demo.ACTIVE:
    USER_NAME = NICKNAME = demo.load()["name"]
    DEFAULT_CITY = demo.load()["city"]
