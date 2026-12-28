import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import morning
from errors import ToolError


def make_weather(**changes):
    """Return a mild, dry, cloudy day, with any changes applied."""
    return {
        "city": "Springfield",
        "conditions": "overcast",
        "high_c": 18,
        "low_c": 9,
        "rain_chance_percent": 10,
        "uv_index_max": 1,
        "now": {"conditions": "overcast", "temperature_c": 1, "wind_kmh": 10},
    } | changes


def make_summary(**changes):
    return {
        "since": "2030-05-14",
        "new_jobs_found": 1,
        "total_applied": 12,
        "new_rejections": [],
        "new_replies": [],
        "waiting_for_user": {"good_fit_open_jobs": 0, "best_open_jobs": []},
    } | changes


class AdviceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = patch.object(morning, "ADVICE_LOG", Path(folder.name, "advice.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_advice_fits_the_weather(self):
        cases = {
            "indoors": {"conditions": "thunderstorms", "rain_chance_percent": 90},
            "sturdy shoes": {"conditions": "light snow"},
            "umbrella": {"rain_chance_percent": 50},
            "windproof": {"now": {"wind_kmh": 40}},
            "sunscreen": {"uv_index_max": 3},
            "water": {"high_c": 28},
            "warm coat": {"high_c": 7},
            "sunglasses": {"conditions": "clear sky"},
            "No special precautions": {"uv_index_max": None, "rain_chance_percent": None},
        }
        for expected, changes in cases.items():
            with self.subTest(expected):
                _, line = morning.choose_advice(make_weather(**changes))
                self.assertIn(expected, line)

    def test_uses_the_models_line_once(self):
        def ask(prompt):
            return '"Wear a coat, since the sun has resigned."'

        weather = make_weather(high_c=3)
        line = "Wear a coat, since the sun has resigned."
        self.assertEqual(morning.weather_advice(weather, ask), line)
        self.assertEqual(morning.load_recent_advice(), [line])
        self.assertEqual(morning.weather_advice(weather, ask), "Wear a warm coat.")

    def test_falls_back_when_the_reply_is_unusable(self):
        for reply in (None, "", "Coat.", "#$%& 1234 #$%& 1234", "very " * 60):
            with self.subTest(reply):
                line = morning.weather_advice(make_weather(high_c=3), lambda _: reply)
                self.assertEqual(line, "Wear a warm coat.")


class SummariesTest(unittest.TestCase):
    def test_events(self):
        events = [
            {"title": "Pancake Day", "all_day": True},
            {"title": "Juggling class", "start": "10:00", "end": "11:00"},
        ]
        with patch.object(morning, "get_todays_events", return_value={"events": events}):
            self.assertEqual(
                morning.events_summary(),
                "You have 2 events today: Pancake Day, all day; "
                "Juggling class, from 10:00 to 11:00.",
            )

    def test_no_events(self):
        with patch.object(morning, "get_todays_events", return_value={"events": []}):
            self.assertEqual(morning.events_summary(), "Your calendar is clear today.")

    def test_name_list(self):
        self.assertEqual(morning.name_list(["Acme"]), "Acme")
        self.assertEqual(morning.name_list(["Acme", "Globex", "Acme"]), "Acme and Globex")
        self.assertEqual(morning.name_list(list("ABCDE")), "A, B, C and 2 more")

    def test_jobs(self):
        summary = make_summary(
            new_rejections=["Initech"],
            waiting_for_user={
                "good_fit_open_jobs": 5,
                "best_open_jobs": [
                    {"company": "Acme", "fit": 8.0},
                    {"company": "Acme", "fit": 8.0},
                    {"company": "Globex", "fit": 7.5},
                ],
            },
        )
        with patch.object(morning, "get_job_search_summary", return_value=summary):
            self.assertEqual(
                morning.jobs_summary(date(2030, 5, 15)),
                "On the job hunt, 1 new job found since yesterday, and you've applied "
                "to 12 in total. 1 new rejection: Initech. Waiting for you: 5 open jobs "
                "with a fit of 7 or higher. Fit 8: Acme (2 jobs); fit 7.5: Globex, "
                "and 2 more.",
            )

    def test_quiet_job_hunt(self):
        with patch.object(morning, "get_job_search_summary", return_value=make_summary()):
            text = morning.jobs_summary(date(2030, 5, 15))
        self.assertIn("No new rejections or replies.", text)
        self.assertIn("No open jobs with a fit of 7 or higher", text)


class BriefingTest(unittest.TestCase):
    def test_still_works_when_every_service_is_down(self):
        down = ToolError("It is having a lie-down.")
        with (
            patch.object(morning, "get_weather", side_effect=down),
            patch.object(morning, "get_todays_events", side_effect=down),
            patch.object(morning, "get_job_search_summary", side_effect=down),
        ):
            text = morning.briefing(
                "Good morning, Sam.", datetime(2030, 5, 15, 8), lambda _: None
            )
        self.assertTrue(text.startswith("Good morning, Sam. It's Wednesday, 15 May 2030."))
        self.assertEqual(text.count("It is having a lie-down."), 3)
        self.assertIn("Here's a thought from", text)


if __name__ == "__main__":
    unittest.main()
