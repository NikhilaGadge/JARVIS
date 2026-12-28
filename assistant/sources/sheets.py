"""Read-only access to the Job Search Tracker Google Sheet."""

import os
from pathlib import Path
from urllib.parse import quote

from assistant import demo
from assistant.errors import ToolError

SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
VALUES_URL = "https://sheets.googleapis.com/v4/spreadsheets/{}/values/{}"


def fetch_rows(tab, columns):
    """Return the rows of one tab, such as fetch_rows('Jobs', 'A:R')."""
    demo.forbid_real_data()
    key_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    sheet_id = os.getenv("JOB_SHEET_ID", "").strip()
    if not (key_file and sheet_id):
        raise ToolError("Google access for the job tracker isn't set up yet.")
    if not Path(key_file).is_file():
        raise ToolError("The Google key file for the job tracker is missing.")

    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    try:
        credentials = Credentials.from_service_account_file(key_file, scopes=[SCOPE])
        response = AuthorizedSession(credentials).get(
            VALUES_URL.format(sheet_id, quote(f"'{tab}'!{columns}", safe="")),
            timeout=15,
        )
    except ValueError:
        raise ToolError("The Google key file for the job tracker isn't valid.") from None
    except Exception:
        raise ToolError("Google Sheets could not be reached.") from None
    if response.status_code in (403, 404):
        raise ToolError(
            "Google refused access to the job tracker. Check that it is shared "
            "with the service account and that the Sheets API is on."
        )
    if response.status_code == 400:
        raise ToolError(f"The job tracker has no tab called {tab}.")
    if response.status_code != 200:
        raise ToolError(f"Google Sheets returned error {response.status_code}.")
    return response.json().get("values", [])
