import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from assistant import tools
from assistant.errors import ToolError
from assistant.tools import FUNCTIONS
from assistant.window import dashboard

SOURCES = {
    "weather": "get_weather",
    "events": "get_todays_events",
    "tasks": "get_open_tasks",
    "jobs": "get_job_search",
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
                self.assertLogs(level="WARNING"),
            ):
                self.assertEqual(
                    getattr(dashboard.Api(), method)(), {"error": "No signal."}
                )

    def test_lists_the_tools_the_model_can_call(self):
        names = [tool["name"] for tool in dashboard.Api().tools()]
        self.assertEqual(names, list(FUNCTIONS))

    def test_remembers_whether_the_graph_is_on(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "settings.json")
            with patch.object(dashboard, "SETTINGS_FILE", file):
                self.assertTrue(dashboard.Api().graph_wanted())
                for choice in (False, True):
                    dashboard.Api().remember_graph(choice)
                    self.assertIs(dashboard.Api().graph_wanted(), choice)
                for damaged in ("not json", "[]", "{}"):
                    file.write_text(damaged, encoding="utf-8")
                    self.assertTrue(dashboard.Api().graph_wanted())

    def test_shows_when_jarvis_uses_a_tool(self):
        api = dashboard.Api()
        with patch.object(tools, "watchers", [api._tool_used]):
            tools.run_tool("get_current_time", "{}")
            tools.run_tool("get_weather", '{"day": "never"}')  # fails
        events = [api._events.get_nowait() for _ in range(4)]
        self.assertEqual(
            [(event["name"], event["running"]) for event in events],
            [
                ("get_current_time", True), ("get_current_time", False),
                ("get_weather", True), ("get_weather", False),
            ],
        )

    def test_a_failing_watcher_does_not_stop_the_tool(self):
        with (
            patch.object(tools, "watchers", [Mock(side_effect=RuntimeError)]),
            self.assertLogs(level="ERROR"),
        ):
            self.assertIn("time", tools.run_tool("get_current_time", "{}"))

    def test_asks_for_every_task(self):
        with patch.object(dashboard, "get_open_tasks") as get_open_tasks:
            dashboard.Api().tasks()
        get_open_tasks.assert_called_once_with(limit=None)


if __name__ == "__main__":
    unittest.main()
