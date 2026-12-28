import unittest
from unittest.mock import patch

import httpx

import markets
from errors import ToolError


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


class MarketsTest(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(markets._latest, clear=True)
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


if __name__ == "__main__":
    unittest.main()
