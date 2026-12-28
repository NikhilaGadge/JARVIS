"""The latest value of three stock market indices, from Yahoo Finance.

Yahoo's chart feed is free and needs no key, but it is unofficial: values can
be delayed, and it could stop working one day.
"""

from concurrent.futures import ThreadPoolExecutor

import httpx

from errors import ToolError

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
HEADERS = {"User-Agent": "Mozilla/5.0"}  # it refuses requests without one
INDICES = {"S&P 500": "^GSPC", "DAX": "^GDAXI", "Nifty 50": "^NSEI"}

_latest = {}  # the last good reading of each index, for when Yahoo is down


def fetch_index(symbol):
    """Return an index's value, its change on the day and when that was."""
    response = httpx.get(
        CHART_URL.format(symbol),
        params={"range": "1d", "interval": "1d"},
        headers=HEADERS,
        timeout=10,
    )
    response.raise_for_status()
    details = response.json()["chart"]["result"][0]["meta"]
    return {
        "value": float(details["regularMarketPrice"]),
        "change_percent": float(details["regularMarketChangePercent"]),
        "timestamp": int(details["regularMarketTime"]),
    }


def get_markets():
    """Return each index in order. One that can't be read has its last values."""

    def read(name):
        try:
            _latest[name] = fetch_index(INDICES[name])
            return True
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
            return False

    with ThreadPoolExecutor() as pool:
        fresh = list(pool.map(read, INDICES))
    if not _latest:
        raise ToolError("The market data could not be reached.")
    result = {"indices": [{"name": name, **_latest.get(name, {})} for name in INDICES]}
    if not all(fresh):
        result["warning"] = "Some values could not be updated."
    return result
