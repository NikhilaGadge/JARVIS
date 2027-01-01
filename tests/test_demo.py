import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant import demo
from assistant.errors import ToolError
from assistant.sources import apple_calendar, job_search, todo
from assistant.window import desktop

FOLDER = Path(__file__).parent.parent
STATE_FILES = {
    ".job_state.json", ".advice_log.json", ".brief_log.json",
    ".hud_settings.json", ".dashboard.log",
}


class DemoRunTest(unittest.TestCase):
    """Checks a whole run of Jarvis in demo mode. See demo_run.py."""

    @classmethod
    def setUpClass(cls):
        done = subprocess.run(
            [sys.executable, "-m", "tests.demo_run"],
            cwd=FOLDER, capture_output=True, text=True, timeout=60,
        )
        if done.returncode:
            raise AssertionError(done.stderr)
        cls.run_ = json.loads(done.stdout)
        cls.data = json.loads(demo.DATA_FILE.read_text(encoding="utf-8"))

    def test_never_contacts_the_real_sources(self):
        self.assertEqual(self.run_["calls"], [])
        self.assertEqual(self.run_["connections"], [])
        self.assertEqual(
            self.run_["refused"], ["Real data is turned off in demo mode."] * 2
        )

    def test_never_opens_the_real_state_files(self):
        self.assertIn("demo_data.json", self.run_["files"])  # so files are noticed
        self.assertEqual(STATE_FILES & set(self.run_["files"]), set())

    def test_never_uses_the_real_name_or_city(self):
        self.assertEqual(self.run_["name"], "Sam")
        self.assertEqual(set(self.run_["places"]), {"london"})
        everything = json.dumps(
            [self.run_[key] for key in ("panels", "tools", "said", "seen_by_model")]
        )
        for value in self.run_["real_values"]:
            self.assertNotIn(value, everything)

    def test_keeps_only_the_groq_settings(self):
        self.assertEqual(self.run_["settings_left"], [])
        self.assertEqual(self.run_["key"], "key")

    def test_the_panels_show_the_demo_data(self):
        panels = self.run_["panels"]
        self.assertEqual(panels["events"]["events"], self.data["events"])
        self.assertEqual(panels["tasks"], {"open": 6, "top": self.data["tasks"]})
        self.assertEqual(
            [job["company"] for job in panels["jobs"]["open_jobs"]],  # for the graph
            ["Acme", "Globex", "Initech"],
        )
        self.assertEqual(panels["jobs"]["total_applied"], 12)

    def test_the_tools_agree_with_the_panels(self):
        panels, tools = self.run_["panels"], self.run_["tools"]
        [today] = tools["get_events"]["days_with_events"]
        self.assertEqual(today["events"], panels["events"]["events"])
        self.assertEqual(tools["get_to_do_list"]["tasks"], panels["tasks"]["top"])
        del panels["jobs"]["open_jobs"]
        self.assertEqual(tools["get_job_search_summary"], panels["jobs"])

    def test_later_days_use_the_demo_data(self):
        days = self.run_["coming_week"]["days_with_events"]
        titles = [event["title"] for day in days[1:] for event in day["events"]]
        self.assertEqual(titles, [event["title"] for event in self.data["later_events"]])
        self.assertNotIn("in_days", json.dumps(days))

    def test_the_brief_uses_the_demo_data(self):
        greeting, brief, jobs = self.run_["said"]
        self.assertIn("Sam", greeting)
        for fact in ("London", "Dentist", "Coffee with Alex", "Pottery class",
                     "6 open tasks", "Ring the plumber"):
            self.assertIn(fact, brief)
        for fact in ("Hooli", "Acme", "Globex", "Initech", "12 in total"):
            self.assertIn(fact, jobs)

    def test_starts_afresh_in_a_window_of_its_own(self):
        self.assertEqual(self.run_["history"], [])
        self.assertEqual(self.run_["graph"], [True, True])
        self.assertEqual(self.run_["window"], ["Jarvis Demo", "JarvisDemo", ".demo.log"])


class DemoDataTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name, "demo_data.json")
        self.data = json.loads(demo.DATA_FILE.read_text(encoding="utf-8"))
        for name, value in (("ACTIVE", True), ("DATA_FILE", self.file)):
            patcher = patch.object(demo, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        demo.load.cache_clear()
        self.addCleanup(demo.load.cache_clear)

    def assert_no_fallback(self):
        with (
            patch.object(apple_calendar, "fetch_components") as calendar,
            patch.object(todo, "fetch_rows") as tasks,
            patch.object(job_search, "fetch_rows") as jobs,
            patch.object(job_search, "STATE_FILE") as state,
        ):
            for source in (
                apple_calendar.get_todays_events, apple_calendar.get_events, todo.get_open_tasks,
                job_search.get_job_search, job_search.get_job_search_summary,
            ):
                with self.assertRaisesRegex(ToolError, "Demo mode can't start"):
                    source()
        for real in (calendar, tasks, jobs):
            real.assert_not_called()
        self.assertEqual(state.mock_calls, [])

    def test_a_missing_file_is_an_error(self):
        self.assert_no_fallback()

    def test_a_damaged_file_is_an_error(self):
        for text in ("", "not json", "[]", "{}"):
            with self.subTest(text):
                self.file.write_text(text, encoding="utf-8")
                self.assert_no_fallback()

    def test_each_part_is_needed(self):
        for part in self.data:
            for change in ("absent", "blank"):
                with self.subTest(part, change=change):
                    data = dict(self.data)
                    if change == "absent":
                        del data[part]
                    else:
                        data[part] = type(data[part])()
                    self.file.write_text(json.dumps(data), encoding="utf-8")
                    self.assert_no_fallback()

    def test_the_window_does_not_open_without_it(self):
        script = (
            "import sys; sys.argv = ['jarvis.py', '--hud', '--demo']\n"
            "import pathlib\n"
            "from assistant import demo\n"
            "from assistant.window import desktop\n"
            "demo.DATA_FILE = pathlib.Path('no such file.json')\n"
            "desktop.show_error = print\n"
            "import jarvis\n"
            "print('carried on')"
        )
        done = subprocess.run(
            [sys.executable, "-c", script],
            cwd=FOLDER, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("is missing", done.stdout)
        self.assertNotIn("carried on", done.stdout)


class NormalModeTest(unittest.TestCase):
    def test_demo_mode_is_off_unless_asked_for(self):
        self.assertFalse(demo.ACTIVE)
        self.assertEqual(desktop.TITLE, "Jarvis")
        self.assertEqual(desktop.APP, "JarvisDashboard")
        self.assertEqual(desktop.LOG_FILE.name, ".dashboard.log")
        demo.forbid_real_data()  # does nothing


if __name__ == "__main__":
    unittest.main()
