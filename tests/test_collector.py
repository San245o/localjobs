import unittest
from unittest.mock import patch

from collector.core import (eligibility, extract_emails, board_links, structured_jobs, html_jobs, make_job, merge_jobs, uid)
from collector.run import ats_jobs, discover
from collector.portfolio import parse_company, discover_portfolio

C = {"id": uid("example.com"), "name": "Example", "website": "https://example.com"}


class ExtractionTests(unittest.TestCase):
    def test_filters_experienced_and_non_local_roles(self):
        self.assertIsNone(eligibility("Senior Software Engineer", "0-1 years experience"))
        self.assertIsNone(eligibility("Junior Engineer", "3+ years of experience"))
        self.assertEqual(eligibility("Engineer", "0–1 years of experience"), "0–1 year eligible")
        self.assertEqual(eligibility("Design Intern"), "Internship")
        self.assertEqual(eligibility("AI Intern", "Final-year students, including those with 2–3 years of experience"), "Internship")
        self.assertIsNone(make_job(C, "x", "Intern", "Chennai", "", "https://example.com/job", "website"))
        self.assertIsNone(make_job(C, "x", "Intern", "Remote, India", "Bengaluru headquarters", "https://example.com/job", "website"))

    def test_email_domain_purpose_and_script_exclusion(self):
        markup = '''<p>Apply with your resume to careers@example.com.</p>
          <p>Support: support@example.com.</p><p>hello@example.com</p>
          <p>Apply to career@example.com.evil.org or jobs@outside.com</p>
          <script>const secret = "hiring@example.com";</script>
          <p>Send your CV: <a href="mailto:person@example.com?subject=Apply">Apply</a></p>'''
        emails = extract_emails(markup, "https://example.com/careers", C["website"])
        addresses = {e["address"] for e in emails}
        self.assertIn("careers@example.com", addresses)
        self.assertIn("person@example.com", addresses)
        self.assertNotIn("support@example.com", addresses)
        self.assertNotIn("hiring@example.com", addresses)
        self.assertNotIn("career@example.com.evil.org", addresses)
        self.assertNotIn("hello@example.com", addresses)

    def test_non_application_contacts_and_summary_headings_excluded(self):
        self.assertEqual(extract_emails('<p>Placement cells may email work@example.com with partnership invitations. Your application progresses.</p>', 'https://example.com/careers', C['website']), [])
        self.assertIsNone(eligibility('6 intern roles open.'))
        self.assertIsNone(eligibility('Internship Application'))

    def test_greenhouse_embed(self):
        boards = board_links('<iframe src="https://boards.greenhouse.io/embed/job_board?for=acme"></iframe>', 'https://example.com/careers')
        self.assertEqual(boards[0]['slug'], 'acme')

    def test_boards_only_from_published_links(self):
        boards = board_links('<a href="https://jobs.lever.co/acme/123">Join us</a><iframe src="https://boards.greenhouse.io/acme"></iframe>', 'https://example.com')
        self.assertEqual({b["kind"] for b in boards}, {"lever", "greenhouse"})
        self.assertEqual(board_links("No jobs", "https://example.com"), [])

    def test_json_ld_and_expiry(self):
        markup = '''<script type="application/ld+json">{"@graph":[{"@type":"JobPosting","title":"Software Intern","description":"Build products","jobLocation":{"address":{"addressLocality":"Bengaluru"}},"url":"/jobs/1","datePosted":"2026-11-01"}]}</script>'''
        jobs = structured_jobs(markup, 'https://example.com/careers', C)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["url"], "https://example.com/jobs/1")
        self.assertEqual(jobs[0]["location"], "Bengaluru")
        self.assertIsNone(make_job(C, "old", "Intern", "Bengaluru", "", "https://example.com/old", "website", expires="2020-01-01"))

    def test_html_role_requires_local_bounded_application_block(self):
        good = '<article><h2>Software Intern</h2><p>Bengaluru</p><a href="/apply">Apply now</a></article>'
        found = html_jobs(good, 'https://example.com/careers', C)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0]["review_required"])
        bad = '<div><h2>Software Intern</h2><p>Mumbai</p></div><div><h2>Design Intern</h2><p>Bengaluru Apply now</p></div>'
        self.assertEqual([j["title"] for j in html_jobs(bad, 'https://example.com/careers', C)], ["Design Intern"])
        header = '<main><header><h1>Engineering Intern</h1></header><p>Bengaluru. Apply by email.</p></main>'
        self.assertEqual(len(html_jobs(header, 'https://example.com/careers/intern', C)), 1)


class HistoryTests(unittest.TestCase):
    def job(self):
        return make_job(C, '1', 'Engineering Intern', 'Bengaluru', '', 'https://example.com/1', 'lever:example')

    def test_daily_dedup_preserves_first_seen(self):
        first, ids, _ = merge_jobs([], [self.job()], set(), '2026-11-01T00:00:00Z')
        second, new, _ = merge_jobs(first, [self.job()], set(), '2026-11-02T00:00:00Z')
        self.assertEqual(len(ids), 1)
        self.assertEqual(new, [])
        self.assertEqual(second[0]['first_seen'], first[0]['first_seen'])
        self.assertEqual(second[0]['last_seen'], '2026-11-02T00:00:00Z')

    def test_failure_never_closes_then_two_successful_misses_close(self):
        first, _, _ = merge_jobs([], [self.job()], set(), '2026-11-01T00:00:00Z')
        failure, _, _ = merge_jobs(first, [], set(), '2026-11-02T00:00:00Z')
        self.assertEqual(failure[0]['status'], 'open')
        source = {(C['id'], 'lever:example')}
        one, _, _ = merge_jobs(failure, [], source, '2026-11-03T00:00:00Z')
        self.assertEqual(one[0]['status'], 'open')
        two, _, _ = merge_jobs(one, [], source, '2026-11-04T00:00:00Z')
        self.assertEqual(two[0]['status'], 'closed')
        reopened, new, reopened_ids = merge_jobs(two, [self.job()], source, '2026-11-05T00:00:00Z')
        self.assertEqual(new, [])
        self.assertEqual(len(reopened_ids), 1)
        self.assertEqual(reopened[0]['first_seen'], first[0]['first_seen'])

    def test_missing_other_board_does_not_close(self):
        first, _, _ = merge_jobs([], [self.job()], set(), '2026-11-01T00:00:00Z')
        second, _, _ = merge_jobs(first, [], {(C['id'],'ashby:example')}, '2026-11-02T00:00:00Z')
        self.assertEqual(second[0]['missing_checks'], 0)


class AdapterTests(unittest.TestCase):
    def test_portfolio_requires_explicit_region_and_company_link(self):
        markup = '<h1>Example</h1><p>region India</p><a href="https://example.com">https://example.com</a><footer>Offices India</footer>'
        c = parse_company(markup, 'https://www.peakxv.com/companies/example')
        self.assertEqual(c['website'], 'https://example.com')
        self.assertEqual(c['name'], 'Example')
        self.assertIsNone(parse_company(markup.replace('region India','region USA'), 'https://www.peakxv.com/companies/example'))

    def test_portfolio_rotation_prioritizes_unseen_profiles(self):
        class Client:
            def get(self, url):
                if '/our-companies' in url:
                    return '<a href="/companies/new">New</a><a href="/companies/old">Old</a>', url
                return '<h1>New</h1><p>region India</p><a href="https://new.example">https://new.example</a>', url
        state = {'profiles':{'https://www.peakxv.com/companies/old':{'checked_at':'2026-11-27T00:00:00+00:00'}}}
        found, saved, errors = discover_portfolio(Client(), state, '2026-11-28T00:00:00+00:00', 1, 1)
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]['name'],'New')
        self.assertEqual(saved['profiles_checked_this_run'],1)
        self.assertEqual(errors,[])

    @patch('collector.run.fetch')
    def test_ashby_secondary_city_and_unlisted(self, fetch):
        fetch.return_value = ({'jobs': [
            {'id':'1','title':'Software Intern','location':'Delhi','secondaryLocations':[{'location':'Bengaluru'}],'descriptionPlain':'Build software','jobUrl':'https://jobs.ashbyhq.com/example/1','isListed':True},
            {'id':'2','title':'Software Intern','location':'Bengaluru','jobUrl':'https://jobs.ashbyhq.com/example/2','isListed':False}]}, '')
        jobs, _, source, total = ats_jobs({'kind':'ashby','slug':'example'}, C)
        self.assertEqual(len(jobs),1)
        self.assertEqual(total,1)
        self.assertEqual(source,'ashby:example')

    @patch('collector.run.fetch')
    def test_greenhouse_updated_date_not_treated_as_posted(self, fetch):
        fetch.return_value = ({'jobs':[{'id':42,'title':'Intern','location':{'name':'Bangalore'},'content':'Apply','absolute_url':'https://example.com/job','updated_at':'2026-11-01'}]}, '')
        jobs, _, _, _ = ats_jobs({'kind':'greenhouse','slug':'example'}, C)
        self.assertIsNone(jobs[0]['posted_at'])

    @patch('collector.run.fetch')
    def test_bad_schema_is_not_an_empty_success(self, fetch):
        fetch.return_value = ({'error':'rate limited'}, '')
        with self.assertRaises(KeyError):
            ats_jobs({'kind':'ashby','slug':'example'}, C)



class CoverageTests(unittest.TestCase):
    def test_rank_links_and_ignore_offsite_and_blog(self):
        from collector.site_discovery import page_links
        links = page_links('<a href="/contact">Contact us</a><a href="/work-with-us">Work with us</a><a href="/jobs/ai-intern">AI intern</a><a href="/blog/careers">Blog</a><a href="https://other.example/jobs">Jobs</a>', C["website"], C["website"])
        self.assertEqual(links, ["https://example.com/jobs/ai-intern", "https://example.com/work-with-us", "https://example.com/contact"])

    def test_sitemap_index_bounded_and_same_domain(self):
        from collector.site_discovery import sitemap_links
        class Client:
            def get(self, url):
                if url.endswith("sitemap.xml"):
                    return '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://example.com/job-sitemap.xml</loc></sitemap><sitemap><loc>https://other.example/jobs.xml</loc></sitemap></sitemapindex>', url
                return '<urlset><url><loc>https://example.com/jobs/intern</loc></url><url><loc>https://other.example/jobs/intern</loc></url></urlset>', url
        # Explicit first-document check; then separate direct URL set fixture.
        class Direct:
            def get(self, url):
                return '<urlset><url><loc>https://example.com/jobs/intern</loc></url><url><loc>https://other.example/jobs/intern</loc></url></urlset>', url
        self.assertEqual(sitemap_links(Client(), C["website"], 1), ([], []))
        self.assertEqual(sitemap_links(Direct(), C["website"]), (["https://example.com/jobs/intern"], []))

    def test_published_pinpoint_board_and_role(self):
        boards = board_links('<a href="https://example.pinpointhq.com/en/jobs">Jobs</a>', C["website"])
        self.assertEqual(boards[0]["kind"], "pinpoint")
        with patch("collector.run.fetch") as fetch:
            fetch.return_value = ({"data": [{"id":"42","title":"AI Intern","location":{"name":"Bengaluru"},"url":"https://example.pinpointhq.com/en/postings/42","description":"Apply with CV to jobs@example.com"}]}, "")
            jobs, emails, source, total = ats_jobs(boards[0], C)
            self.assertEqual((len(jobs), source, total), (1, "pinpoint:example", 1))
            self.assertEqual(emails[0]["address"], "jobs@example.com")

    def test_grad_titles_and_contact_evidence(self):
        self.assertIsNotNone(eligibility("Software Engineer I"))
        self.assertIsNone(eligibility("Software Engineer I", "3 years of experience"))
        self.assertEqual(extract_emails('<p>Interested candidates may share your profile with jobs@example.com.</p>', C["website"], C["website"])[0]["address"], "jobs@example.com")
        self.assertEqual(extract_emails('<p>Recruitment agencies email talent@example.com.</p>', C["website"], C["website"]), [])


if __name__ == '__main__':
    unittest.main()
