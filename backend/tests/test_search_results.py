import sqlite3
import tempfile
import unittest
from concurrent.futures import Future
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app import db, main, providers, runner
from app.config import settings
from app.main import create_search, get_search
from app.schemas import SearchParams
from app.tools import (
    _is_client_seeking_freelancer,
    _is_self_promoting_freelancer,
    build_tools,
)


class SearchResultTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database_path = db.settings.database_path
        db.settings.database_path = str(Path(self.temp_dir.name) / "test.db")
        db.init_db()

    def tearDown(self):
        db.settings.database_path = self.previous_database_path
        self.temp_dir.cleanup()

    def test_config_reports_provider_availability(self):
        config = main.config()

        self.assertEqual(
            set(config),
            {"llm", "discovery", "apollo", "hunter", "model"},
        )

    def test_paged_search_response_is_limited_and_reports_total(self):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        for index in range(25):
            db.insert_lead(
                search_id,
                {
                    "linkedin_url": f"https://www.linkedin.com/in/person-{index}",
                    "full_name": f"Person {index}",
                    "kind": "person",
                },
            )
        db.update_search(search_id, status="done")

        result = get_search(
            search_id,
            page=2,
            page_size=20,
            q="",
            kind="all",
            contact_only=False,
        )

        self.assertEqual(len(result["leads"]), 5)
        self.assertEqual(result["pagination"], {
            "page": 2,
            "page_size": 20,
            "total": 25,
            "pages": 2,
        })

    def test_running_search_does_not_load_results_before_agents_finish(self):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        db.insert_lead(
            search_id,
            {
                "linkedin_url": "https://www.linkedin.com/in/in-progress",
                "full_name": "In Progress",
            },
        )

        result = get_search(
            search_id,
            page=1,
            page_size=20,
            q="",
            kind="all",
            contact_only=False,
        )

        self.assertEqual(result["leads"], [])
        self.assertEqual(result["pagination"]["total"], 0)

    def test_existing_database_migrates_job_metadata_columns(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute(
                "CREATE TABLE leads (id INTEGER PRIMARY KEY, search_id TEXT, linkedin_url TEXT)"
            )
            db._migrate(connection)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(leads)")}
        finally:
            connection.close()
        self.assertIn("applicant_count", columns)
        self.assertIn("application_status", columns)

    def test_lead_and_log_indexes_support_paged_search_queries(self):
        with db.conn() as connection:
            lead_indexes = {row["name"] for row in connection.execute("PRAGMA index_list(leads)")}
            log_indexes = {row["name"] for row in connection.execute("PRAGMA index_list(logs)")}

        self.assertIn("idx_leads_search_kept_score", lead_indexes)
        self.assertIn("idx_logs_search_id_id", log_indexes)

    def test_search_history_aggregates_lead_stats_without_per_search_queries(self):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        db.insert_lead(
            search_id,
            {
                "linkedin_url": "https://www.linkedin.com/in/history-person",
                "full_name": "History Person",
            },
        )

        with patch.object(db, "stats", side_effect=AssertionError("per-search stats query")):
            searches = db.list_searches()

        self.assertEqual(searches[0]["id"], search_id)
        self.assertEqual(searches[0]["stats"], {
            "found": 1,
            "with_email": 0,
            "with_phone": 0,
            "enriched": 0,
        })

    def test_create_search_rejects_when_runner_queue_is_full(self):
        with (
            patch.object(main.settings, "gemini_api_key", "test-key"),
            patch.object(main.providers, "has_discovery", return_value=True),
            patch.object(main.runner, "submit", return_value=False),
        ):
            with self.assertRaises(HTTPException) as raised:
                create_search(SearchParams(mode="business", roles=["CTO"]))

        self.assertEqual(raised.exception.status_code, 503)
        self.assertEqual(db.list_searches(), [])

    def test_runner_releases_capacity_after_submitted_job_finishes(self):
        future = Future()
        slots = Mock()
        slots.acquire.return_value = True
        executor = Mock()
        executor.submit.return_value = future

        with patch.object(runner, "_slots", slots), patch.object(runner, "_executor", executor):
            self.assertTrue(runner.submit("search-id"))
            slots.release.assert_not_called()
            future.set_result(None)

        slots.acquire.assert_called_once_with(blocking=False)
        slots.release.assert_called_once_with()

    def test_runner_rejects_submission_when_at_capacity(self):
        slots = Mock()
        slots.acquire.return_value = False
        executor = Mock()

        with patch.object(runner, "_slots", slots), patch.object(runner, "_executor", executor):
            self.assertFalse(runner.submit("search-id"))

        slots.acquire.assert_called_once_with(blocking=False)
        executor.submit.assert_not_called()

    def test_contact_required_search_keeps_leads_when_no_contact_was_found(self):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        for index in range(3):
            db.insert_lead(
                search_id,
                {
                    "linkedin_url": f"https://www.linkedin.com/in/no-contact-{index}",
                    "full_name": f"Person {index}",
                },
            )

        runner._finalize(
            search_id,
            SearchParams(mode="business", roles=["CTO"], require_contact=True),
        )

        self.assertEqual(len(db.get_leads(search_id)), 3)
        self.assertTrue(any("keeping discovered results" in log["message"] for log in db.get_logs(search_id)))

    @patch("app.providers._post")
    def test_closed_jobs_are_removed_and_applicant_metadata_is_parsed(self, post):
        response = Mock()
        response.json.return_value = {
            "organic": [
                {
                    "title": "Engineer - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/engineer-1",
                    "snippet": "Actively hiring · 25 applicants · Location: Remote",
                    "date": "2 days ago",
                },
                {
                    "title": "Designer - Example | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/designer-2",
                    "snippet": "No longer accepting applications",
                    "date": "2 days ago",
                },
            ]
        }
        post.return_value = response
        with patch.object(providers.settings, "serper_api_key", "test-key"):
            results = providers.serper_search("site:linkedin.com/jobs/view engineer")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["application_status"], "open")
        self.assertEqual(results[0]["applicant_count"], "25")

    @patch("app.providers._post")
    def test_job_results_are_limited_to_one_through_fourteen_days_old(self, post):
        response = Mock()
        response.json.return_value = {
            "organic": [
                {
                    "title": "One-day role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/one-day",
                    "snippet": "Actively hiring",
                    "date": "1 day ago",
                },
                {
                    "title": "Two-week role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/two-weeks",
                    "snippet": "Actively hiring",
                    "date": "14 days ago",
                },
                {
                    "title": "Today role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/today",
                    "snippet": "Actively hiring",
                    "date": "today",
                },
                {
                    "title": "Old role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/old",
                    "snippet": "Actively hiring",
                    "date": "15 days ago",
                },
                {
                    "title": "Undated role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/undated",
                    "snippet": "Actively hiring",
                },
                {
                    "title": "Snippet-dated role - Acme | LinkedIn",
                    "link": "https://www.linkedin.com/jobs/view/snippet-dated",
                    "snippet": "Posted 7 days ago · Actively hiring",
                },
            ]
        }
        post.return_value = response
        today = date.today()
        query = "site:linkedin.com/jobs/view engineer after:2020-01-01 before:2020-01-02"

        with patch.object(providers.settings, "serper_api_key", "test-key"):
            results = providers.serper_search(query)

        self.assertEqual(
            [lead["linkedin_url"] for lead in results],
            [
                "https://www.linkedin.com/jobs/view/one-day",
                "https://www.linkedin.com/jobs/view/two-weeks",
                "https://www.linkedin.com/jobs/view/snippet-dated",
            ],
        )
        sent_query = post.call_args.kwargs["json"]["q"]
        self.assertIn(f"after:{(today - timedelta(days=15)).isoformat()}", sent_query)
        self.assertIn(f"before:{today.isoformat()}", sent_query)
        self.assertNotIn("after:2020-01-01", sent_query)

    @patch("app.providers._get")
    def test_hunter_email_finder_accepts_linkedin_profile_url(self, get):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "data": {
                "email": "person@example.com",
                "phone_number": "+123456789",
                "verification": {"status": "valid"},
            }
        }
        get.return_value = response
        profile_url = "https://www.linkedin.com/in/test-person"

        with patch.object(settings, "hunter_api_key", "test-key"):
            result = providers.hunter_find(linkedin_url=profile_url)

        get.assert_called_once_with(
            "https://api.hunter.io/v2/email-finder",
            params={"api_key": "test-key", "linkedin_handle": profile_url},
        )
        self.assertEqual(result["email"], "person@example.com")
        self.assertEqual(result["phone"], "+123456789")
        self.assertEqual(result["contact_source"], "hunter")

    @patch("app.providers._get")
    def test_hunter_profile_lookup_keeps_name_and_company_fallback(self, get):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"data": {}}
        get.return_value = response
        profile_url = "https://www.linkedin.com/in/test-person"

        with patch.object(settings, "hunter_api_key", "test-key"):
            result = providers.hunter_find(
                "Test Person",
                company="Example Inc",
                linkedin_url=profile_url,
            )

        get.assert_called_once_with(
            "https://api.hunter.io/v2/email-finder",
            params={
                "api_key": "test-key",
                "linkedin_handle": profile_url,
                "first_name": "Test",
                "last_name": "Person",
                "company": "Example Inc",
            },
        )
        self.assertEqual(result, {})

    def test_freelancer_search_keeps_clients_not_self_promoting_profiles(self):
        client = {
            "title": "Founder",
            "snippet": "Looking for a freelance developer to help with a project",
        }
        freelancer = {
            "title": "Freelance developer",
            "snippet": "Available for new projects",
        }

        self.assertTrue(_is_client_seeking_freelancer(client))
        self.assertTrue(_is_self_promoting_freelancer(freelancer))
        self.assertFalse(_is_client_seeking_freelancer(freelancer))

    @patch("app.providers.hunter_find")
    def test_enrichment_tool_persists_returned_email_and_phone(self, hunter_find):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        db.insert_lead(
            search_id,
            {
                "linkedin_url": "https://www.linkedin.com/in/contact-test",
                "full_name": "Test Contact",
            },
        )
        hunter_find.return_value = {
            "email": "person@example.com",
            "phone": "+123456789",
            "contact_source": "hunter",
        }
        params = SearchParams(mode="business", roles=["CTO"])
        tools = build_tools(search_id, params)

        with patch.object(settings, "hunter_api_key", "test-key"):
            tools["enrich_prospects"].func()

        lead = db.get_leads(search_id)[0]
        self.assertEqual(lead["email"], "person@example.com")
        self.assertEqual(lead["phone"], "+123456789")
        self.assertEqual(lead["contact_source"], "hunter")
        self.assertEqual(lead["enriched"], 1)
        hunter_find.assert_called_once_with(
            "Test Contact",
            domain="",
            company="",
            linkedin_url="https://www.linkedin.com/in/contact-test",
        )

    @patch("app.providers.hunter_find")
    def test_post_enrichment_uses_author_profile_url(self, hunter_find):
        search_id = db.create_search({"mode": "business", "roles": ["CTO"]})
        author_url = "https://www.linkedin.com/in/post-author"
        db.insert_lead(
            search_id,
            {
                "linkedin_url": "https://www.linkedin.com/posts/post-author_update",
                "author_url": author_url,
                "full_name": "Post Author",
                "kind": "post",
            },
        )
        hunter_find.return_value = {"email": "author@example.com", "contact_source": "hunter"}
        tools = build_tools(search_id, SearchParams(mode="business", roles=["CTO"]))

        with patch.object(settings, "hunter_api_key", "test-key"):
            tools["enrich_prospects"].func()

        hunter_find.assert_called_once_with(
            "Post Author",
            domain="",
            company="",
            linkedin_url=author_url,
        )
        self.assertEqual(db.get_leads(search_id)[0]["email"], "author@example.com")


if __name__ == "__main__":
    unittest.main()
