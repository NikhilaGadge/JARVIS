"""Open tasks from the To-Do tab of the Job Search Tracker. Read-only."""

import re

from assistant import demo
from assistant.errors import ToolError
from assistant.sources.sheets import fetch_rows

TOP = 3  # tasks named in the brief; the rest are only counted
NOT_DONE = {"", "false", "no", "n", "0"}

LEAD_IN = r"(?:\b(?:on|at|via|see)\s+)?"  # as in "ring on 01632 ..."
LINK = re.compile(
    LEAD_IN + r"(?:\S+@\S+\.\w+"  # email addresses
    r"|(?:https?://|www\.)\S+"
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,}/\S*)",  # example.com/page
    re.IGNORECASE,
)
# Dates and year ranges look like phone numbers, so they are told apart first.
DATE = (
    r"\b(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2})"
    r"|(?:19|20)\d\d ?[-–/] ?(?:19|20)\d\d)(?![\d-])"
)
DATE_OR_PHONE = re.compile(
    rf"(?P<date>{DATE})|{LEAD_IN}(?!{DATE})(?:\+|\b|\()\d(?:[\s()/.–-]*\d){{6,}}",
    re.IGNORECASE,
)


def clean(task):
    """Remove links, email addresses and phone numbers from a task."""
    text = LINK.sub(" ", task)
    text = DATE_OR_PHONE.sub(lambda m: m["date"] or " ", text)
    text = re.sub(r"\(\W*\)|\[\W*\]", " ", text)  # brackets left empty
    text = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(text.split()))
    return text.strip(" ,;:-–—")


def shorten(task, words=8):
    """Cut a task to its first few words, for when the model can't reword it."""
    start = re.split(r"\s[-–—]\s|\s*[(;:]", task, maxsplit=1)[0] or task
    return " ".join(start.split()[:words]).strip(" ,.;:")


def parse_tasks(rows):
    """Return the text of every open task. The ID column is never used."""
    header = [cell.strip() for cell in rows[0]] if rows else []
    for name in ("Task", "Done"):
        if name not in header:
            raise ToolError(f"The to-do list has no column called {name}.")
    task_at, done_at = header.index("Task"), header.index("Done")
    tasks = []
    for row in rows[1:]:
        task = row[task_at].strip() if len(row) > task_at else ""
        done = row[done_at].strip().casefold() if len(row) > done_at else ""
        if task and done in NOT_DONE:
            tasks.append(task)
    return tasks


def get_open_tasks(limit=TOP):
    """Return how many tasks are open and the first few, safe to read aloud.

    A limit of None returns them all.
    """
    if demo.ACTIVE:
        return demo.get_open_tasks(limit)
    tasks = parse_tasks(fetch_rows("To-Do", "A:Z"))
    top = [clean(task) or "something saved only as a link" for task in tasks[:limit]]
    return {"open": len(tasks), "top": top}


def get_to_do_list():
    """Return every open task, in the order of the sheet."""
    tasks = get_open_tasks(limit=None)
    return {"open": tasks["open"], "tasks": tasks["top"]}
