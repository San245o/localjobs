import unittest
from unittest.mock import Mock
from collector.browser import api_board_url, permitted_request, dynamic_candidate
from collector.run import crawl_company
from collector.core import uid
from unittest.mock import patch

C = {"id": uid("example.com"), "name": "Example", "website": "https://example.com", "careers_url": "https://example.com/careers"}

class BrowserPolicyTests(unittest.TestCase):
    def test_public_board_urls(self):
        self.assertEqual(api_board_url("https://api.ashbyhq.com/posting-api/job-board/acme"), "https://jobs.ashbyhq.com/acme")
        self.assertEqual(api_board_url("https://api.lever.co/v0/postings/acme?mode=json"), "https://jobs.lever.co/acme")
        self.assertIsNone(api_board_url("https://api.lever.co.evil.example/v0/postings/acme"))
        self.assertIsNone(api_board_url("https://api.lever.co/v0/private/acme"))

    def test_policy(self):
        site = C["website"]
        self.assertTrue(permitted_request("https://example.com/jobs.json", "GET", "xhr", site))
        self.assertTrue(permitted_request("https://api.lever.co/v0/postings/acme", "GET", "fetch", site))
        self.assertFalse(permitted_request("https://example.com/apply", "POST", "xhr", site))
        self.assertFalse(permitted_request("http://127.0.0.1/", "GET", "document", site))
        self.assertFalse(permitted_request("https://unknown.example/script.js", "GET", "script", site))
        self.assertFalse(permitted_request("https://example.com/image.jpg", "GET", "image", site))
        self.assertTrue(dynamic_candidate('<div id="root"></div><script src="/app.js"></script>'))
        self.assertFalse(dynamic_candidate("<p>Static page</p>"))

    @patch("collector.run.sitemap_links", return_value=([], []))
    @patch("collector.run.CrawlClient")
    def test_rendered_job_contact_and_persisted_link(self, client_class, sitemap):
        client_class.return_value.get.side_effect = lambda url: ('<div id="root"></div><script src="/app.js"></script>', url)
        browser = Mock()
        browser.render.return_value = ('<article><h2>AI Intern</h2><p>Bengaluru</p><p>Apply with CV to jobs@example.com</p></article><a href="/jobs/engineering">Jobs</a>', C["careers_url"], [])
        company, jobs, _ = crawl_company(C, "2026-11-28T00:00:00+00:00", browser)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(company["emails"][0]["address"], "jobs@example.com")
        self.assertEqual(company["browser_gain"]["jobs"], 1)
        self.assertEqual(company["browser_gain"]["contacts"], 1)
        self.assertEqual(company["browser_career_url"], "https://example.com/jobs/engineering")

    @patch("collector.run.CrawlClient")
    def test_blocked_site_never_rendered(self, client_class):
        client_class.return_value.get.side_effect = ValueError("Blocked by robots.txt")
        browser = Mock()
        crawl_company(C, "2026-11-28T00:00:00+00:00", browser)
        browser.render.assert_not_called()
