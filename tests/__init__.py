"""Tests for Jarvis. All names and data in them are invented.

Blank settings are put in place before anything is imported, so a real .env is
never used: load_dotenv doesn't replace variables that already exist.
"""

import os

for _name in (
    "GROQ_API_KEY", "ICLOUD_USERNAME", "ICLOUD_APP_PASSWORD",
    "GOOGLE_SERVICE_ACCOUNT_FILE", "JOB_SHEET_ID",
    "JARVIS_USER_NAME", "JARVIS_NICKNAME", "JARVIS_CITY",
):
    os.environ[_name] = ""
