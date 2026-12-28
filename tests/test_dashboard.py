import unittest
from unittest.mock import patch

import dashboard
from errors import ToolError

SOURCES = {
    "weather": "get_weather",
    "events": "get_todays_events",
    "tasks": "get_open_tasks",
    "jobs": "get_job_search_summary",
    "markets": "get_markets",
}


class ApiTest(unittest.TestCase):
    def test_passes_results_on(self):
        for method, function in SOURCES.items():
            with (
                self.subTest(method),
                patch.object(dashboard, function, return_value={"a": 1}),
            ):
                self.assertEqual(getattr(dashboard.Api(), method)(), {"a": 1})

    def test_reports_a_problem_instead_of_failing(self):
        for method, function in SOURCES.items():
            with (
                self.subTest(method),
                patch.object(dashboard, function, side_effect=ToolError("No signal.")),
            ):
                self.assertEqual(
                    getattr(dashboard.Api(), method)(), {"error": "No signal."}
                )

    def test_asks_for_every_task(self):
        with patch.object(dashboard, "get_open_tasks") as get_open_tasks:
            dashboard.Api().tasks()
        get_open_tasks.assert_called_once_with(limit=None)


if __name__ == "__main__":
    unittest.main()
