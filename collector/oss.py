"""Discover public, licensed repositories and unassigned contribution leads.

No GitHub user email collection, automatic outreach, or issue claiming.
All API calls are read-only, bounded and restricted to api.github.com.
"""
import json
import os
from pathlib import Path
import re
from datetime import datetime, timezone, timedelta

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/data/oss.json"
STATE = ROOT / "docs/data/oss_discovery.json"
API = "https://api.github.com"
ORG_RE = re.compile(r"^[A-Za-z0-9-]{1,39}$")
REPO_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$")
INDIA = re.compile(r"\b(?:india|bengaluru|bangalore|karnataka|mumbai|pune|hyderabad|chennai|delhi|gurugram|gurgaon|noida|kochi|ahmedabad|kolkata|jaipur|indore|surat|coimbatore|trivandrum|thiruvananthapuram|bhubaneswar|lucknow)\b", re.I)
LOCAL = re.compile(r"\b(?:bengaluru|bangalore|karnataka)\b", re.I)
LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0",
            "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0",
            "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
            "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
            "AGPL-3.0-only", "AGPL-3.0-or-later", "Unlicense", "0BSD", "EPL-2.0",
            "EUPL-1.2", "BSL-1.0", "Zlib", "Artistic-2.0"}
QUERIES = ("type:org location:Bengaluru", "type:org location:Bangalore", "type:org location:India")
BEGINNER = re.compile(r"^(?:good.first.issue|beginner(?:.friendly)?|first.timers.only|easy|starter)$", re.I)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


class GitHub:
    def __init__(self, budget=45):
        self.remaining = budget
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/vnd.github+json",
                                     "X-GitHub-Api-Version": "2022-11-28",
                                     "User-Agent": "LocalJobs-OSS-Radar"})
        token = os.getenv("OSS_GITHUB_TOKEN")
        if token:
            self.session.headers["Authorization"] = "Bearer " + token

    def get(self, path, **params):
        if self.remaining <= 0:
            raise RuntimeError("OSS request budget exhausted")
        self.remaining -= 1
        # Paths are constructed from validated GitHub names only.
        r = self.session.get(API + path, params=params, timeout=(5, 10), allow_redirects=False)
        if r.status_code != 200:
            raise RuntimeError("GitHub API status " + str(r.status_code))
        return r.json()


def repo_record(row, org, source, now):
    name = row.get("full_name", "")
    license_id = (row.get("license") or {}).get("spdx_id")
    if not REPO_RE.fullmatch(name) or row.get("private") or row.get("fork") or row.get("archived") or row.get("disabled"):
        return None
    if (row.get("owner") or {}).get("type") != "Organization" or license_id not in LICENSES:
        return None
    if timestamp(now) - timestamp(row.get("pushed_at")) > timedelta(days=45):
        return None
    owner = name.split("/")[0]
    loc = (org or {}).get("location") or ""
    return {"full_name": name, "organization": owner, "org_name": (org or {}).get("name") or owner,
            "location": loc, "india_verified": bool(INDIA.search(loc)), "bengaluru": bool(LOCAL.search(loc)),
            "source": source, "repo_url": "https://github.com/" + name,
            "org_url": "https://github.com/" + owner, "license": license_id,
            "description": (row.get("description") or "")[:500], "language": row.get("language") or "",
            "stars": row.get("stargazers_count", 0), "last_push": row.get("pushed_at"),
            "default_branch": row.get("default_branch") or "main",
            "issues_enabled": bool(row.get("has_issues")), "checked_at": now}


def issue_record(row, repo, now):
    number = row.get("number")
    if not isinstance(number, int) or number <= 0 or row.get("state") != "open" or "pull_request" in row or row.get("assignees") or row.get("assignee") or row.get("locked"):
        return None
    labels = [str(x.get("name", "")) for x in row.get("labels", []) if isinstance(x, dict)]
    if any(re.search(r"\b(?:duplicate|invalid|wontfix|spam|not.planned|assigned|in.progress)\b", x, re.I) for x in labels):
        return None
    if timestamp(now) - timestamp(row.get("updated_at")) > timedelta(days=30):
        return None
    return {"number": number, "title": (row.get("title") or "")[:240],
            "url": repo["repo_url"] + "/issues/" + str(number), "labels": labels[:12],
            "beginner": any(BEGINNER.fullmatch(x) for x in labels), "updated_at": row.get("updated_at"),
            "comments": row.get("comments", 0)}


def inspect_issues(api, repo, now):
    if not repo["issues_enabled"]:
        return []
    name = repo["full_name"]
    base = "/repos/" + name + "/issues"
    recent = api.get(base, state="open", sort="updated", direction="desc", per_page=50)
    beginner = api.get(base, state="open", labels="good first issue", sort="updated", direction="desc", per_page=30)
    if not isinstance(recent, list) or not isinstance(beginner, list):
        raise ValueError("Unexpected issues payload")
    found = {}
    for row in recent + beginner:
        issue = issue_record(row, repo, now)
        if issue:
            found[issue["number"]] = issue
    return sorted(found.values(), key=lambda x: (x["beginner"], x["updated_at"] or ""), reverse=True)[:15]


def collect(api, old, state, seeds, now, org_budget=4, seed_budget=4, repo_budget=8, project_meta=None, company_links=None):
    state = dict(state or {})
    repos = {r["full_name"].lower(): r for r in old.get("repositories", [])}
    pending = state.setdefault("pending", [])
    pages = state.setdefault("pages", {})
    checked = state.setdefault("checked", {})
    errors = []
    project_meta = project_meta or {}
    linked = state.setdefault('company_links', {})
    for lead in company_links or []:
        login = lead.get('login', '')
        if not ORG_RE.fullmatch(login):
            continue
        linked[login.lower()] = lead
        if login not in pending and timestamp(now)-timestamp(checked.get(login.lower())) >= timedelta(days=14):
            pending.insert(0, login)
    index = int(state.get("query_index", 0)) % len(QUERIES)
    if not pending:
        query = QUERIES[index]
        page = int(pages.get(query, 1))
        finished = state.setdefault("finished", {}).get(query)
        if page > 10 and timestamp(now) - timestamp(finished) >= timedelta(days=30):
            page = 1
        if page <= 10:
            try:
                data = api.get("/search/users", q=query, sort="joined", order="desc", per_page=100, page=page)
                rows = data["items"]
                if data.get("incomplete_results") or not isinstance(rows, list):
                    raise ValueError("Incomplete organization search")
                for item in rows:
                    login = item.get("login", "")
                    if item.get("type") == "Organization" and ORG_RE.fullmatch(login) and login not in pending and timestamp(now) - timestamp(checked.get(login.lower())) >= timedelta(days=14):
                        pending.append(login)
                pages[query] = page + 1 if len(rows) == 100 else 11
                if pages[query] > 10:
                    state["finished"][query] = now
            except Exception as e:
                errors.append("Organization search: " + str(e)[:150])
        state["query_index"] = (index + 1) % len(QUERIES)
    # Rotate explicit project seeds independently of organization search.
    seed_names = [s for s in seeds if isinstance(s, str) and REPO_RE.fullmatch(s)]
    if seed_names:
        cursor = int(state.get("seed_cursor", 0)) % len(seed_names)
        for k in range(min(seed_budget, len(seed_names))):
            name = seed_names[(cursor + k) % len(seed_names)]
            try:
                row = api.get("/repos/" + name)
                owner = row["full_name"].split("/")[0]
                if not ORG_RE.fullmatch(owner):
                    continue
                org = api.get("/orgs/" + owner)
                r = repo_record(row, org, "Curated project", now)
                if r:
                    meta = project_meta.get(name.lower())
                    if meta:
                        r.update(startup_project=True, company_name=meta['company'], company_url=meta['website'], product_category=meta['category'])
                    key = r["full_name"].lower()
                    repos[key] = {**repos.get(key, {}), **r}
                else:
                    repos.pop(name.lower(), None)
            except Exception as e:
                errors.append(name + ": " + str(e)[:150])
        state["seed_cursor"] = (cursor + min(seed_budget, len(seed_names))) % len(seed_names)
    for _ in range(min(org_budget, len(pending))):
        login = pending[0]
        try:
            org = api.get("/orgs/" + login)
            company_link = linked.get(login.lower())
            if org.get("type") == "Organization" and (company_link or INDIA.search(org.get("location") or "")):
                rows = api.get("/orgs/" + login + "/repos", type="public", sort="pushed", direction="desc", per_page=20)
                if not isinstance(rows, list):
                    raise ValueError("Unexpected repositories payload")
                eligible = [r for row in rows if (r := repo_record(row, org, "GitHub organization search", now))]
                for r in eligible[:3]:
                    if company_link:
                        r.update(source='Company website link', company_linked=True, company_name=company_link.get('company'),
                                 company_url=company_link.get('website'), company_link_evidence=company_link.get('evidence_url'))
                    key = r["full_name"].lower()
                    repos[key] = {**repos.get(key, {}), **r}
            checked[login.lower()] = now
            pending.pop(0)
        except Exception as e:
            errors.append(login + ": " + str(e)[:150])
            if "status 404" in str(e):
                pending.pop(0)
                checked[login.lower()] = now
                continue
            break
    # Refresh old repositories and issue snapshots fairly, with new ones first.
    ranked = sorted(repos.values(), key=lambda r: (r.get("issues_checked_at", ""), not r.get("bengaluru"), r["full_name"].lower()))
    for r in ranked[:repo_budget]:
        key = r["full_name"].lower()
        try:
            if timestamp(now) - timestamp(r.get("checked_at")) >= timedelta(days=7):
                row = api.get("/repos/" + r["full_name"])
                fresh = repo_record(row, {"location": r.get("location"), "name": r.get("org_name")}, r["source"], now)
                if not fresh:
                    repos.pop(key, None)
                    continue
                r.update(fresh)
            r["issues"] = inspect_issues(api, r, now)
            r["issues_checked_at"] = now
            if r.get('startup_project') or r.get('company_linked'):
                # Link the actual guide GitHub reports; do not invent file paths.
                try:
                    profile = api.get('/repos/' + r['full_name'] + '/community/profile')
                    guide = (profile.get('files') or {}).get('contributing') or {}
                    r['contributing_url'] = guide.get('html_url') or r['repo_url'] + '/contribute'
                    closed = api.get('/repos/' + r['full_name'] + '/pulls', state='closed', sort='updated', direction='desc', per_page=10)
                    merged_dates = [p['merged_at'] for p in closed if p.get('merged_at')]
                    r['last_merged_pr_at'] = max(merged_dates, default=None)
                    r['recent_merged_prs'] = sum(timestamp(now)-timestamp(d)<=timedelta(days=30) for d in merged_dates)
                    r['activity_checked_at'] = now
                except Exception as e:
                    r['activity_error'] = str(e)[:140]
        except Exception as e:
            errors.append(r["full_name"] + ": " + str(e)[:150])
            if "status 404" in str(e):
                repos.pop(key, None)
            else:
                # Keep the last successful snapshot, with its original timestamp.
                r["issue_refresh_error"] = str(e)[:150]
            if "budget exhausted" in str(e) or "status 403" in str(e) or "status 429" in str(e):
                break
        else:
            r.pop("issue_refresh_error", None)
    records = sorted(repos.values(), key=lambda r: (not r.get("bengaluru"), not r.get("india_verified"), r["full_name"].lower()))
    return {"generated_at": now, "repositories": records, "errors": errors,
            "organizations": len({r["organization"].lower() for r in records}),
            "pending_organizations": len(pending)}, state


def main():
    settings = load(ROOT / "config/settings.json", {})
    old = load(DATA, {"repositories": []})
    seeds = load(ROOT / "config/oss_seeds.json", [])
    projects = load(ROOT / 'config/oss_projects.json', [])
    project_meta = {p['repo'].lower():p for p in projects if REPO_RE.fullmatch(p.get('repo',''))}
    seeds = list(dict.fromkeys(seeds + [p['repo'] for p in projects]))
    companies = load(ROOT / 'docs/data/companies.json', {}).get('companies', [])
    company_links = [{**lead, 'company':c['name'], 'website':c['website']} for c in companies if not c.get('excluded')
                     for lead in c.get('github_org_candidates', []) if timestamp(now_iso())-timestamp(lead.get('last_seen'))<=timedelta(days=30)]
    state = load(STATE, {})
    api = GitHub(settings.get("oss_api_requests", 45))
    result, state = collect(api, old, state, seeds, now_iso(), settings.get("oss_orgs_per_run", 4),
                            settings.get("oss_seeds_per_run", 4), settings.get("oss_repos_per_run", 8), project_meta, company_links)
    save(DATA, result)
    save(STATE, state)
    print(json.dumps({"oss_organizations": result["organizations"], "oss_repositories": len(result["repositories"]),
                      "queued": result["pending_organizations"], "errors": result["errors"]}))


if __name__ == "__main__":
    main()
