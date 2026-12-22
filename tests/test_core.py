import json
import unittest
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import patch

from job_agent.core import rank_chunks, score_match, split_into_chunks
from job_agent.discovery import fetch_greenhouse_jobs
from job_agent.reminders import due_for_reminder
from job_agent.store import Store


class CoreTests(unittest.TestCase):
    def test_score_match_handles_empty_role_terms(self):
        self.assertEqual(score_match("Python", "---"), (0, set(), set()))

    def test_score_match_reports_overlap_and_gaps(self):
        score, matched, missing = score_match(
            "Python Streamlit dashboard", "Build Python and Streamlit apps with SQL"
        )
        self.assertEqual(score, 40)
        self.assertEqual(matched, {"python", "streamlit"})
        self.assertEqual(missing, {"apps", "build", "sql"})

    def test_chunks_respect_maximum_word_count(self):
        chunks = split_into_chunks("one two three four five", max_words=2)
        self.assertEqual(chunks, ["one two", "three four", "five"])

    def test_retrieval_returns_cited_relevant_excerpt(self):
        results = rank_chunks(
            "semester start date",
            [
                {
                    "id": 3,
                    "name": "Academic calendar",
                    "content": "The semester starts on August 12. Exams begin in December.",
                },
                {
                    "id": 4,
                    "name": "Recipe notes",
                    "content": "Preheat the oven and bake for 20 minutes.",
                },
            ],
        )
        self.assertTrue(results)
        self.assertEqual(results[0]["source_name"], "Academic calendar")
        self.assertIn("Academic calendar (chunk 1)", results[0]["citation"])

    def test_greenhouse_slug_is_validated_before_request(self):
        with patch("job_agent.discovery.urlopen") as open_url:
            with self.assertRaises(ValueError):
                fetch_greenhouse_jobs("../other")
            open_url.assert_not_called()

    def test_greenhouse_rejects_malformed_job_list(self):
        class FakeResponse(BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        with patch(
            "job_agent.discovery.urlopen",
            return_value=FakeResponse(b'{"jobs": [{}]}'),
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid job"):
                fetch_greenhouse_jobs("acme")

    def test_greenhouse_response_is_normalized(self):
        payload = {
            "jobs": [
                {
                    "id": 123,
                    "title": "Engineer",
                    "location": {"name": "Remote"},
                    "absolute_url": "https://boards.greenhouse.io/acme/jobs/123",
                    "content": "<p>Python and SQL</p>",
                }
            ]
        }

        class FakeResponse(BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        with patch(
            "job_agent.discovery.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            result = fetch_greenhouse_jobs("acme")

        self.assertEqual(result[0]["id"], "greenhouse:acme:123")
        self.assertEqual(result[0]["location"], "Remote")
        self.assertEqual(result[0]["description"], " Python and SQL ")

    def test_store_tracks_jobs_and_application_status(self):
        store = Store(":memory:")
        try:
            store.upsert_jobs(
                [
                    {
                        "id": "greenhouse:acme:123",
                        "board": "acme",
                        "title": "Engineer",
                        "company": "acme",
                        "location": "Remote",
                        "url": "https://example.com/job",
                        "description": "Python engineer",
                    }
                ]
            )
            store.update_application("greenhouse:acme:123", "reviewed", "Check role")
            job = store.list_jobs()[0]
            self.assertEqual(job["status"], "reviewed")
            self.assertEqual(job["notes"], "Check role")
            with self.assertRaises(ValueError):
                store.update_application(job["id"], "auto-submit")
        finally:
            store.close()

    def test_study_tasks_require_timezone_and_can_be_completed(self):
        store = Store(":memory:")
        try:
            with self.assertRaises(ValueError):
                store.add_study_task("Exam", "2027-01-01T10:00:00")
            task_id = store.add_study_task(
                "Exam", "2027-01-01T10:00:00+00:00"
            )
            store.complete_study_task(task_id)
            self.assertEqual(store.list_study_tasks()[0]["status"], "done")
        finally:
            store.close()

    def test_reminders_include_due_soon_open_tasks_only(self):
        now = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
        tasks = [
            {"title": "Due soon", "due_at": "2027-01-02T00:00:00+00:00"},
            {
                "title": "Completed",
                "due_at": "2027-01-01T13:00:00+00:00",
                "status": "done",
            },
            {"title": "Later", "due_at": "2027-01-10T00:00:00+00:00"},
        ]
        due = due_for_reminder(tasks, now=now)
        self.assertEqual([task["title"] for task, _ in due], ["Due soon"])


if __name__ == "__main__":
    unittest.main()
