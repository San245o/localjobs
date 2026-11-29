import unittest
import csv
import io
from collector.shared_sources import feed_rows, board_leads, collect
from collector.core import merge_jobs
from collector.bulk import select_companies

NOW = '2026-11-29T10:00:00+00:00'
C = {'id':'company', 'name':'Example','website':'https://example.com'}


def body(**updates):
    row = {'company':'Example','platform':'greenhouse','jobId':'42','title':'Software Intern',
           'locations':'Bengaluru','applyUrl':'https://job-boards.greenhouse.io/example/jobs/42',
           'postedAt':'2026-11-28T00:00:00Z','scrapedAt':'2026-11-29T00:00:00Z'}
    row.update(updates)
    s=io.StringIO();w=csv.DictWriter(s,fieldnames=row.keys());w.writeheader();w.writerow(row)
    return s.getvalue()


class SharedSourceTests(unittest.TestCase):
    def test_normalize_without_importing_contacts_or_claiming_verification(self):
        jobs, added, stats = feed_rows(body(), NOW, [C])
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['company_id'],'company')
        self.assertTrue(jobs[0]['review_required'])
        self.assertEqual(jobs[0]['emails'],[])
        self.assertEqual(jobs[0]['upstream_source']['license'],'MIT')
        self.assertEqual(jobs[0]['posted_at'],'2026-11-28T00:00:00Z')
        self.assertEqual(added,[])

    def test_reject_stale_snapshot_nonlocal_and_senior(self):
        for changes in ({'scrapedAt':'2026-01-01T00:00:00Z'}, {'scrapedAt':'invalid'},
                        {'locations':'Remote, India'}, {'title':'Senior Software Engineer'},
                        {'applyUrl':'javascript:alert(1)'}):
            self.assertEqual(feed_rows(body(**changes),NOW,[C])[0],[],changes)
        with self.assertRaises(ValueError):feed_rows('company,title\nExample,Intern',NOW,[C])

    def test_new_feed_only_employer_is_not_crawled_as_if_ats_is_own_domain(self):
        jobs, added, _ = feed_rows(body(company='New Employer'), NOW, [C])
        self.assertEqual(len(added),1)
        self.assertTrue(added[0]['feed_only'])
        self.assertEqual(select_companies(added, jobs, NOW, 10),[])

    def test_registry_requires_brand_agreement_and_retains_provenance(self):
        companies=[dict(C),{'id':'other','name':'Apollo','website':'https://apollofirst.xyz'}]
        self.assertEqual(board_leads(companies,{'greenhouse':['example','apollo','../evil']}),1)
        self.assertEqual(companies[0]['boards'][0]['slug'],'example')
        self.assertTrue(companies[0]['boards'][0]['registry_lead'])
        self.assertNotIn('boards',companies[1])
        self.assertEqual(board_leads(companies,{'greenhouse':['example']}),0)

    def test_cross_source_dedup_keeps_tracker_id_and_prefers_direct_requirements(self):
        feed=feed_rows(body(),NOW,[C])[0][0]
        first, _, _=merge_jobs([], [feed], set(), NOW)
        direct={**feed,'id':'native-id','source':'greenhouse:example','excerpt':'Actual requirements',
                'review_required':False,'verification':'company source',
                'url':'https://boards.greenhouse.io/example/jobs/42?utm_source=site'}
        second,new,_=merge_jobs(first,[direct,feed],set(),'2026-11-30T00:00:00Z')
        self.assertEqual(len(second),1)
        self.assertEqual(second[0]['id'],feed['id'])
        self.assertEqual(second[0]['first_seen'],NOW)
        self.assertEqual(second[0]['excerpt'],'Actual requirements')
        self.assertFalse(second[0]['review_required'])
        self.assertEqual(new,[])

    def test_different_roles_sharing_careers_page_are_retained(self):
        feed=feed_rows(body(),NOW,[C])[0][0]
        a={**feed,'id':'a','url':'https://example.com/careers','title':'Design Intern'}
        b={**a,'id':'b','title':'Engineering Intern'}
        merged,_,_=merge_jobs([],[a,b],set(),NOW)
        self.assertEqual(len(merged),2)

    def test_outage_records_failure_without_producing_empty_success(self):
        def fetch(*args,**kwargs):raise OSError('offline')
        jobs, report=collect(fetch,[dict(C)],NOW,{})
        self.assertEqual(jobs,[])
        self.assertEqual(report['sources'][0]['status'],'failed')
        self.assertEqual(len(report['errors']),2)
