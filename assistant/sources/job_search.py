"""Read-only summary of the Job Search Tracker Google Sheet."""

import json
import re
from datetime import date, datetime, timedelta

from assistant import MAIN_FOLDER, demo
from assistant.errors import ToolError
from assistant.sources.sheets import fetch_rows

COLUMNS = (
    "Date found", "Title", "Company", "Fit (1-10)", "Open status", "Link",
    "CV + letter made", "Applied on", "Status", "Status date", "Notes",
)
# Any other status, such as "Interview", is treated as a reply needing action.
ROUTINE_STATUSES = {"", "not yet", "applied", "rejected", "closed", "posting closed"}
GOOD_FIT = 7  # lowest fit score worth naming
MAX_NAMED = 3  # open jobs named, best first; the rest are only counted
# Company cells can carry notes: "Name (note)" or "Name – note".
COMPANY_NOTE = re.compile(r"\s*[(\[\n]|\s+[–—-]\s")
# Email updates are logged in Notes as "[auto 10.12.] what happened".
AUTO_NOTE = re.compile(r"\[auto (\d{1,2})\.(\d{1,2})\.\]")
DEADLINE = re.compile(r"\bdeadline:?\s+(\d{1,2})\.(\d{1,2})\.(\d{4})", re.IGNORECASE)
NOT_A_REPLY = re.compile(r"Eingangsbestätigung|Absage|reject", re.IGNORECASE)

# What the sheet looked like at earlier checks, used to spot what is new.
STATE_FILE = MAIN_FOLDER / ".job_state.json"


def parse_jobs(rows):
    """Turn sheet rows into dictionaries, finding columns by their headings."""
    header = [cell.strip() for cell in rows[0]] if rows else []
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        raise ToolError(f"The job tracker has no column called {missing[0]}.")
    positions = {name: header.index(name) for name in COLUMNS}
    jobs = []
    for row in rows[1:]:
        job = {
            name: row[i].strip() if i < len(row) else ""
            for name, i in positions.items()
        }
        if job["Title"] or job["Company"]:
            jobs.append(job)
    return jobs


def parse_date(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def company_name(job):
    """Return the company without any notes, or the job title if it's blank."""
    return COMPANY_NOTE.split(job["Company"], maxsplit=1)[0].strip() or job["Title"]


def fit_score(job):
    match = re.match(r"\d+(?:[.,]\d+)?", job["Fit (1-10)"])
    return float(match[0].replace(",", ".")) if match else 0.0


def job_key(job):
    return job["Link"] or f"{job['Company']}|{job['Title']}|{job['Date found']}"


def auto_notes(job, today):
    """Return the (date, text) of each email update in a job's notes."""
    parts = AUTO_NOTE.split(job["Notes"])
    notes = []
    for day, month, text in zip(parts[1::3], parts[2::3], parts[3::3]):
        try:
            when = date(today.year, int(month), int(day))
            if when > today:  # written before New Year
                when = when.replace(year=today.year - 1)
        except ValueError:
            when = date.min
        notes.append((when, text))
    return notes


def is_undecided(job):
    """Tell whether a job is open and hasn't been applied for."""
    return job["Status"].casefold() in ("", "not yet") and not job[
        "Open status"
    ].upper().startswith("CLOSED")


def deadline_passed(job, today):
    """Tell whether the last deadline written in the job's text is over."""
    deadlines = []
    for day, month, year in DEADLINE.findall(f"{job['Open status']}\n{job['Notes']}"):
        try:
            deadlines.append(date(int(year), int(month), int(day)))
        except ValueError:
            pass  # a typing mistake in the sheet
    return bool(deadlines) and max(deadlines) < today


def by_fit(job):
    """Sort key: the best fit first, and the newest first among equals."""
    return fit_score(job), job["Date found"]


def list_open_jobs(jobs, today):
    """Return the jobs still open to the user, best first."""
    still_open = [
        job for job in jobs if is_undecided(job) and not deadline_passed(job, today)
    ]
    return [
        {
            "id": job_key(job),
            "title": job["Title"],
            "company": company_name(job),
            "fit": fit_score(job),
            "found": job["Date found"],
        }
        for job in sorted(still_open, key=by_fit, reverse=True)
    ]


def load_baseline(today):
    """Return (date, snapshot) of the last check before today, or None."""
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        checks = [(date.fromisoformat(day), jobs) for day, jobs in state.items()]
        return max((c for c in checks if c[0] < today), key=lambda c: c[0], default=None)
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def save_state(baseline, today, snapshot):
    # Keeping the earlier check means asking twice in a day gives the same news.
    state = {today.isoformat(): snapshot}
    if baseline:
        state[baseline[0].isoformat()] = baseline[1]
    try:
        STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass  # the next check falls back to dates in the sheet


def summarise(jobs, today, baseline):
    """Compare the jobs with the last check. Without one, look back to yesterday."""
    since = baseline[0] if baseline else today - timedelta(days=1)
    before = baseline[1] if baseline else {}
    new_jobs, rejections, replies = 0, [], []
    ready, undecided, responses, good_fits = [], 0, [], []

    def is_recent(text):
        return (parse_date(text) or date.min) >= since

    for job in jobs:
        company = company_name(job)
        status = job["Status"].casefold()
        old_status, old_notes = before.get(job_key(job), ("", 0))
        notes = auto_notes(job, today)
        if baseline:
            is_new = job_key(job) not in before
            changed = status != old_status
            fresh_notes = notes[old_notes:]
        else:
            is_new = is_recent(job["Date found"])
            changed = is_recent(job["Status date"])
            fresh_notes = [note for note in notes if note[0] >= since]

        new_jobs += is_new
        if status == "rejected" and changed:
            rejections.append(company)
        elif (status not in ROUTINE_STATUSES and changed) or any(
            not NOT_A_REPLY.search(text) for _, text in fresh_notes
        ):
            replies.append(company)

        if status not in ROUTINE_STATUSES:
            responses.append(f"{company} ({job['Status']})")
        elif is_undecided(job):
            if job["CV + letter made"].casefold().startswith("yes"):
                ready.append(company)
            else:
                undecided += 1
            verified = "unverified" not in job["Open status"].casefold()
            if verified and fit_score(job) >= GOOD_FIT:
                good_fits.append(job)

    good_fits.sort(key=by_fit, reverse=True)
    return {
        "since": since.isoformat(),
        "new_jobs_found": new_jobs,
        "total_applied": sum(parse_date(job["Applied on"]) is not None for job in jobs),
        "new_rejections": rejections,
        "new_replies": replies,
        "waiting_for_user": {
            "replies_to_handle": responses,
            "ready_to_send": ready,
            "jobs_to_decide_on": undecided,
            "good_fit_open_jobs": len(good_fits),
            "best_open_jobs": [
                {"company": company_name(job), "fit": fit_score(job)}
                for job in good_fits[:MAX_NAMED]
            ],
        },
    }


def get_job_search_summary():
    """Return the news and totals, without the list of open jobs."""
    summary = get_job_search()
    del summary["open_jobs"]
    return summary


def get_job_search():
    """Return the summary along with every job still open."""
    if demo.ACTIVE:
        return demo.get_job_search()  # without touching the state file
    jobs = parse_jobs(fetch_rows("Jobs", "A:R"))
    today = datetime.now().date()
    baseline = load_baseline(today)
    summary = summarise(jobs, today, baseline)
    snapshot = {
        job_key(job): [job["Status"].casefold(), len(auto_notes(job, today))]
        for job in jobs
    }
    save_state(baseline, today, snapshot)
    return {**summary, "open_jobs": list_open_jobs(jobs, today)}
