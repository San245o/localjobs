import unittest
from unittest.mock import patch
from collector.board_watch import collect
from collector.core import make_job
from collector.run import ats_jobs

NOW='2026-12-01T00:00:00+00:00'


class BoardWatchTests(unittest.TestCase):
    @patch('collector.run.fetch')
    def test_fast_reader_keeps_verified_contacts_and_registry_provenance(self,fetch):
        fetch.return_value=({'jobs':[{'id':1,'title':'Engineering Intern','location':{'name':'Bengaluru'},'content':'Internship','absolute_url':'https://example.com/jobs/1'}]},'')
        contacts=[{'address':'careers@example.com','source_url':'https://example.com/careers'}]
        jobs,_,_,_=ats_jobs({'kind':'greenhouse','slug':'example','registry_lead':True,'registry_license':'MIT','evidence_url':'https://github.com/ConorsCode/open-jobs-data'},
                            {'id':'c','name':'Example','website':'https://example.com','emails':contacts},local_only=True)
        self.assertEqual(jobs[0]['emails'],contacts)
        self.assertEqual(jobs[0]['upstream_source']['license'],'MIT')
        self.assertIn('ConorsCode',jobs[0]['upstream_source']['url'])

    @patch('collector.run.plain',side_effect=AssertionError('Nonlocal body should not be parsed'))
    @patch('collector.run.fetch')
    def test_fast_reader_skips_nonlocal_descriptions(self,fetch,plain):
        fetch.return_value=({'jobs':[{'id':1,'title':'Intern','location':{'name':'New York'},'content':'Long description','absolute_url':'https://example.com/jobs/1'}]},'')
        jobs,emails,source,total=ats_jobs({'kind':'greenhouse','slug':'example'}, {'id':'c','name':'Example','website':'https://example.com'},local_only=True)
        self.assertEqual(jobs,[])
        self.assertEqual(emails,[])
        self.assertEqual(total,1)
        plain.assert_not_called()
    def test_all_seniority_local_feed_rows_seed_boards_not_just_known_interns(self):
        body='company,locations\nAcme,Bengaluru\nOther,London\n'
        descriptors=[{'name':'Acme','platform':'ashby','slug':'acme'},
                     {'name':'Other','platform':'ashby','slug':'other'}]
        def reader(board,c):
            self.assertEqual(board['slug'],'acme')
            j=make_job(c,'new','Engineering Intern','Bengaluru','',board['url']+'/1','ashby:acme')
            j['emails']=[{'address':'not-verified@example.com'}]
            return [j],[], 'ashby:acme',20
        companies=[]
        jobs,complete,state,report=collect(reader,companies,body,descriptors,NOW)
        self.assertEqual(report['boards_reached'],1)
        self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['emails'],[])
        self.assertTrue(companies[0]['feed_only'])
        self.assertIn((jobs[0]['company_id'],'ashby:acme'),complete)

    def test_existing_targets_survive_feed_outage_and_failed_boards_never_close_roles(self):
        previous={'targets':{'ashby:acme':{'company':'Acme','board':{'kind':'ashby','slug':'acme','url':'https://jobs.ashbyhq.com/acme'}}}}
        def reader(*args):raise OSError('timeout')
        jobs,complete,state,report=collect(reader,[],'',[],NOW,previous)
        self.assertEqual(jobs,[])
        self.assertEqual(complete,set())
        self.assertEqual(report['status'],'failed')
        self.assertIn('ashby:acme',state['targets'])

    def test_oldest_unchecked_target_is_checked_first(self):
        previous={'targets':{f'ashby:{s}':{'company':s,'checked_at':date,'board':{'kind':'ashby','slug':s,'url':'https://jobs.ashbyhq.com/'+s}} for s,date in [('old','2026-11-01'),('new','2026-11-29')]}}
        seen=[]
        def reader(board,c):seen.append(board['slug']);return [],[], 'ashby:'+board['slug'],0
        collect(reader,[],'',[],NOW,previous,budget=1)
        self.assertEqual(seen,['old'])
