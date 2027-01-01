"""Stock market indices and share prices, from Yahoo Finance.

Yahoo's feeds are free and need no key, but they are unofficial: values can be
delayed, and they could stop working one day.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import httpx

from assistant.errors import ToolError

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
HEADERS = {"User-Agent": "Mozilla/5.0"}  # it refuses requests without one
INDICES = {"S&P 500": "^GSPC", "DAX": "^GDAXI", "Nifty 50": "^NSEI"}

# Many companies are listed in several places. These come first, if the name fits.
HOME_EXCHANGES = {"XETRA", "NSE"}
# American companies are listed there too, but trade mostly in New York.
AMERICAN = re.compile(r"\b(?:Inc|Corp|Corporation)\b", re.IGNORECASE)
LEGAL_WORDS = {
    "ag", "aktiengesellschaft", "co", "company", "corp", "corporation", "inc",
    "incorporated", "kgaa", "limited", "ltd", "nv", "plc", "sa", "se", "spa", "the",
}
COUNTRIES = {"XETRA": "Germany", "NSE": "India", "BSE": "India"}
CURRENCIES = {"GBp": "British pence"}  # not pounds, which is easily misread

_latest = {}  # the last good reading of each index, for when Yahoo is down
_checked = None  # when they were last asked for
FRESH_SECONDS = 600  # the dashboard asks more often than this while it is open


def fetch(url, params):
    response = httpx.get(url, params=params, headers=HEADERS, timeout=10)
    response.raise_for_status()
    return response.json()


def fetch_chart(symbol, period, interval="1d"):
    data = fetch(CHART_URL.format(symbol), {"range": period, "interval": interval})
    return data["chart"]["result"][0]


def day_line(chart):
    """Return the day's values for a small chart, or None if there are too few.

    progress is how much of the trading day they cover, from 0 to 1.
    """
    try:
        readings = [
            (when, float(close))
            for when, close in zip(chart["timestamp"], chart["indicators"]["quote"][0]["close"])
            if close
        ]
        hours = chart["meta"]["currentTradingPeriod"]["regular"]
        covered = (readings[-1][0] - readings[0][0]) / (hours["end"] - hours["start"])
        if covered <= 0:
            return None
        return {
            "values": [close for _, close in readings],
            "previous_close": float(chart["meta"]["chartPreviousClose"]),
            "progress": min(covered, 1),
        }
    except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return None  # the value is still worth showing


def fetch_index(symbol):
    """Return an index's value, its change on the day, when that was and its line."""
    chart = fetch_chart(symbol, "1d", "5m")
    details = chart["meta"]
    return {
        "value": float(details["regularMarketPrice"]),
        "change_percent": float(details["regularMarketChangePercent"]),
        "timestamp": int(details["regularMarketTime"]),
        "line": day_line(chart),
    }


def get_markets():
    """Return each index in order. One that can't be read has its last values."""
    global _checked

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
    _checked = time.monotonic()
    result = {"indices": [{"name": name, **_latest.get(name, {})} for name in INDICES]}
    if not all(fresh):
        result["warning"] = "Some values could not be updated."
    return result


def get_market_overview():
    """Return the dashboard's indices for Jarvis to read out, with their dates.

    What the dashboard has loaded is used again. Yahoo is only asked when that
    is old or incomplete, as in the terminal, where nothing keeps it up to date.
    """
    if (
        _checked is None
        or len(_latest) < len(INDICES)
        or time.monotonic() - _checked > FRESH_SECONDS
    ):
        get_markets()
    indices, dates = [], {}
    for name in INDICES:
        if name not in _latest:
            indices.append({"name": name, "problem": "No data right now."})
            continue
        latest = _latest[name]
        when = datetime.fromtimestamp(latest["timestamp"])
        day = f"{when:%A} {when.day} {when:%B}"
        dates.setdefault(day, []).append(name)
        indices.append({
            "name": name,
            "points": round(latest["value"], 2),
            "change_on_that_day_percent": round(latest["change_percent"], 2) + 0.0,
            "figures_from": f"{day}, {when:%H:%M}",
        })
    # Spelled out, because smaller models overlook a date by itself.
    days = "; ".join(f"{' and '.join(names)} from {day}" for day, names in dates.items())
    return {
        "indices": indices,
        "you_must_mention": f"Say which day the figures are from: {days}.",
    }


def plain_name(name):
    """Reduce a company's name to what people call it: 'Siemens AG' to 'siemens'."""
    words = re.findall(r"[^\W_]+", name.casefold().replace(".", ""))
    return " ".join(word for word in words if word not in LEGAL_WORDS)


def find_listings(company):
    """Return Yahoo's matches as dictionaries, the likeliest one first."""
    for name, symbol in INDICES.items():
        if plain_name(name) == plain_name(company):
            return [{"symbol": symbol, "name": name}]
    found = fetch(SEARCH_URL, {"q": company, "quotesCount": 8, "newsCount": 0})
    listings = [
        {
            "symbol": quote["symbol"],
            "name": quote.get("longname") or quote.get("shortname") or quote["symbol"],
            "exchange": quote.get("exchDisp", ""),
        }
        for quote in found["quotes"]
        if quote.get("quoteType") in ("EQUITY", "INDEX")
    ]
    # Yahoo puts Siemens Energy before Siemens, so an exact name goes first.
    return sorted(
        listings,
        key=lambda listing: not (
            listing["exchange"] in HOME_EXCHANGES
            and not AMERICAN.search(listing["name"])
            and plain_name(listing["name"]) == plain_name(company)
        ),
    )


def rounded(change):
    return round(change, 1) + 0.0  # adding zero turns -0.0 into 0.0


def change_since(chart, days):
    """Return the percentage change over a number of days, or None if too new."""
    start = datetime.now().timestamp() - timedelta(days=days).total_seconds()
    earlier = [
        close
        for when, close in zip(chart["timestamp"], chart["indicators"]["quote"][0]["close"])
        if close and when <= start
    ]
    if not earlier:
        return None
    return rounded((chart["meta"]["regularMarketPrice"] / earlier[-1] - 1) * 100)


def get_stock_report(company):
    """Return how the shares of a listed company, or an index, are doing."""
    try:
        listings = find_listings(company)
        if not listings:
            raise ToolError(
                f"No listed company called {company} was found. It may be privately "
                "owned, or the name may have been misheard."
            )
        chosen = listings[0]
        chart = fetch_chart(chosen["symbol"], "1y")
        details = chart["meta"]
        updated = datetime.fromtimestamp(details["regularMarketTime"])
        day = f"{updated:%A} {updated.day} {updated:%B}"
        exchange = details.get("fullExchangeName", "")
        country = COUNTRIES.get(exchange)
        report = {
            "name": chosen["name"],
            "exchange": f"{exchange}, {country}" if country else exchange,
            "price": round(details["regularMarketPrice"], 2),
            "currency": CURRENCIES.get(details["currency"], details["currency"]),
            "price_from": f"{day}, {updated:%H:%M}",
            "change_on_that_day_percent": rounded(
                details["regularMarketChangePercent"]
            ),
            "change_over_last_30_days_percent": change_since(chart, 30),
            # A year of prices starts a few days late around weekends and holidays.
            "change_over_last_12_months_percent": change_since(chart, 360),
            "year_high": round(details["fiftyTwoWeekHigh"], 2),
            "year_low": round(details["fiftyTwoWeekLow"], 2),
        }
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
        raise ToolError("The market data could not be reached.") from e
    if details.get("instrumentType") == "INDEX":
        report["currency"] = "points"
    # Spelled out, because smaller models overlook a date or a country by itself.
    notes = []
    if updated.date() != datetime.now().date():
        notes.append(f"It has not traded today. Say that these figures are from {day}.")
    if country == "India":
        # Bosch Limited, say, isn't the German Bosch. Who owns whom isn't known.
        notes.append(f"Say that this is {chosen['name']}, listed in India.")
    if notes:
        report["you_must_mention"] = " ".join(notes)
    others = {plain_name(listing["name"]): listing["name"] for listing in listings}
    del others[plain_name(chosen["name"])]
    if others:
        report["similar_names"] = list(others.values())[:3]
    return report
