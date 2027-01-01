"""Demo mode: invented data in place of the user's own, for recording videos.

"--demo" on the command line turns it on before anything else is loaded. The
calendar, to-do list and job tracker then answer from demo_data.json, and never
from the real ones, even if that file is missing.
"""

import json
import sys
from datetime import date, timedelta
from functools import cache
from pathlib import Path

from assistant.errors import ToolError

ACTIVE = "--demo" in sys.argv[1:]
DATA_FILE = Path(__file__).with_name("demo_data.json")


def forbid_real_data():
    """Stop anything that is about to contact the user's own accounts."""
    if ACTIVE:
        raise ToolError("Real data is turned off in demo mode.")


def check(data):
    """Raise an error if anything that the demo needs is missing."""
    jobs = data["jobs"]
    filled = [data["name"], data["city"], data["events"], data["tasks"], jobs["open_jobs"]]
    for event in data["events"]:
        filled += [event["title"], event.get("all_day") or event["start"]]
    filled.append(data["later_events"])
    for event in data["later_events"]:
        filled += [event["title"], event.get("all_day") or event["start"]]
        filled.append(int(event["in_days"]) > 0)
    for job in jobs["open_jobs"]:
        filled += [job["title"], job["company"], float(job["fit"])]
        days_ago(job["found_days_ago"])
    if not all(filled):
        raise ValueError("something is blank")
    days_ago(jobs["since_days_ago"])
    for name in (
        "new_jobs_found", "total_applied", "new_rejections", "new_replies",
        "replies_to_handle", "ready_to_send",
    ):
        jobs[name]  # raises KeyError


@cache
def load():
    """Return the demo data, or explain what is wrong with it."""
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        check(data)
        return data
    except OSError:
        problem = "is missing"
    except KeyError as e:
        problem = f"has no {e}"
    except (ValueError, TypeError, AttributeError) as e:
        problem = f"can't be used: {e}"
    raise ToolError(
        f"Demo mode can't start, because {DATA_FILE.name} {problem}. "
        "Your real data is never used instead."
    )


def days_ago(days):
    return (date.today() - timedelta(days=days)).isoformat()


def events_on(day):
    """Return the demo events of a date, for read_days in apple_calendar.py."""
    ahead = (day - date.today()).days
    if ahead == 0:
        return [dict(event) for event in load()["events"]]
    return [
        {key: value for key, value in event.items() if key != "in_days"}
        for event in load()["later_events"]
        if event["in_days"] == ahead
    ]


# Each of these returns what the real function of the same name does.


def get_open_tasks(limit):
    tasks = load()["tasks"]
    return {"open": len(tasks), "top": tasks[:limit]}


def get_job_search():
    jobs = load()["jobs"]
    best_first = sorted(jobs["open_jobs"], key=lambda job: job["fit"], reverse=True)
    open_jobs = [
        {
            "id": f"{job['company']}|{job['title']}",
            "title": job["title"],
            "company": job["company"],
            "fit": float(job["fit"]),
            "found": days_ago(job["found_days_ago"]),
        }
        for job in best_first
    ]
    return {
        "since": days_ago(jobs["since_days_ago"]),
        "new_jobs_found": jobs["new_jobs_found"],
        "total_applied": jobs["total_applied"],
        "new_rejections": list(jobs["new_rejections"]),
        "new_replies": list(jobs["new_replies"]),
        "waiting_for_user": {
            "replies_to_handle": list(jobs["replies_to_handle"]),
            "ready_to_send": list(jobs["ready_to_send"]),
            "jobs_to_decide_on": max(len(open_jobs) - len(jobs["ready_to_send"]), 0),
            "good_fit_open_jobs": len(open_jobs),
            "best_open_jobs": [
                {"company": job["company"], "fit": job["fit"]} for job in open_jobs
            ],
        },
        "open_jobs": open_jobs,
    }
