import json
import unittest
from unittest.mock import patch

from assistant import tools
from assistant.errors import ToolError
from assistant.sources import todo

ROWS = [
    ["ID", "Task", "Done"],
    ["T-901", "Polish the trombone", "FALSE"],
    ["T-902", "Feed the dragon", "TRUE"],
    ["T-903", "", "FALSE"],
    ["T-904"],
    [],
    ["T-905", "Ring Pat on +44 1632 960 123 about cake", ""],
    ["T-906", "Read https://example.com/a?b=1 (by 2030-05-20)", "FALSE"],
    ["T-907", "Alphabetise the spoons", "FALSE"],
]


class TodoTest(unittest.TestCase):
    def test_counts_open_tasks_and_returns_the_first_three(self):
        with patch.object(todo, "fetch_rows", return_value=ROWS):
            tasks = todo.get_open_tasks()
        self.assertEqual(
            tasks,
            {
                "open": 4,
                "top": [
                    "Polish the trombone",
                    "Ring Pat about cake",
                    "Read (by 2030-05-20)",
                ],
            },
        )
        self.assertNotIn("T-9", str(tasks))

    def test_can_return_every_task(self):
        with patch.object(todo, "fetch_rows", return_value=ROWS):
            tasks = todo.get_open_tasks(limit=None)
        self.assertEqual(len(tasks["top"]), 4)

    def test_the_model_gets_the_whole_list_without_contact_details(self):
        with patch.object(todo, "fetch_rows", return_value=ROWS):
            result = json.loads(tools.run_tool("get_to_do_list", "{}"))
        self.assertEqual(
            result,
            {
                "open": 4,
                "tasks": [
                    "Polish the trombone", "Ring Pat about cake",
                    "Read (by 2030-05-20)", "Alphabetise the spoons",
                ],
            },
        )

    def test_a_task_that_is_only_a_link(self):
        rows = [["Task", "Done"], ["https://example.com/x", "FALSE"]]
        with patch.object(todo, "fetch_rows", return_value=rows):
            self.assertEqual(
                todo.get_open_tasks()["top"], ["something saved only as a link"]
            )

    def test_clean_removes_contact_details(self):
        for text in (
            "Call 01632 960123", "Call (01632) 960-123", "Call +441632960123",
            "Call pat@example.com", "Call www.example.com", "Call example.com/pat",
        ):
            with self.subTest(text):
                self.assertEqual(todo.clean(text), "Call")

    def test_clean_keeps_dates_and_small_numbers(self):
        for text in ("Pay by 2030-05-20", "Pay on 20.05.2030", "Buy 12 eggs at 10:30",
                     "Label the jam from 2028-2029"):
            with self.subTest(text):
                self.assertEqual(todo.clean(text), text)

    def test_shorten(self):
        self.assertEqual(todo.shorten("Build a shed - oak, not pine"), "Build a shed")
        self.assertEqual(todo.shorten("a b c d e f g h i j"), "a b c d e f g h")

    def test_names_a_missing_column(self):
        with self.assertRaisesRegex(ToolError, "no column called Done"):
            todo.parse_tasks([["Task", "ID"]])


if __name__ == "__main__":
    unittest.main()
