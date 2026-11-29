import unittest
from collector.core import html_jobs, archive_invalid_html_jobs, uid

C = {"id": uid("example.com"), "name": "Example", "website": "https://example.com"}


class JobQualityTests(unittest.TestCase):
    def test_advice_and_aggregator_headings_never_become_jobs(self):
        for title in ("How do you get hired by these companies as a fresher?",
                      "Latest Engineering Intern Jobs for Freshers", "Internship Program"):
            markup = f'<article><h2>{title}</h2><p>Bengaluru Apply with your CV</p></article>'
            self.assertEqual(html_jobs(markup, 'https://example.com/careers', C), [], title)

    def test_marketing_application_destinations_rejected(self):
        for path in ('/recruitment-agency-gurgaon.php', '/companies-hiring-freshers/mechanical-engineers', '/fast-track-program/', '/courses/software'):
            markup = f'<article><h2>Engineering Intern</h2><p>Bengaluru</p><a href="{path}">Apply</a></article>'
            self.assertEqual(html_jobs(markup, 'https://example.com/careers', C), [], path)

    def test_specific_employer_roles_preserved(self):
        for title in ('Software Engineer Intern', 'Cloud Engineer — Fresher', 'CA Industrial Trainee'):
            markup = f'<article><h2>{title}</h2><p>Bengaluru</p><a href="/careers/apply">Apply</a></article>'
            self.assertEqual(len(html_jobs(markup, 'https://example.com/careers', C)), 1, title)

    def test_existing_false_match_archived_without_changing_identity_or_history(self):
        job = {'id':'stable-id','title':'Latest Engineering Intern Jobs for Freshers',
               'url':'https://example.com/jobs','review_required':True,'status':'open','first_seen':'2026-11-01'}
        archive_invalid_html_jobs([job], '2026-11-29')
        self.assertEqual(job['status'], 'closed')
        self.assertEqual(job['id'], 'stable-id')
        self.assertEqual(job['first_seen'], '2026-11-01')
        archive_invalid_html_jobs([job], '2026-11-30')
        self.assertEqual(job['closed_at'], '2026-11-29')
