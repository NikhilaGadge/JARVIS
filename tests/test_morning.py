import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from assistant import morning
from assistant.errors import ToolError
from assistant.morning import Line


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


def model_saying(**lines):
    """Return a stand-in for the model that always gives these lines."""
    return lambda prompt, temperature=1.0: json.dumps(lines)


def no_model(prompt, temperature=1.0):
    return None


class LogTestCase(unittest.TestCase):
    """Keeps the log in a temporary folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.replace("LOG_FILE", Path(folder.name, "log.json"))

    def replace(self, name, value):
        patcher = patch.object(morning, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)


class AdviceTest(unittest.TestCase):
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


class ComposeTest(LogTestCase):
    def say(self, text, line):
        return morning.compose(model_saying(x=text), "Testing.", {"x": line})["x"]

    def test_uses_a_faithful_line_and_rejects_others(self):
        line = Line("", "You have 3 tasks at Acme.", required=(("3", "three"), ("Acme",)))
        for text in ("Three tasks await at Acme, alas.", "Acme wants 3 things."):
            with self.subTest(text):
                self.assertEqual(self.say(text, line), text)
        for text in (
            None, "", ["Acme 3"], "Three tasks await.", "Acme has 3 tasks and 9 cats.",
            "Acme has 13 tasks.", "Acme: 3 things at https://example.com",
        ):
            with self.subTest(text):
                self.assertEqual(self.say(text, line), line.plain)

    def test_negative_temperatures_keep_their_sign(self):
        line = Line("", "It's -3 degrees.", required=(morning.number_forms(-3),))
        self.assertEqual(self.say("A brisk minus 3.", line), "A brisk minus 3.")
        self.assertEqual(self.say("A brisk 3.", line), line.plain)

    def test_numbers_may_be_spelled_out(self):
        for number, words in {
            7: "seven", 20: "twenty", 70: "seventy", 75: "seventy-five",
            100: "one hundred", 121: "one hundred and twenty-one",
        }.items():
            with self.subTest(number):
                self.assertIn(words, morning.number_forms(number))
        self.assertFalse(morning.mentions("seventy", "seven"))
        self.assertFalse(morning.mentions("7.5", "7"))

    def test_rejects_claims_the_facts_do_not_support(self):
        line = Line("", "Acme replied.", banned="positiv")
        self.assertEqual(self.say("Acme replied positively.", line), line.plain)

    def test_never_repeats_a_remembered_line(self):
        line = Line("", "Plain.", remember=True)
        self.assertEqual(self.say("Fresh wit.", line), "Fresh wit.")
        self.assertEqual(self.say("Fresh wit.", line), "Plain.")

    def test_only_harmless_lines_are_logged(self):
        self.say("A private matter.", Line("", "Plain."))
        self.assertFalse(morning.LOG_FILE.exists())

    def test_asks_again_only_for_lines_that_were_wrong(self):
        replies = iter(['{"a": "Good.", "b": ""}', '{"a": "Changed.", "b": "Better."}'])
        said = morning.compose(
            lambda prompt: next(replies), "", {"a": Line("", "A"), "b": Line("", "B")}
        )
        self.assertEqual(said, {"a": "Good.", "b": "Better."})


class SummariesTest(unittest.TestCase):
    def test_events(self):
        events = [
            {"title": "Pancake Day", "all_day": True},
            {"title": "Juggling class", "start": "10:00", "end": "11:00"},
        ]
        with patch.object(morning, "get_todays_events", return_value={"events": events}):
            self.assertEqual(
                morning.events_line().plain,
                "You have 2 events today: Pancake Day, all day; "
                "Juggling class, from 10:00 to 11:00.",
            )

    def test_no_events(self):
        with patch.object(morning, "get_todays_events", return_value={"events": []}):
            self.assertEqual(morning.events_line().plain, "Your calendar is clear today.")

    def test_todo(self):
        tasks = {"open": 5, "top": ["Polish the trombone (the big one)", "Feed Rex"]}
        with patch.object(morning, "get_open_tasks", return_value=tasks):
            line = morning.todo_line()
        self.assertEqual(
            line.plain,
            "You have 5 open tasks on your to-do list. The top 2 are: "
            "Polish the trombone; Feed Rex.",
        )
        self.assertTrue(morning.is_faithful("Five tasks: polish brass, feed Rex.", line))
        self.assertFalse(morning.is_faithful("Five tasks: polish brass.", line))
        rambling = "Five tasks: polish brass, feed Rex" + ", and so on" * 20
        self.assertFalse(morning.is_faithful(rambling, line))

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
        self.assertEqual(
            morning.jobs_summary(summary, date(2030, 5, 15)),
            "On the job hunt, 1 new job found since yesterday, and you've applied "
            "to 12 in total. 1 new rejection: Initech. You have yet to apply to "
            "5 open jobs with a fit of 7 or higher. Fit 8: Acme (2 jobs); fit 7.5: Globex, "
            "and 2 more.",
        )
        required = morning.jobs_required(summary)
        for forms in (("12", "twelve"), ("Initech",), ("Globex",)):
            self.assertIn(forms, required)

    def test_quiet_job_hunt(self):
        text = morning.jobs_summary(make_summary(), date(2030, 5, 15))
        self.assertIn("No new rejections or replies.", text)
        self.assertIn("No open jobs with a fit of 7 or higher", text)


MORNING = datetime(2030, 5, 15, 8)


class ConversationTest(LogTestCase):
    """Runs without a model, so the order and the plain lines can be checked."""

    def setUp(self):
        super().setUp()
        self.replace("NICKNAME", "Sam")
        self.replace("get_weather", make_weather)
        self.replace("get_todays_events", lambda: {"events": []})
        self.replace("get_open_tasks", lambda: {"open": 1, "top": ["Feed the dragon"]})
        self.replace("get_job_search_summary", make_summary)
        self.brief = morning.MorningBrief(no_model)

    def start(self):
        self.assertEqual(self.brief.greet(MORNING), "Good morning, Sam.")
        self.assertIsNone(self.brief.respond("Morning.", ""))
        self.assertIn("brief", self.brief.note)
        self.brief.replied("I have your brief. Shall I?")

    def assert_order(self, text, *parts):
        places = [text.find(part) for part in parts]
        self.assertNotIn(-1, places, text)
        self.assertEqual(places, sorted(places), text)

    def test_whole_conversation(self):
        self.start()
        text = self.brief.respond("Yes please", "Shall I?")
        self.assert_order(text, "In Springfield", "calendar is clear", "dragon", "later?")
        self.assertNotIn("job hunt", text)
        text = self.brief.respond("Now", text)
        self.assert_order(text, "On the job hunt", "Here's a thought from", "“", "That will")
        self.assertIsNone(self.brief.respond("Thanks", text))
        self.assertIsNone(self.brief.note)

    def test_job_update_later(self):
        self.start()
        text = self.brief.respond("Go on", "Shall I?")
        text = self.brief.respond("Later", text)
        self.assertNotIn("job hunt", text)
        self.assert_order(text, "Later it is", "Here's a thought from", "That will")
        text = self.brief.respond("Give me the job update now", text)
        self.assertIn("On the job hunt", text)
        self.assertNotIn("Here's a thought", text)

    def test_declined_brief_can_still_be_asked_for(self):
        self.start()
        self.assertIsNone(self.brief.respond("Not now", "Shall I?"))
        self.assertIn("don't want", self.brief.note)
        self.assertIn("dragon", self.brief.respond("Read my brief please", ""))

    def test_a_spoken_no_may_have_been_now(self):
        for message in ("No.", "Do it, no.", "Know"):
            self.brief.stage = morning.JOBS_OFFERED
            self.brief.asked_again = False
            text = self.brief.respond(message, "Now, or later?", spoken=True)
            self.assertIn(text, morning.ASK_AGAIN["jobs"])
            self.assertEqual(self.brief.stage, morning.JOBS_OFFERED)

    def test_a_second_spoken_no_is_accepted(self):
        self.brief.stage = morning.BRIEF_OFFERED
        text = self.brief.respond("No.", "Shall I?", spoken=True)
        self.assertIsNone(self.brief.respond("No.", text, spoken=True))
        self.assertEqual(self.brief.stage, morning.IDLE)

    def test_a_clear_or_typed_no_is_accepted_at_once(self):
        for message, spoken in (("No", False), ("No thanks", True), ("Not now", True)):
            self.brief.stage = morning.BRIEF_OFFERED
            self.brief.asked_again = False
            self.assertIsNone(self.brief.respond(message, "Shall I?", spoken))
            self.assertEqual(self.brief.stage, morning.IDLE)

    def test_a_garbled_answer_is_asked_for_again(self):
        self.brief.stage = morning.BRIEF_OFFERED
        text = self.brief.respond("Gnaw.", "Shall I?", spoken=True)
        self.assertIn(text, morning.ASK_AGAIN["brief"])
        self.assertEqual(self.brief.stage, morning.BRIEF_OFFERED)

    def test_changing_the_subject_gets_one_reminder(self):
        self.start()
        self.assertIsNone(self.brief.respond("Tell me a joke", "Shall I?"))
        self.assertIn("still waiting", self.brief.note)
        self.assertIsNone(self.brief.respond("Another joke", "Ha."))
        self.assertIsNone(self.brief.note)

    def test_starts_by_itself_only_once_a_day(self):
        self.replace("datetime", Mock(now=lambda: MORNING))
        self.start()
        self.brief.respond("Yes", "Shall I?")
        again = morning.MorningBrief(no_model)
        self.assertIn("What can I do", again.greet(MORNING))
        self.assertEqual(again.command(MORNING), "Good morning, Sam.")
        self.assertNotIn("What can I do", again.greet(datetime(2030, 5, 16, 8)))

    def test_still_works_when_every_service_is_down(self):
        down = Mock(side_effect=ToolError("It is having a lie-down."))
        for name in ("get_weather", "get_todays_events", "get_open_tasks",
                     "get_job_search_summary"):
            self.replace(name, down)
        self.brief.greet(MORNING)
        self.assertEqual(self.brief.offer_plainly(), morning.PLAIN_OFFER)
        text = self.brief.respond("Yes", morning.PLAIN_OFFER)
        self.assertEqual(text.count("It is having a lie-down."), 3)
        self.assertIn("lie-down", self.brief.respond("Now", text))


if __name__ == "__main__":
    unittest.main()
