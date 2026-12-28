"""Personal settings, read from .env when Jarvis starts."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))


def setting(name, default=""):
    """Return a setting, using the default when it is missing or blank."""
    return os.getenv(name, "").strip() or default


USER_NAME = setting("JARVIS_USER_NAME")
NICKNAME = setting("JARVIS_NICKNAME", USER_NAME)  # what Jarvis calls the user
DEFAULT_CITY = setting("JARVIS_CITY", "London")
