import unittest
from collector.oss import repo_record, issue_record, collect
from collector.oss_links import company_github_links

NOW = "2026-11-28T00:00:00+00:00"
ROW = {"full_name":"acme/project","owner":{"type":"Organization"},"license":{"spdx_id":"MIT"},
       "pushed_at":"2026-11-27T00:00:00Z","has_issues":True,"language":"Python","stargazers_count":8}
ORG = {"type":"Organization","location":"Bengaluru, India","name":"Acme"}

class OSSTests(unittest.TestCase):
    def test_published_company_links_exclude_blog_references_and_github_navigation(self):
        markup = '<footer><a href="https://github.com/acme">GitHub</a></footer><article><a href="https://github.com/other/project">Example code</a></article><nav><a href="https://github.com/topics/ai">Topics</a></nav>'
        leads = company_github_links(markup, 'https://acme.com', 'https://acme.com')
        self.assertEqual([x['login'] for x in leads], ['acme'])
        self.assertEqual(company_github_links(markup, 'https://other.com', 'https://acme.com'), [])

    def test_startup_metadata_guide_and_recent_review_signal(self):
        class Fake:
            def get(self,path,**params):
                if path=='/search/users':return {'items':[]}
                if path=='/repos/acme/project':return ROW
                if path=='/orgs/acme':return ORG
                if path.endswith('/issues'):return []
                if path.endswith('/community/profile'):return {'files':{'contributing':{'html_url':'https://github.com/acme/project/blob/main/CONTRIBUTING.md'}}}
                if path.endswith('/pulls'):return [{'merged_at':'2026-11-27T00:00:00Z'},{'merged_at':None}]
                raise AssertionError(path)
        meta={'acme/project':{'company':'Acme','website':'https://acme.com','category':'Developer tools'}}
        result,_=collect(Fake(),{'repositories':[]},{},['acme/project'],NOW,project_meta=meta)
        repo=result['repositories'][0]
        self.assertTrue(repo['startup_project'])
        self.assertEqual(repo['company_name'],'Acme')
        self.assertEqual(repo['recent_merged_prs'],1)
        self.assertIn('CONTRIBUTING.md',repo['contributing_url'])
    def test_license_and_activity(self):
        r = repo_record(ROW, ORG, "GitHub organization search", NOW)
        self.assertTrue(r["bengaluru"])
        self.assertEqual(r["license"], "MIT")
        self.assertIsNone(repo_record({**ROW,"license":{"spdx_id":"NOASSERTION"}}, ORG,"test",NOW))
        self.assertIsNone(repo_record({**ROW,"fork":True}, ORG,"test",NOW))
        self.assertIsNone(repo_record({**ROW,"pushed_at":"2020-01-01T00:00:00Z"}, ORG,"test",NOW))
        self.assertFalse(repo_record(ROW, {}, "Curated project", NOW)["india_verified"])

    def test_issue_filters(self):
        repo=repo_record(ROW,ORG,"test",NOW)
        issue={"number":12,"title":"Fix a bug","state":"open","updated_at":"2026-11-27T00:00:00Z","labels":[{"name":"good first issue"}],"assignees":[]}
        self.assertTrue(issue_record(issue,repo,NOW)["beginner"])
        self.assertIsNone(issue_record({**issue,"assignees":[{"login":"dev"}]},repo,NOW))
        self.assertIsNone(issue_record({**issue,"pull_request":{}},repo,NOW))
        self.assertIsNone(issue_record({**issue,"state":"closed"},repo,NOW))

    def test_discovery_and_issue_snapshot(self):
        class Fake:
            def get(self,path,**params):
                if path=="/search/users":return {"items":[{"type":"Organization","login":"acme"}]}
                if path=="/orgs/acme":return ORG
                if path=="/orgs/acme/repos":return [ROW]
                if path=="/repos/acme/project/issues":return [{"number":1,"title":"Docs","state":"open","updated_at":"2026-11-27T00:00:00Z","labels":[]}]
                raise AssertionError(path)
        result,state=collect(Fake(),{"repositories":[]},{},[],NOW)
        self.assertEqual(result["organizations"],1)
        self.assertEqual(len(result["repositories"][0]["issues"]),1)
        self.assertEqual(result["errors"],[])
        self.assertEqual(state["pending"],[])
