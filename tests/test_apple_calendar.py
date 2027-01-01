import json
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

from icalendar import Event

from assistant import tools
from assistant.errors import ToolError
from assistant.sources import apple_calendar

WEDNESDAY = date(2030, 5, 15)


def make_event(title, start, end, **more):
    event = Event()
    event.add("summary", title)
    event.add("dtstart", start)
    event.add("dtend", end)
    for name, value in more.items():
        event.add(name, value)
    return event


EVENTS = [
    make_event("Juggling class", datetime(2030, 5, 16, 18), datetime(2030, 5, 16, 19)),
    make_event("Breakfast", datetime(2030, 5, 16, 8), datetime(2030, 5, 16, 9)),
    make_event("Pancake festival", date(2030, 5, 16), date(2030, 5, 18)),
    make_event("Night train", datetime(2030, 5, 18, 22), datetime(2030, 5, 19, 7)),
    make_event(
        "Called off", datetime(2030, 5, 16, 10), datetime(2030, 5, 16, 11),
        status="CANCELLED",
    ),
]


class AnyDatetime(type):
    def __instancecheck__(cls, value):  # so ordinary times still count as times
        return isinstance(value, datetime)


class Clock(datetime, metaclass=AnyDatetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2030, 5, 15, 9)


class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.fetch = self.replace("fetch_components", Mock(return_value=(EVENTS, 0)))
        self.replace("datetime", Clock)
        settings = patch.dict(
            "os.environ", ICLOUD_USERNAME="sam@example.com", ICLOUD_APP_PASSWORD="invented"
        )
        settings.start()
        self.addCleanup(settings.stop)

    def replace(self, name, value):
        patcher = patch.object(apple_calendar, name, value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def days_asked_for(self):
        return self.fetch.call_args.args[2:]


class FindDayTest(unittest.TestCase):
    def test_understands_each_kind_of_day(self):
        for text, ahead in {
            "today": 0, "tomorrow": 1, "day_after_tomorrow": 2, "Friday": 2,
            "tuesday": 6, "wednesday": 7, "2030-06-15": 31,
        }.items():
            with self.subTest(text):
                self.assertEqual(
                    apple_calendar.find_day(text, WEDNESDAY),
                    WEDNESDAY + timedelta(days=ahead),
                )

    def test_explains_what_it_does_not_understand(self):
        with self.assertRaisesRegex(ToolError, "'someday' isn't a day"):
            apple_calendar.find_day("someday", WEDNESDAY)


class GetEventsTest(CalendarTest):
    def test_one_later_day(self):
        result = apple_calendar.get_events("tomorrow")
        self.assertEqual(self.days_asked_for(), (date(2030, 5, 16), 1))
        self.assertEqual(
            result,
            {
                "today": "Wednesday, 15 May 2030",
                "checked_from": "Thursday, 16 May 2030",
                "checked_to": "Thursday, 16 May 2030",
                "days_with_events": [
                    {
                        "date": "Thursday, 16 May 2030",
                        "events": [
                            {"title": "Pancake festival", "all_day": True},
                            {"title": "Breakfast", "start": "08:00", "end": "09:00"},
                            {"title": "Juggling class", "start": "18:00", "end": "19:00"},
                        ],
                    }
                ],
            },
        )

    def test_several_days_put_each_event_on_every_day_it_covers(self):
        result = apple_calendar.get_events("today", 7)
        self.assertEqual(self.days_asked_for(), (WEDNESDAY, 7))
        self.assertEqual(result["checked_to"], "Tuesday, 21 May 2030")
        self.assertEqual(
            {day["date"].split(",")[0]: day["events"] for day in result["days_with_events"][1:]},
            {
                "Friday": [{"title": "Pancake festival", "all_day": True}],
                "Saturday": [{"title": "Night train", "start": "22:00"}],
                "Sunday": [{"title": "Night train", "end": "07:00"}],
            },
        )

    def test_refuses_days_it_cannot_check(self):
        for day, days in (
            ("2030-05-14", 1), ("2031-06-01", 1), ("today", 32), ("today", -1),
        ):
            with self.subTest(day, days=days), self.assertRaises(ToolError):
                apple_calendar.get_events(day, days)
        self.fetch.assert_not_called()

    def test_warns_about_entries_it_could_not_read(self):
        self.fetch.return_value = ([Event()], 0)  # an event without a start
        result = apple_calendar.get_events("tomorrow")
        self.assertEqual(result["days_with_events"], [])
        self.assertIn("could not be read", result["warning"])

    def test_hides_account_details_in_errors(self):
        self.fetch.side_effect = RuntimeError("sam@example.com")
        with self.assertRaises(ToolError) as caught:
            apple_calendar.get_events("tomorrow")
        self.assertNotIn("sam@", str(caught.exception))

    def test_the_model_can_ask_for_any_of_it(self):
        result = json.loads(tools.run_tool("get_events", '{"day": "friday", "days": 2}'))
        self.assertEqual(self.days_asked_for(), (date(2030, 5, 17), 2))
        self.assertEqual(len(result["days_with_events"]), 2)
        self.assertIn("error", json.loads(tools.run_tool("get_events", '{"day": "soon"}')))


class FetchTest(unittest.TestCase):
    def test_asks_icloud_for_the_whole_period(self):
        calendar = Mock()
        calendar.get_supported_components.return_value = ["VEVENT"]
        calendar.search.return_value = []
        with patch("caldav.DAVClient") as client:
            principal = client.return_value.__enter__.return_value.principal
            principal.return_value.calendars.return_value = [calendar]
            found = apple_calendar.fetch_components("name", "password", WEDNESDAY, 7)
        self.assertEqual(found, ([], 0))
        period = calendar.search.call_args.kwargs
        self.assertEqual(period["start"].date(), WEDNESDAY)
        self.assertEqual(period["end"].date(), date(2030, 5, 22))


class TodaysEventsTest(CalendarTest):
    def test_the_dashboard_and_brief_still_get_only_today(self):
        self.assertEqual(
            apple_calendar.get_todays_events(), {"date": "2030-05-15", "events": []}
        )
        self.assertEqual(self.days_asked_for(), (WEDNESDAY, 1))


if __name__ == "__main__":
    unittest.main()
