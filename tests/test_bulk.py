import unittest
from collector.bulk import website_url, dataset_candidate, discover_dataset, profile_links, published_websites, select_companies, SOURCES

class BulkTests(unittest.TestCase):
    def test_website_validation(self):
        self.assertEqual(website_url("www.example.com/jobs"), "https://www.example.com")
        for url in ["https://linkedin.com/company/a", "http://127.0.0.1", "https://user@example.com", "https://example.com:123", "https://jobs.lever.co/acme", "not a website"]:
            self.assertIsNone(website_url(url))

    def test_dataset_lead(self):
        row = {"startup_name":"A", "website":"example.com", "city":"Bengaluru", "state":"Karnataka"}
        self.assertEqual(dataset_candidate(row)["name"], "A")
        self.assertIsNone(dataset_candidate({**row, "city":"Mysuru"}))
        self.assertIsNotNone(dataset_candidate({**row, "city":"Mysuru", "industries":["Enterprise Software"]}))
        self.assertIsNone(dataset_candidate({**row, "website":None}))

    def test_cursor(self):
        calls = []
        def fetch(url, as_json=False):
            calls.append(url)
            return {"rows":[{"row":{"startup_name":"A", "website":"example.com", "city":"Bengaluru", "state":"Karnataka"}}], "num_rows_total":1}, url
        found, state, errors = discover_dataset(fetch, {}, 5)
        self.assertEqual(len(found), 1)
        self.assertEqual(state["offset"], 1)
        self.assertIn("complete_at", state)
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 1)
        discover_dataset(fetch, state, 5)
        self.assertEqual(len(calls), 1)

    def test_explicit_website_only(self):
        s = SOURCES[0]
        url = "https://kalaari.com/portfolio/acme"
        markup = '<h1>Acme</h1><a href="https://example.com">Website</a><a href="https://unrelated.com">News</a>'
        self.assertEqual(published_websites(markup, url, s)[0]["website"], "https://example.com")
        self.assertEqual(published_websites('<a href="https://unrelated.com">News</a>', url, s), [])
        self.assertEqual(profile_links('<a href="/portfolio/acme">Acme</a><a href="/team/a">Team</a>', s["url"], s), [url])

    def test_queue_reserves_refresh(self):
        now = "2026-11-28T00:00:00+00:00"
        companies = [{"id":str(i),"name":str(i),"location":"Bengaluru"} for i in range(10)]
        companies += [{"id":"active","name":"Active","last_attempt":"2026-11-26T00:00:00+00:00"},
                      {"id":"fresh","name":"Fresh","last_attempt":"2026-11-28T00:00:00+00:00"}]
        selected = select_companies(companies, [{"company_id":"active","status":"open"}], now, 4)
        self.assertEqual(len(selected), 4)
        self.assertIn("active", [c["id"] for c in selected])
        self.assertNotIn("fresh", [c["id"] for c in selected])
