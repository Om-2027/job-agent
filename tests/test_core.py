import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from job_agent.core import rank_chunks, score_match, split_into_chunks
from job_agent.browser_assistant import (
    fill_supported_fields,
    profile_key_for_field,
)
from job_agent.discovery import (
    fetch_ashby_jobs,
    fetch_greenhouse_jobs,
    fetch_lever_jobs,
    identify_job_portal,
    validate_public_job_url,
)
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

    def test_lever_response_is_normalized(self):
        payload = [
            {
                "id": "abc123",
                "text": "Data Engineer",
                "categories": {"location": "Remote"},
                "hostedUrl": "https://jobs.lever.co/acme/abc123",
                "descriptionPlain": "Build data pipelines.",
            }
        ]

        class FakeResponse(BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        with patch(
            "job_agent.discovery.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            result = fetch_lever_jobs("acme", region="eu")

        self.assertEqual(result[0]["id"], "lever:acme:abc123")
        self.assertEqual(result[0]["location"], "Remote")
        self.assertEqual(result[0]["description"], "Build data pipelines.")

    def test_ashby_response_is_normalized(self):
        payload = {
            "jobs": [
                {
                    "title": "Product Designer",
                    "location": "Hybrid",
                    "jobUrl": "https://jobs.ashbyhq.com/acme/123",
                    "applyUrl": "https://jobs.ashbyhq.com/acme/123/application",
                    "descriptionPlain": "Design product experiences.",
                }
            ]
        }

        class FakeResponse(BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.close()

        with patch(
            "job_agent.discovery.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            result = fetch_ashby_jobs("acme")

        self.assertEqual(result[0]["url"], payload["jobs"][0]["applyUrl"])
        self.assertEqual(result[0]["location"], "Hybrid")

    def test_job_urls_require_https_and_detect_known_portals(self):
        self.assertEqual(
            identify_job_portal("https://jobs.lever.co/acme/123"), "lever"
        )
        self.assertEqual(
            identify_job_portal("https://jobs.ashbyhq.com/acme/123"), "ashby"
        )
        self.assertEqual(
            identify_job_portal("https://jobs.example.com/123"), "unknown"
        )
        with self.assertRaises(ValueError):
            validate_public_job_url("http://jobs.lever.co/acme/123")
        with self.assertRaises(ValueError):
            validate_public_job_url("https://localhost/apply")
        with self.assertRaises(ValueError):
            validate_public_job_url("https://127.0.0.1/apply")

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
        self.assertEqual(result[0]["description"], "Python and SQL")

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
                        "url": "https://boards.greenhouse.io/acme/jobs/123",
                        "description": "Python engineer",
                    }
                ]
            )
            store.update_application("greenhouse:acme:123", "reviewed", "Check role")
            job = store.list_jobs()[0]
            self.assertEqual(job["status"], "reviewed")
            self.assertEqual(job["notes"], "Check role")
            queue_item = store.list_job_queue()[0]
            self.assertEqual(queue_item["portal"], "greenhouse")
            self.assertEqual(queue_item["status"], "queued")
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

    def test_job_queue_flags_unknown_portals_and_preserves_review_state(self):
        store = Store(":memory:")
        try:
            lever_link, created = store.add_job_link(
                "https://jobs.lever.co/acme/123", title="Engineer"
            )
            self.assertTrue(created)
            self.assertEqual(lever_link["portal"], "lever")
            self.assertEqual(lever_link["status"], "queued")

            unknown_link, _ = store.add_job_link(
                "https://jobs.example.com/roles/1", source="manual"
            )
            self.assertEqual(unknown_link["status"], "needs_review")
            duplicate, created_again = store.add_job_link(
                "https://jobs.lever.co/acme/123"
            )
            self.assertFalse(created_again)
            self.assertEqual(duplicate["id"], lever_link["id"])
            with self.assertRaises(ValueError):
                store.add_job_link("http://jobs.example.com/roles/1")

            store.update_job_queue(lever_link["id"], "reviewed", "Looks relevant")
            queued = {item["id"]: item for item in store.list_job_queue()}
            self.assertEqual(queued[lever_link["id"]]["status"], "reviewed")
            self.assertEqual(queued[lever_link["id"]]["notes"], "Looks relevant")
        finally:
            store.close()

    def test_applicant_profile_is_saved_locally(self):
        store = Store(":memory:")
        try:
            store.save_applicant_profile(
                "Ada",
                "Lovelace",
                "ada@example.com",
                "+1 555 0100",
                "London",
                "https://www.linkedin.com/in/ada",
                "https://ada.example.com",
            )
            profile = store.get_applicant_profile()
            self.assertEqual(profile["full_name"], "Ada Lovelace")
            self.assertEqual(profile["email"], "ada@example.com")
            self.assertEqual(profile["city"], "London")
            with self.assertRaises(ValueError):
                store.save_applicant_profile(linkedin_url="http://linkedin.com/in/ada")
        finally:
            store.close()

    def test_profile_field_matching_is_conservative(self):
        supported_fields = [
            ({"type": "text", "label": "First name"}, "first_name"),
            ({"type": "text", "autocomplete": "family-name"}, "last_name"),
            ({"type": "text", "label": "Full name"}, "full_name"),
            ({"type": "email", "label": "Email address"}, "email"),
            ({"type": "tel", "label": "Telephone"}, "phone"),
            ({"type": "text", "label": "City"}, "city"),
            (
                {"type": "url", "label": "LinkedIn profile"},
                "linkedin_url",
            ),
            (
                {"type": "url", "label": "Portfolio website"},
                "website_url",
            ),
        ]
        for field, expected_key in supported_fields:
            with self.subTest(field=field):
                self.assertEqual(profile_key_for_field(field), expected_key)

        unsupported_fields = [
            {"type": "checkbox", "label": "I agree to the terms"},
            {"type": "password", "label": "Password"},
            {"type": "text", "label": "Are you authorized to work?"},
            {"type": "text", "label": "Do you require sponsorship?"},
            {"type": "text", "label": "Describe your experience"},
            {"type": "email", "placeholder": "Email"},
        ]
        for field in unsupported_fields:
            with self.subTest(field=field):
                self.assertIsNone(profile_key_for_field(field))

    @unittest.skipUnless(
        importlib.util.find_spec("playwright"),
        "Playwright is installed in CI for the autofill unit test",
    )
    def test_autofill_uses_profile_values_and_preserves_existing_fields(self):
        class FakeElement:
            def __init__(self, attributes, value=""):
                self.attributes = attributes
                self.value = value
                self.filled_value = None

            def is_visible(self):
                return True

            def is_disabled(self):
                return False

            def evaluate(self, _script):
                return self.attributes

            def input_value(self):
                return self.value

            def fill(self, value):
                self.filled_value = value

        class FakeLocator:
            def __init__(self, elements):
                self.elements = elements

            def count(self):
                return len(self.elements)

            def nth(self, index):
                return self.elements[index]

        class FakePage:
            def __init__(self, elements):
                self.elements = elements

            def locator(self, _selector):
                return FakeLocator(self.elements)

        first_name = FakeElement(
            {"type": "text", "label": "First name"}
        )
        existing_email = FakeElement(
            {"type": "email", "label": "Email"}, value="old@example.com"
        )
        checkbox = FakeElement(
            {"type": "checkbox", "label": "I agree to the terms"}
        )
        page = FakePage([first_name, existing_email, checkbox])

        result = fill_supported_fields(
            page,
            {
                "first_name": "Ada",
                "email": "ada@example.com",
            },
        )

        self.assertEqual(first_name.filled_value, "Ada")
        self.assertIsNone(existing_email.filled_value)
        self.assertIsNone(checkbox.filled_value)
        self.assertEqual(result["filled"], ["First name"])
        self.assertEqual(result["skipped_existing"], 1)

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


@unittest.skipUnless(
    importlib.util.find_spec("streamlit"),
    "Streamlit is installed in CI for the app smoke test",
)
class StreamlitAppSmokeTests(unittest.TestCase):
    def test_app_renders_without_runtime_errors(self):
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parents[1] / "app.py"
        original_directory = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as temporary_directory:
                os.chdir(temporary_directory)
                result = AppTest.from_file(str(app_path)).run()
        finally:
            os.chdir(original_directory)
        self.assertFalse(result.exception)


if __name__ == "__main__":
    unittest.main()
