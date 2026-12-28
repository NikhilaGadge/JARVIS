import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import job_search
from errors import ToolError

TODAY = date(2030, 5, 15)
YESTERDAY = date(2030, 5, 14)


def make_job(company, **changes):
    """Return an open, undecided job found long ago, with any changes applied."""
    job = dict.fromkeys(job_search.COLUMNS, "")
    job |= {
        "Date found": "2030-04-01",
        "Title": "Widget Analyst",
        "Company": company,
        "Fit (1-10)": "5",
        "Open status": "Open",
        "Link": f"https://jobs.example/{company}",
        "Status": "Not yet",
    }
    return job | changes


def make_rows(*jobs):
    columns = job_search.COLUMNS
    return [list(columns), *([job[name] for name in columns] for job in jobs)]


class ParseJobsTest(unittest.TestCase):
    def test_finds_columns_by_heading_in_any_order(self):
        rows = [row[::-1] for row in make_rows(make_job("Acme"))]
        self.assertEqual(job_search.parse_jobs(rows), [make_job("Acme")])

    def test_fills_short_rows_and_skips_blank_ones(self):
        rows = [list(job_search.COLUMNS), ["2030-05-01", " Tester "], [], ["", ""]]
        jobs = job_search.parse_jobs(rows)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["Title"], "Tester")
        self.assertEqual(jobs[0]["Notes"], "")

    def test_names_a_missing_column(self):
        with self.assertRaisesRegex(ToolError, "no column called Date found"):
            job_search.parse_jobs([["Title", "Company"]])
        with self.assertRaises(ToolError):
            job_search.parse_jobs([])


class FieldsTest(unittest.TestCase):
    def test_company_name_drops_notes(self):
        for text in ("Acme", "Acme (via agency)", "Acme – remote", "Acme\nUrgent"):
            with self.subTest(text):
                self.assertEqual(job_search.company_name(make_job(text)), "Acme")
        self.assertEqual(job_search.company_name(make_job("Foo-Bar")), "Foo-Bar")
        self.assertEqual(job_search.company_name(make_job("")), "Widget Analyst")

    def test_fit_score(self):
        for text, score in {"8": 8, "7,5": 7.5, "7.5/10": 7.5, "": 0, "?": 0}.items():
            with self.subTest(text):
                job = make_job("Acme", **{"Fit (1-10)": text})
                self.assertEqual(job_search.fit_score(job), score)

    def test_auto_notes_dates_later_than_today_are_from_last_year(self):
        job = make_job("Acme", Notes="Mine [auto 10.12.] Hello [auto 14.5.] Call us")
        self.assertEqual(
            job_search.auto_notes(job, TODAY),
            [(date(2029, 12, 10), " Hello "), (YESTERDAY, " Call us")],
        )


class SummariseTest(unittest.TestCase):
    def test_without_a_baseline_looks_back_to_yesterday(self):
        jobs = [
            make_job("Acme", **{"Date found": "2030-05-14"}),
            make_job("Globex", **{"Date found": "2030-05-13"}),
            make_job("Initech", Status="Rejected", **{"Status date": "2030-05-15"}),
            make_job("Hooli", Status="Rejected", **{"Status date": "2030-05-01"}),
        ]
        result = job_search.summarise(jobs, TODAY, None)
        self.assertEqual(result["since"], "2030-05-14")
        self.assertEqual(result["new_jobs_found"], 1)
        self.assertEqual(result["new_rejections"], ["Initech"])

    def test_with_a_baseline_reports_only_changes(self):
        jobs = [
            make_job("Acme", Status="Interview", **{"Applied on": "2030-05-01"}),
            make_job("Globex", Status="Rejected", **{"Applied on": "2030-05-02"}),
            make_job("Initech", Status="Rejected"),
            make_job("Hooli"),
        ]
        snapshot = {
            job_search.job_key(jobs[0]): ["applied", 0],
            job_search.job_key(jobs[1]): ["applied", 0],
            job_search.job_key(jobs[2]): ["rejected", 0],
        }
        result = job_search.summarise(jobs, TODAY, (date(2030, 5, 10), snapshot))
        self.assertEqual(result["since"], "2030-05-10")
        self.assertEqual(result["new_jobs_found"], 1)
        self.assertEqual(result["total_applied"], 2)
        self.assertEqual(result["new_rejections"], ["Globex"])
        self.assertEqual(result["new_replies"], ["Acme"])
        self.assertEqual(
            result["waiting_for_user"]["replies_to_handle"], ["Acme (Interview)"]
        )

    def test_confirmation_emails_are_not_replies(self):
        jobs = [
            make_job("Acme", Status="Applied", Notes="[auto 15.5.] Eingangsbestätigung"),
            make_job("Globex", Status="Applied", Notes="[auto 15.5.] Asked for a call"),
        ]
        result = job_search.summarise(jobs, TODAY, None)
        self.assertEqual(result["new_replies"], ["Globex"])

    def test_names_the_best_open_jobs(self):
        def scored(company, fit, **changes):
            return make_job(company, **{"Fit (1-10)": fit, **changes})

        jobs = [
            scored("Acme", "7"),
            scored("Globex", "8", **{"Date found": "2030-04-01"}),
            scored("Initech", "8", **{"Date found": "2030-04-20"}),
            scored("Hooli", "9"),
            scored("Too Low", "6.5"),
            scored("Shut", "10", **{"Open status": "CLOSED 1 May"}),
            scored("Unsure", "10", **{"Open status": "Unverified"}),
            scored("Sent", "10", Status="Applied"),
        ]
        waiting = job_search.summarise(jobs, TODAY, None)["waiting_for_user"]
        self.assertEqual(waiting["good_fit_open_jobs"], 4)
        self.assertEqual(
            [job["company"] for job in waiting["best_open_jobs"]],
            ["Hooli", "Initech", "Globex"],
        )


class StateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state_file = Path(folder.name, "state.json")
        patcher = patch.object(job_search, "STATE_FILE", self.state_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_second_check_in_a_day_keeps_the_earlier_baseline(self):
        earlier = (YESTERDAY, {"a": ["applied", 0]})
        job_search.save_state(earlier, TODAY, {"a": ["rejected", 0]})
        self.assertEqual(job_search.load_baseline(TODAY), earlier)

    def test_missing_or_damaged_state_is_ignored(self):
        self.assertIsNone(job_search.load_baseline(TODAY))
        self.state_file.write_text("not json", encoding="utf-8")
        self.assertIsNone(job_search.load_baseline(TODAY))


if __name__ == "__main__":
    unittest.main()
