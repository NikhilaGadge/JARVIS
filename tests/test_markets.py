import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import httpx

from assistant.errors import ToolError
from assistant.sources import markets


def reply(url, **options):
    """Answer as Yahoo does, with a different value for each index."""
    price = {"^GSPC": 7000.5, "^GDAXI": 26000, "^NSEI": 25000}[url.rsplit("/", 1)[1]]
    meta = {
        "regularMarketPrice": price,
        "regularMarketChangePercent": -0.25,
        "regularMarketTime": 1800000000,
    }
    return httpx.Response(
        200,
        json={"chart": {"result": [{"meta": meta}]}},
        request=httpx.Request("GET", url),
    )


def day_chart(closes, times):
    """Return a chart as Yahoo does, for a trading day from 1000 to 2000."""
    return {
        "meta": {
            "chartPreviousClose": 95,
            "currentTradingPeriod": {"regular": {"start": 1000, "end": 2000}},
        },
        "timestamp": times,
        "indicators": {"quote": [{"close": closes}]},
    }


class MarketsTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(markets._latest, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(markets, "_checked", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, answer):
        with patch.object(markets.httpx, "get", side_effect=answer):
            return markets.get_markets()

    def test_lists_every_index_in_order(self):
        result = self.get(reply)
        self.assertEqual(
            [(i["name"], i["value"]) for i in result["indices"]],
            [("S&P 500", 7000.5), ("DAX", 26000), ("Nifty 50", 25000)],
        )
        self.assertEqual(result["indices"][0]["change_percent"], -0.25)
        self.assertNotIn("warning", result)

    def test_keeps_the_last_values_when_yahoo_is_down(self):
        before = self.get(reply)
        after = self.get(httpx.ConnectError("down"))
        self.assertEqual(after["indices"], before["indices"])
        self.assertIn("warning", after)

    def test_one_missing_index_does_not_hide_the_others(self):
        def without_dax(url, **options):
            if "GDAXI" in url:
                return httpx.Response(404, request=httpx.Request("GET", url))
            return reply(url)

        result = self.get(without_dax)
        self.assertEqual(result["indices"][1], {"name": "DAX"})
        self.assertEqual(result["indices"][2]["value"], 25000)
        self.assertIn("warning", result)

    def test_an_unexpected_answer_is_a_problem_not_a_crash(self):
        def changed(url, **options):
            return httpx.Response(200, json={}, request=httpx.Request("GET", url))

        with self.assertRaisesRegex(ToolError, "could not be reached"):
            self.get(changed)

    def test_the_line_skips_gaps_and_covers_the_day_so_far(self):
        line = markets.day_line(day_chart([100, None, 110], [1000, 1250, 1500]))
        self.assertEqual(
            line, {"values": [100, 110], "previous_close": 95, "progress": 0.5}
        )

    def test_there_is_no_line_without_enough_values(self):
        for chart in (day_chart([100], [1000]), day_chart([], []), {"meta": {}}):
            with self.subTest(chart):
                self.assertIsNone(markets.day_line(chart))

    def test_a_missing_line_does_not_hide_the_value(self):
        index = self.get(reply)["indices"][0]
        self.assertIsNone(index["line"])
        self.assertEqual(index["value"], 7000.5)

    def test_the_model_is_not_sent_the_line(self):
        self.assertNotIn("line", self.overview(reply)[0]["indices"][0])

    def overview(self, answer):
        with patch.object(markets.httpx, "get", side_effect=answer) as get:
            return markets.get_market_overview(), get.call_count

    def test_the_overview_reuses_what_the_dashboard_loaded(self):
        self.get(reply)
        overview, requests = self.overview(AssertionError)
        self.assertEqual(requests, 0)
        self.assertEqual(
            [(i["name"], i["points"]) for i in overview["indices"]],
            [("S&P 500", 7000.5), ("DAX", 26000), ("Nifty 50", 25000)],
        )
        self.assertEqual(overview["indices"][0]["change_on_that_day_percent"], -0.25)

    def test_the_overview_gives_the_date(self):
        overview, _ = self.overview(reply)
        when = datetime.fromtimestamp(1800000000)
        day = f"{when:%A} {when.day} {when:%B}"
        self.assertEqual(overview["indices"][1]["figures_from"], f"{day}, {when:%H:%M}")
        self.assertIn(day, overview["you_must_mention"])

    def test_the_overview_loads_figures_that_are_absent_or_old(self):
        self.assertEqual(self.overview(reply)[1], 3)
        self.assertEqual(self.overview(reply)[1], 0)
        markets._checked -= markets.FRESH_SECONDS + 1
        self.assertEqual(self.overview(reply)[1], 3)

    def test_the_overview_says_when_yahoo_is_down(self):
        with self.assertRaisesRegex(ToolError, "could not be reached"):
            self.overview(httpx.ConnectError("down"))


def listing(symbol, name, exchange="XETRA", kind="EQUITY"):
    return {"symbol": symbol, "longname": name, "exchDisp": exchange, "quoteType": kind}


class StockReportTest(unittest.TestCase):
    def report(
        self, company, quotes, days=(364, 40, 1), closes=(80, 100, 109), kind="EQUITY",
        traded=0, exchange="XETRA",
    ):
        now = datetime.now()
        chart = {
            "meta": {
                "regularMarketPrice": 110.004,
                "regularMarketChangePercent": 0.917,
                "regularMarketTime": (now - timedelta(days=traded)).timestamp(),
                "currency": "EUR",
                "instrumentType": kind,
                "fullExchangeName": exchange,
                "fiftyTwoWeekHigh": 120,
                "fiftyTwoWeekLow": 70,
            },
            "timestamp": [(now - timedelta(days=d)).timestamp() for d in days],
            "indicators": {"quote": [{"close": closes}]},
        }

        def answer(url, params):
            self.asked.append(url)
            if url == markets.SEARCH_URL:
                return {"quotes": quotes}
            return {"chart": {"result": [chart]}}

        self.asked = []
        with patch.object(markets, "fetch", answer):
            return markets.get_stock_report(company)

    def test_reports_the_changes(self):
        report = self.report("Acme", [listing("ACM.DE", "Acme AG")])
        self.assertEqual(report["price"], 110)
        self.assertEqual(report["change_on_that_day_percent"], 0.9)
        self.assertEqual(report["change_over_last_30_days_percent"], 10)
        self.assertEqual(report["change_over_last_12_months_percent"], 37.5)
        self.assertNotIn("you_must_mention", report)

    def test_an_exact_name_beats_a_longer_one(self):
        report = self.report("Acme", [
            listing("ACE.DE", "Acme Energy AG"),
            listing("ACMEY", "Acme Aktiengesellschaft", "OTC Markets"),
            listing("ACM.DE", "Acme Aktiengesellschaft"),
        ])
        self.assertEqual(report["name"], "Acme Aktiengesellschaft")
        self.assertTrue(self.asked[-1].endswith("ACM.DE"))
        self.assertEqual(report["similar_names"], ["Acme Energy AG"])

    def test_otherwise_yahoo_knows_best(self):
        self.report("Acme", [
            listing("ACM.NS", "Acme Industries Limited", "NSE"),
            listing("AC", "Acme, Inc.", "NYSE"),
        ])
        self.assertTrue(self.asked[-1].endswith("ACM.NS"))

    def test_an_american_company_keeps_its_main_listing(self):
        self.report("Acme", [
            listing("ACME", "Acme Corporation", "NASDAQ"),
            listing("ACM.DE", "Acme Corporation"),
        ])
        self.assertTrue(self.asked[-1].endswith("ACME"))

    def test_an_index_needs_no_search(self):
        report = self.report("the dax", [], kind="INDEX")
        self.assertTrue(self.asked[0].endswith("^GDAXI"))
        self.assertEqual(report["currency"], "points")

    def test_points_out_an_old_price_and_an_indian_listing(self):
        quotes = [listing("ACM.NS", "Acme Limited", "NSE")]
        report = self.report("Acme", quotes, traded=5, exchange="NSE")
        self.assertIn("not traded today", report["you_must_mention"])
        self.assertIn("Acme Limited, listed in India", report["you_must_mention"])
        self.assertEqual(report["exchange"], "NSE, India")

    def test_a_new_company_has_no_yearly_change(self):
        report = self.report(
            "Acme", [listing("ACM.DE", "Acme AG")], days=(40, 2, 1), closes=(100, None, 109)
        )
        self.assertIsNone(report["change_over_last_12_months_percent"])

    def test_says_when_a_company_is_not_listed(self):
        with self.assertRaisesRegex(ToolError, "privately owned"):
            self.report("Acme", [listing("ACM=F", "Acme futures", kind="FUTURE")])

    def test_says_when_yahoo_is_down(self):
        with (
            patch.object(markets.httpx, "get", side_effect=httpx.ConnectError("down")),
            self.assertRaisesRegex(ToolError, "could not be reached"),
        ):
            markets.get_stock_report("Acme")


if __name__ == "__main__":
    unittest.main()
