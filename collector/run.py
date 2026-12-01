"""python -m collector.run [--limit N] [--no-discovery]

Public reads only. Scrape failures are recorded; no login, mail sending or CAPTCHA bypass.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import threading
import time
from urllib.parse import urlparse, urljoin, quote
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from .core import (domain, same_domain, canonical, uid, plain, board_links, extract_emails, archive_invalid_html_jobs,
                   structured_jobs, html_jobs, make_job, merge_jobs, CITY, ATS_HOSTS)
from .portfolio import discover_portfolio
from .bulk import discover_dataset, discover_directories, import_csv, select_companies
from .site_discovery import page_links, priority, sitemap_links
from .browser import BrowserPool, dynamic_candidate
from .shared_sources import collect as collect_shared
from .oss_links import company_github_links

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "data"
SETTINGS = json.loads((ROOT / "config/settings.json").read_text())
LOCAL = threading.local()


def session():
    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
        LOCAL.session.headers["User-Agent"] = SETTINGS["user_agent"]
    return LOCAL.session


def safe_url(url):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.port not in (None, 80, 443):
        raise ValueError("Unsupported URL")
    for answer in socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(answer[4][0]).is_global:
            raise ValueError("Non-public destination")


def fetch(url, *, as_json=False):
    """Validate every redirect; cap response size and never retry forbidden pages."""
    for _ in range(6):
        safe_url(url)
        response = session().get(url, timeout=SETTINGS["timeout_seconds"], allow_redirects=False, stream=True)
        if response.is_redirect:
            next_url = urljoin(url, response.headers["Location"])
            response.close()
            url = next_url
            continue
        try:
            response.raise_for_status()
            chunks, size = [], 0
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > 15_000_000:
                    raise ValueError("Response exceeds 15 MB")
                chunks.append(chunk)
            encoding = response.encoding
            if not encoding or encoding.lower() == "iso-8859-1":
                encoding = "utf-8"
            body = b"".join(chunks).decode(encoding, errors="replace")
            return (json.loads(body) if as_json else body), url
        finally:
            response.close()
    raise ValueError("Redirect limit")


class CrawlClient:
    def __init__(self):
        self.robots = {}
        self.last_request = {}

    def policy(self, url):
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            robot = RobotFileParser()
            try:
                body, _ = fetch(origin + "/robots.txt")
                robot.parse(body.splitlines())
            except requests.HTTPError as e:
                if e.response.status_code in (404, 410):
                    robot.parse([])
                else:
                    raise ValueError("robots.txt unavailable; skipped") from e
            self.robots[origin] = robot
        robot = self.robots[origin]
        if not robot.can_fetch(SETTINGS["user_agent"], url):
            raise ValueError("Blocked by robots.txt")
        delay = max(SETTINGS["request_delay_seconds"], robot.crawl_delay(SETTINGS["user_agent"]) or 0)
        return origin, delay

    def get(self, url):
        origin, delay = self.policy(url)
        time.sleep(max(0, delay - (time.monotonic() - self.last_request.get(origin, 0))))
        try:
            return fetch(url)
        finally:
            self.last_request[origin] = time.monotonic()


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def discover(old, enabled=True, browser=None):
    companies = {c["id"]: c for c in old}
    errors = []
    seeds = read_json(ROOT / "config/companies.json", [])
    for c in seeds:
        key = uid(domain(c["website"]))
        companies[key] = {**companies.get(key, {}), **c, "id": key, "discovery_source": "curated", "discovery_url": c["website"]}
    if enabled:
        try:
            rows, _ = fetch(SETTINGS["yc_directory_url"], as_json=True)
            if not isinstance(rows, list):
                raise ValueError("Invalid YC directory payload")
            for row in rows:
                locations = row.get("all_locations") or ""
                local = bool(CITY.search(locations))
                india = bool(re.search(r"\bIndia\b", locations, re.I))
                if not (local or (SETTINGS.get("yc_india_candidates", False) and india)) or row.get("status") != "Active" or not row.get("website"):
                    continue
                website = row["website"]
                if not urlparse(website).scheme:
                    website = "https://" + website
                key = uid(domain(website))
                if key not in companies:
                    companies[key] = {"id": key, "name": row["name"], "website": website,
                                      "discovery_source": "YC community directory" if local else "YC India candidate", "discovery_url": row.get("url"),
                                      "description": row.get("one_liner", ""), "location": row["all_locations"]}
        except Exception as e:
            errors.append({"source": "YC discovery", "error": str(e)[:200]})
        if SETTINGS.get("peakxv_discovery", True):
            try:
                state_file = DATA / "discovery.json"
                candidates, state, portfolio_errors = discover_portfolio(
                    CrawlClient(), read_json(state_file, {}), datetime.now(timezone.utc).isoformat(),
                    SETTINGS.get("portfolio_pages_per_run", 3), SETTINGS.get("portfolio_profiles_per_run", 30), browser=browser)
                for candidate in candidates:
                    companies.setdefault(candidate["id"], candidate)
                save_json(state_file, state)
                errors.extend(portfolio_errors)
            except Exception as e:
                errors.append({"source": "Peak XV discovery", "error": str(e)[:200]})
        # Optional paid search expansion. Results are leads, never email/job evidence.
        if os.environ.get("BRAVE_SEARCH_API_KEY"):
            for query in SETTINGS["discovery_queries"]:
                try:
                    r = session().get("https://api.search.brave.com/res/v1/web/search",
                                      params={"q": query, "count": 20},
                                      headers={"X-Subscription-Token": os.environ["BRAVE_SEARCH_API_KEY"]}, timeout=20)
                    r.raise_for_status()
                    for result in r.json().get("web", {}).get("results", []):
                        url = result["url"]
                        if not re.search(r"/(?:careers?|jobs|join)(?:/|$|-)", urlparse(url).path, re.I):
                            continue
                        host = domain(url)
                        if any(host == h or host.endswith("." + h) for h in ["linkedin.com", "indeed.com", "wellfound.com", "naukri.com", "glassdoor.com", "ycombinator.com", "workatastartup.com", *ATS_HOSTS]):
                            continue
                        key = uid(host)
                        companies.setdefault(key, {"id": key, "name": host, "website": f"https://{host}", "careers_url": url,
                                                   "discovery_source": "Search candidate · verify company", "discovery_url": url})
                except Exception as e:
                    errors.append({"source": "Brave discovery", "error": type(e).__name__})
                time.sleep(1)
        if SETTINGS.get("bulk_discovery", True):
            state_file = DATA / "bulk_discovery.json"
            state = read_json(state_file, {})
            for source, loader in (
                ("dataset", lambda: discover_dataset(fetch, state.get("dataset", {}), SETTINGS.get("dataset_pages_per_run", 5))),
                ("directories", lambda: discover_directories(CrawlClient, state.get("directories", {}), datetime.now(timezone.utc).isoformat(), browser, SETTINGS.get("directory_profiles_per_run", 24))),
            ):
                try:
                    candidates, next_state, source_errors = loader()
                    errors.extend(source_errors)
                    added = 0
                    for c in candidates:
                        if c["id"] not in companies:
                            companies[c["id"]] = c
                            added += 1
                    state[source] = next_state
                    state.setdefault("latest", {})[source] = {"candidates": len(candidates), "new_companies": added}
                except Exception as e:
                    errors.append({"source": source, "error": str(e)[:180]})
            save_json(state_file, state)
    for c in import_csv(ROOT / "config/startup_seeds.csv"):
        companies.setdefault(c["id"], c)
    excluded = SETTINGS.get("excluded_domains", [])
    for c in companies.values():
        c["excluded"] = any(same_domain(c["website"], "https://" + h) for h in excluded)
    return list(companies.values()), errors


def ats_jobs(board, company, local_only=False):
    kind, slug = board["kind"], quote(board["slug"], safe="")
    source = kind + ":" + board["slug"]
    jobs, descriptions = [], []
    if kind == "pinpoint":
        data, _ = fetch(f"https://{slug}.pinpointhq.com/postings.json", as_json=True)
        rows = data["data"]
    elif kind == "greenhouse":
        data, _ = fetch(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", as_json=True)
        rows = data["jobs"]
    elif kind.startswith("lever"):
        host = "api.eu.lever.co" if kind == "lever_eu" else "api.lever.co"
        rows = []
        for skip in range(0, 10000, 100):
            page, _ = fetch(f"https://{host}/v0/postings/{slug}?mode=json&limit=100&skip={skip}", as_json=True)
            if not isinstance(page, list):
                raise ValueError("Invalid Lever response")
            rows.extend(page)
            if len(page) < 100:
                break
        else:
            raise ValueError("Lever pagination limit; incomplete snapshot")
    elif kind == "ashby":
        data, _ = fetch(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", as_json=True)
        rows = [j for j in data["jobs"] if j.get("isListed", True)]
    elif kind == "workable":
        data, _ = fetch(f"https://www.workable.com/api/accounts/{slug}?details=true", as_json=True)
        rows = data["jobs"]
    elif kind == "recruitee":
        data, _ = fetch(f"https://{slug}.recruitee.com/api/offers/", as_json=True)
        rows = data["offers"]
    elif kind == "smartrecruiters":
        rows = []
        for offset in range(0, 10000, 100):
            data, _ = fetch(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}", as_json=True)
            rows.extend(data["content"])
            if len(rows) >= data["totalFound"]:
                break
        else:
            raise ValueError("SmartRecruiters pagination limit")
    else:
        raise ValueError("Unknown ATS")
    if not isinstance(rows, list):
        raise ValueError("Invalid board response")
    for row in rows:
        if kind == "pinpoint":
            title, loc, url = row["title"], (row.get("location") or {}).get("name", ""), row["url"]
            desc = " ".join(row.get(field) or "" for field in ("description", "key_responsibilities", "skills_knowledge_expertise"))
            posted = None
        elif kind == "greenhouse":
            title, loc, desc, url = row["title"], row.get("location", {}).get("name", ""), row.get("content", ""), row["absolute_url"]
            posted = row.get("first_published") # updated_at is not a publication date.
        elif kind.startswith("lever"):
            title, loc, url = row["text"], row.get("categories", {}).get("location", ""), row["hostedUrl"]
            desc = row.get("description", "") + " ".join(x.get("content", "") for x in row.get("lists", [])) + row.get("additional", "")
            posted = datetime.fromtimestamp(row["createdAt"]/1000, timezone.utc).isoformat() if row.get("createdAt") else None
        elif kind == "ashby":
            title, loc, desc, url = row["title"], row.get("location", ""), row.get("descriptionHtml", row.get("descriptionPlain", "")), row["jobUrl"]
            loc += "; " + "; ".join(x.get("location", "") for x in row.get("secondaryLocations", []))
            posted = row.get("publishedAt")
        elif kind == "workable":
            title, loc, desc, url = row["title"], json.dumps(row.get("location", {})), row.get("description", ""), row["url"]
            posted = row.get("published_on")
        elif kind == "recruitee":
            title, loc, desc, url = row["title"], row.get("location", ""), row.get("description", "") + row.get("requirements", ""), row["careers_url"]
            posted = row.get("published_at")
        else:
            title, loc = row["name"], json.dumps(row.get("location", {}))
            url = f"https://jobs.smartrecruiters.com/{slug}/{row['id']}"
            desc, posted = "", row.get("releasedDate")
            if CITY.search(loc):
                detail, _ = fetch(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{row['id']}", as_json=True)
                desc = " ".join(x.get("text", "") for x in detail.get("jobAd", {}).get("sections", {}).values())
        if local_only and not CITY.search(loc):
            continue
        j = make_job(company, row.get("id") or row.get("shortcode") or canonical(url), title, loc, plain(desc), url, source, posted,
                     row.get("employment_type", "") if kind == "pinpoint" else "",
                     row.get("deadline_at") if kind == "pinpoint" else None)
        if j:
            j["emails"] = list(company.get("emails", [])) if local_only else extract_emails(desc, url, company["website"])
            j["review_required"] = bool(board.get("registry_lead"))
            j["verification"] = "community board lead" if board.get("registry_lead") else "company source"
            if board.get("registry_lead"):
                j["upstream_source"] = {"name": "Community board registry", "url": board.get("evidence_url", "https://github.com/elliottdehn/open-jobs"),
                                        "license": board.get("registry_license", "CC0-1.0"), "note": "Community board association; confirm employer identity."}
            jobs.append(j)
        # Hiring contact may be published in a non-junior role, still a valid company contact.
        if not local_only:
            descriptions.extend(extract_emails(desc, url, company["website"]))
    return jobs, descriptions, source, len(rows)


def crawl_company(company, now, browser=None):
    client = CrawlClient()
    c = dict(company)
    c["first_seen"] = c.get("first_seen", now)
    c["last_attempt"] = now
    errors, jobs, contacts, boards = [], [], {}, {}
    seen, successful, complete = set(), [], set()
    browser_candidates = []
    browser_gain = {"pages": 0, "jobs": 0, "contacts": 0, "boards": 0}
    queue = list(dict.fromkeys(u for u in [c.get("careers_url"), c.get("browser_career_url"), c["website"]] if u))
    # Published links take precedence over conventional fallback paths.
    sitemap_checked = False
    p = urlparse(c["website"])
    origin = f"{p.scheme}://{p.netloc}"
    fallback = [origin + path for path in ("/careers", "/jobs", "/join-us")]
    for b in c.get("boards", []):
        boards[b["kind"] + ":" + b["slug"]] = b
    while len(seen) < SETTINGS["max_pages_per_company"]:
        if not queue:
            if not sitemap_checked and successful and (not boards or not contacts):
                sitemap_checked = True
                leads, sitemap_errors = sitemap_links(client, c["website"], SETTINGS.get("sitemap_documents_per_company", 3))
                errors.extend(sitemap_errors)
                queue.extend(u for u in leads if canonical(u) not in seen)
            if not queue and successful and not boards and not jobs:
                queue.extend(u for u in fallback if canonical(u) not in seen)
                fallback = []
            if not queue:
                break
        url = queue.pop(0)
        if canonical(url) in seen:
            continue
        seen.add(canonical(url))
        if not same_domain(url, c["website"]):
            for b in board_links("", url):
                boards[b["kind"] + ":" + b["slug"]] = b
            continue
        try:
            markup, final = client.get(url)
            if not same_domain(final, c["website"]):
                for b in board_links("", final):
                    boards[b["kind"] + ":" + b["slug"]] = b
                continue
            successful.append(final)
            published_orgs = {x['login'].lower(): x for x in c.get('github_org_candidates', [])}
            for lead in company_github_links(markup, final, c['website']):
                published_orgs[lead['login'].lower()] = {**lead, 'last_seen':now}
            c['github_org_candidates'] = list(published_orgs.values())
            for email in extract_emails(markup, final, c["website"]):
                contacts[email["address"]] = {**email, "last_verified": now}
            for b in board_links(markup, final):
                boards[b["kind"] + ":" + b["slug"]] = b
            structured = structured_jobs(markup, final, c)
            page_jobs = structured or html_jobs(markup, final, c)
            jobs.extend(page_jobs)
            if browser and dynamic_candidate(markup) and not page_jobs:
                rank = priority(final)
                if canonical(final) == canonical(c.get("browser_success_url", "")):
                    rank += 10
                if canonical(url) == canonical(c.get("careers_url", "")):
                    rank += 4
                browser_candidates.append((rank, final))
            for href in page_links(markup, final, c["website"]):
                if canonical(href) not in seen and href not in queue:
                    queue.append(href)
            # Keep already queued root/explicit pages first, then career details ahead of contact pages.
            queue.sort(key=lambda u: (u not in (c.get("careers_url"), c["website"]), -priority(u)))
        except Exception as e:
            errors.append({"url": url, "error": str(e)[:180]})
    # Only try pages that were successfully accessible with ordinary HTTP.
    # Rotate unproductive pages instead of spending the whole budget on them daily.
    last_browser = c.get("browser_last_attempt")
    retry = not last_browser or c.get("browser_success_url")
    if last_browser and not retry:
        try:
            retry = (datetime.fromisoformat(now) - datetime.fromisoformat(last_browser)).days >= 3
        except ValueError:
            retry = True
    if browser and browser_candidates and retry and ((not jobs and not boards) or not contacts):
        _, target = max(browser_candidates, key=lambda item: item[0])
        try:
            rendered = browser.render(target, c["website"], client)
            if rendered:
                c["browser_last_attempt"] = now
                markup, final, api_leads = rendered
                browser_gain["pages"] = 1
                existing_jobs = {j["id"] for j in jobs}
                existing_contacts = set(contacts)
                existing_boards = set(boards)
                found = structured_jobs(markup, final, c) or html_jobs(markup, final, c)
                jobs.extend(found)
                for email in extract_emails(markup, final, c["website"]):
                    contacts[email["address"]] = {**email, "last_verified": now}
                for b in board_links(markup, final) + [b for lead in api_leads for b in board_links("", lead)]:
                    boards[b["kind"] + ":" + b["slug"]] = b
                browser_gain["jobs"] = len({j["id"] for j in found} - existing_jobs)
                browser_gain["contacts"] = len(set(contacts) - existing_contacts)
                browser_gain["boards"] = len(set(boards) - existing_boards)
                if any(browser_gain[k] for k in ("jobs", "contacts", "boards")):
                    c["browser_success_url"] = final
                else:
                    c.pop("browser_success_url", None)
                # Persist a published career-page lead for the next ordinary crawl.
                links = page_links(markup, final, c["website"])
                career_links = [u for u in links if priority(u) >= 2 and canonical(u) not in seen]
                if career_links:
                    c["browser_career_url"] = career_links[0]
        except Exception as e:
            c["browser_last_attempt"] = now
            errors.append({"url": target, "error": "Browser fallback: " + (str(e) or type(e).__name__)[:150]})
    c["browser_gain"] = browser_gain
    c.pop("registry_board_pending", None)
    board_success = 0
    total_roles = 0
    for b in boards.values():
        try:
            found, emails, source, total = ats_jobs(b, c)
            jobs.extend(found)
            total_roles += total
            board_success += 1
            complete.add((c["id"], source))
            for email in emails:
                contacts[email["address"]] = {**email, "last_verified": now}
        except Exception as e:
            errors.append({"url": b["url"], "error": str(e)[:180]})
    old_contacts = {e["address"]: e for e in c.get("emails", [])}
    for address, email in contacts.items():
        email["first_seen"] = old_contacts.get(address, {}).get("first_seen", now)
        old_contacts[address] = email
    c.update(emails=list(old_contacts.values()), boards=list(boards.values()), errors=errors,
             pages_checked=len(successful), board_roles=total_roles,
             crawl_status="partial" if errors and (successful or board_success) else "ok" if (successful or board_success) else "failed")
    if successful or board_success:
        c["last_success"] = now
    # Prefer structured/ATS copies over fallback duplicates with same title and city.
    unique = {}
    ats_titles = {re.sub(r"\W+", "", j["title"]).lower() for j in jobs if j["source"] != "website"}
    for j in sorted(jobs, key=lambda j: not j.get("review_required", False)):
        title_key = re.sub(r"\W+", "", j["title"]).lower()
        if j["source"] == "website" and title_key in ats_titles:
            continue
        # Retain distinct ATS requisitions with identical titles.
        key = j["id"] if j["source"] != "website" else title_key
        unique[key] = j
    for j in unique.values():
        j["emails"] = j.get("emails") or list(contacts.values())
        for email in j["emails"]:
            email.setdefault("last_verified", now)
    return c, list(unique.values()), complete


def run(limit=None, discovery=True, browser_enabled=False):
    browser = BrowserPool(SETTINGS, safe_url) if browser_enabled else None
    try:
        return _run(limit, discovery, browser)
    finally:
        if browser:
            browser.close()


def _run(limit=None, discovery=True, browser=None):
    now = datetime.now(timezone.utc).isoformat()
    DATA.mkdir(parents=True, exist_ok=True)
    previous = read_json(DATA / "jobs.json", {"jobs": []})
    companies, errors = discover(read_json(DATA / "companies.json", {"companies": []})["companies"], discovery, browser)
    shared_jobs, shared_report = [], {}
    complete_shared = set()
    if SETTINGS.get("shared_sources", True) and discovery:
        previous_report = read_json(DATA / "shared_sources.json", {})
        shared_jobs, shared_report = collect_shared(fetch, companies, now, SETTINGS, board_reader=lambda b,c: ats_jobs(b,c,local_only=True),
                                                   watch_state=read_json(DATA / 'board_watch.json', {}))
        watch_state = shared_report.pop('_watch_state', None)
        complete_shared |= {tuple(s) for s in shared_report.pop('_watch_complete', [])}
        if watch_state is not None:
            save_json(DATA / 'board_watch.json', watch_state)
        errors.extend(shared_report.get("errors", []))
        old_snapshots = {s["name"]: s.get("snapshot_at") for s in previous_report.get("sources", [])}
        for source in shared_report.get("sources", []):
            if source.get("status") != "ok" and old_snapshots.get(source["name"]):
                source["snapshot_at"] = old_snapshots[source["name"]]
            if source.get("status") == "ok" and source.get("snapshot_at") and source["snapshot_at"] != old_snapshots.get(source["name"]):
                complete_shared |= {(j["company_id"], "community:conors") for j in previous["jobs"] if j["source"] == "community:conors"}
        save_json(DATA / "shared_sources.json", shared_report)
    selected = select_companies(companies, previous["jobs"], now, limit if limit is not None else SETTINGS["max_companies_per_run"], SETTINGS.get("new_company_fraction", .5))
    found, complete, updated = list(shared_jobs), complete_shared, {}
    new_company_attempts = sum(not c.get("last_attempt") for c in selected)
    with ThreadPoolExecutor(max_workers=SETTINGS["workers"]) as pool:
        futures = {pool.submit(crawl_company, c, now, browser): c for c in selected}
        for f in as_completed(futures):
            c = futures[f]
            try:
                result, jobs, sources = f.result()
                updated[c["id"]] = result
                found.extend(jobs)
                complete |= sources
                print(f"{result['crawl_status']:7} {c['name'][:28]:28} jobs={len(jobs):3} emails={len(result['emails']):2}", flush=True)
            except Exception as e:
                errors.append({"source": c["name"], "error": str(e)[:200]})
    all_companies = [updated.get(c["id"], c) for c in companies]
    merged, new_ids, reopened = merge_jobs(previous["jobs"], found, complete, now)
    excluded_ids = {c["id"] for c in companies if c.get("excluded")}
    archive_invalid_html_jobs(merged, now)
    for j in merged:
        if j["company_id"] in excluded_ids:
            j["status"] = "closed"
            j["closed_at"] = j.get("closed_at", now)
            j["exclusion_reason"] = "Third-party hiring platform; direct employer evidence not verified"
    for c in all_companies:
        if c.get("excluded"):
            c["crawl_status"] = "excluded"
            c["errors"] = [{"url": c["website"], "error": "Third-party hiring platform excluded to avoid attributing client roles to the platform."}]
    successful = sum(c.get("crawl_status") in ("ok", "partial") for c in updated.values())
    summary = {"generated_at": now, "companies_total": len(companies), "companies_attempted": len(selected),
               "companies_reached": successful, "roles_seen": len(found), "new_jobs": len(new_ids),
               "reopened_jobs": len(reopened), "errors": errors,
               "discovery": {"yc": discovery, "peakxv": discovery and SETTINGS.get("peakxv_discovery", True), "brave": bool(os.getenv("BRAVE_SEARCH_API_KEY"))}}
    summary["new_company_attempts"] = new_company_attempts
    summary["shared_sources"] = shared_report
    summary["companies_with_contacts"] = sum(bool(c.get("emails")) for c in all_companies if not c.get("excluded"))
    summary["unattempted_companies"] = sum(not c.get("last_attempt") for c in all_companies if not c.get("excluded") and not c.get("feed_only"))
    summary["discovery_sources"] = {}
    for c in all_companies:
        if c.get("excluded"):
            continue
        counts = summary["discovery_sources"].setdefault(c.get("discovery_source", "unknown"), {"companies": 0, "attempted": 0, "with_contacts": 0})
        counts["companies"] += 1
        counts["attempted"] += int(bool(c.get("last_attempt")))
        counts["with_contacts"] += int(bool(c.get("emails")))
    summary["browser"] = browser.stats() if browser else {"enabled": False}
    summary["browser"]["company_gains"] = {k: sum(c.get("browser_gain", {}).get(k, 0) for c in updated.values()) for k in ("pages", "jobs", "contacts", "boards")}
    if not selected:
        save_json(DATA / "companies.json", {"generated_at": now, "companies": all_companies})
        save_json(DATA / "jobs.json", {**previous, "generated_at": now if shared_jobs else previous.get("generated_at"), "jobs": merged, "latest_new_ids": new_ids, "latest_reopened_ids": reopened})
        save_json(DATA / "health.json", summary)
        print("No companies due for refresh; previous jobs retained.", flush=True)
        if browser and not browser.available:
            raise RuntimeError("Browser unavailable: " + str(browser.start_error))
        return
    if not successful and not shared_jobs:
        # Keep last good jobs snapshot; still expose failure health.
        save_json(DATA / "health.json", summary)
        raise RuntimeError("No company source reachable; previous listings preserved")
    save_json(DATA / "companies.json", {"generated_at": now, "companies": all_companies})
    save_json(DATA / "jobs.json", {"schema_version": 1, "generated_at": now, "jobs": merged, "latest_new_ids": new_ids, "latest_reopened_ids": reopened})
    save_json(DATA / "health.json", summary)
    history = read_json(DATA / "history.json", [])
    history.append({k: v for k, v in summary.items() if k not in ("errors", "discovery")})
    save_json(DATA / "history.json", history[-365:])
    print(json.dumps(summary, ensure_ascii=True), flush=True)
    if browser and not browser.available:
        raise RuntimeError("Static results saved, but browser unavailable: " + str(browser.start_error))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    parser.add_argument("--no-discovery", action="store_true")
    parser.add_argument("--browser", action="store_true", help="Enable optional Chromium fallback")
    args = parser.parse_args()
    run(args.limit, not args.no_discovery, args.browser)
