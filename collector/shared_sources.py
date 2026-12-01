"""Licensed community feeds and board leads; never import contact addresses.

Community snapshots are labelled and bounded by their own observation dates.
Historical board registries supply identifiers, not evidence of an open job.
"""
import csv
import io
import re
from datetime import datetime, timezone, timedelta
from urllib.parse import urlparse

from .core import CITY, domain, uid, make_job

CONORS = "https://github.com/ConorsCode/open-jobs-data"
CSV_URL = "https://raw.githubusercontent.com/ConorsCode/open-jobs-data/main/data/jobs.csv"
SUMMARY_URL = "https://raw.githubusercontent.com/ConorsCode/open-jobs-data/main/data/summary.json"
BOARDS_URL = "https://raw.githubusercontent.com/elliottdehn/open-jobs/main/backend/src/boards.json"
BOARD_HOSTS = {"greenhouse": "boards.greenhouse.io", "lever": "jobs.lever.co", "ashby": "jobs.ashbyhq.com",
               "workable": "apply.workable.com", "smartrecruiters": "careers.smartrecruiters.com"}


def norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing source observation date")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Source observation must include timezone")
    return parsed


def fresh_timestamp(value, now, hours=72):
    age = timestamp(now) - timestamp(value)
    return -timedelta(hours=1) <= age <= timedelta(hours=hours)


def feed_rows(body, now, companies, max_age=72):
    reader = csv.DictReader(io.StringIO(body))
    required = {"company", "platform", "jobId", "title", "locations", "applyUrl", "scrapedAt"}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("Shared feed schema changed")
    by_name = {}
    for c in companies:
        by_name.setdefault(norm(c["name"]), []).append(c)
    jobs, added = [], {}
    count = stale = malformed = 0
    for row in reader:
        count += 1
        if count > 150000:
            raise ValueError("Shared feed exceeds row budget")
        if not CITY.search(row["locations"] or ""):
            continue
        try:
            if not fresh_timestamp(row["scrapedAt"], now, max_age):
                stale += 1
                continue
        except (ValueError, TypeError):
            malformed += 1
            continue
        name, url = row["company"].strip(), row["applyUrl"].strip()
        p = urlparse(url)
        if not name or not row["jobId"] or p.scheme != "https" or not p.hostname or p.username or p.password:
            malformed += 1
            continue
        matches = by_name.get(norm(name), [])
        c = matches[0] if len(matches) == 1 and not matches[0].get("excluded") else None
        if matches and c is None:
            continue
        if not c:
            key = uid("conors-company", norm(name))
            c = added.setdefault(key, {"id": key, "name": name, "website": url,
                                      "discovery_source": "ConorsCode shared feed · employer site unresolved",
                                      "discovery_url": CONORS, "location": row["locations"], "feed_only": True,
                                      "crawl_status": "feed only"})
        j = make_job(c, row["platform"] + ":" + row["jobId"], row["title"], row["locations"], "",
                     url, "community:conors", row.get("postedAt") or None, row.get("employmentType") or "")
        if j:
            j.update(review_required=True, verification="community snapshot", observed_at=row["scrapedAt"],
                     upstream_source={"name": "ConorsCode/open-jobs-data", "url": CONORS, "license": "MIT",
                                      "platform": row["platform"], "job_id": row["jobId"], "observed_at": row["scrapedAt"]},
                     excerpt="Community feed lists this role in Bengaluru. Full requirements are not included in the feed. Check the employer's posting for experience, student status and availability before applying.")
            jobs.append(j)
    # Only register feed-only employers with an eligible role.
    if count == 0:
        raise ValueError("Empty shared snapshot; not treating it as role removals")
    used = {j["company_id"] for j in jobs}
    return jobs, [c for key, c in added.items() if key in used], {"rows_scanned": count, "accepted": len(jobs), "stale_local_rows": stale, "malformed_local_rows": malformed}


def board_leads(companies, registry):
    if not isinstance(registry, dict):
        raise ValueError("Invalid board registry")
    # A name alone is too ambiguous (e.g. Apollo). Require the website's brand
    # label to agree as well, and retain explicit community provenance.
    names = {}
    for c in companies:
        n = norm(c["name"])
        brand = norm(domain(c.get("website", "")).split(".")[0])
        if len(n) >= 5 and n == brand and not c.get("excluded") and not c.get("feed_only"):
            names.setdefault(n, []).append(c)
    additions = 0
    for kind in [*BOARD_HOSTS, "recruitee", "pinpoint"]:
        slugs = registry.get(kind, [])
        if not isinstance(slugs, list):
            raise ValueError("Invalid board identifier list")
        for slug in slugs:
            if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", slug):
                continue
            matches = names.get(norm(slug), [])
            if len(matches) != 1:
                continue
            c = matches[0]
            if any(b["kind"] == kind and b["slug"].casefold() == slug.casefold() for b in c.get("boards", [])):
                continue
            host = BOARD_HOSTS.get(kind)
            url = f"https://{host}/{slug}" if host else f"https://{slug}.{'recruitee' if kind == 'recruitee' else 'pinpointhq'}.com"
            c.setdefault("boards", []).append({"kind": kind, "slug": slug, "url": url, "evidence_url": BOARDS_URL,
                                               "registry_lead": True, "registry_license": "CC0-1.0"})
            c["registry_board_pending"] = True
            additions += 1
    return additions


def collect(fetch, companies, now, settings, board_reader=None, watch_state=None):
    report = {"checked_at": now, "sources": [], "errors": []}
    jobs = []
    body = ''
    try:
        summary, _ = fetch(SUMMARY_URL, as_json=True)
        if not fresh_timestamp(summary.get("generatedAt"), now, settings.get("shared_feed_max_age_hours", 72)):
            raise ValueError("Snapshot older than freshness limit; retained prior listings without refreshing them")
        body, _ = fetch(CSV_URL)
        jobs, added, stats = feed_rows(body, now, companies, settings.get("shared_feed_max_age_hours", 72))
        companies.extend(added)
        report["sources"].append({"name": "ConorsCode/open-jobs-data", "url": CONORS, "license": "MIT",
                                  "status": "ok", "snapshot_at": summary["generatedAt"], **stats})
    except Exception as e:
        report["errors"].append({"source": "ConorsCode/open-jobs-data", "error": str(e)[:200]})
        report["sources"].append({"name": "ConorsCode/open-jobs-data", "url": CONORS, "license": "MIT", "status": "failed"})
    try:
        registry, _ = fetch(BOARDS_URL, as_json=True)
        added = board_leads(companies, registry)
        report["sources"].append({"name": "elliottdehn/open-jobs board registry", "url": "https://github.com/elliottdehn/open-jobs",
                                  "license": "CC0-1.0", "status": "ok", "new_board_leads": added,
                                  "note": "Historical registry; each candidate board is checked live. No frozen jobs imported."})
    except Exception as e:
        report["errors"].append({"source": "open-jobs board registry", "error": str(e)[:200]})
    if board_reader:
        from .board_watch import collect as watch
        descriptors = []
        try:
            descriptors, _ = fetch('https://raw.githubusercontent.com/ConorsCode/open-jobs-data/main/companies.json', as_json=True)
            if not isinstance(descriptors,list):
                raise ValueError('Invalid shared company registry')
        except Exception as e:
            report['errors'].append({'source':'Board-watch registry','error':str(e)[:180]})
            descriptors=[]
        found,complete,state,watch_report=watch(board_reader,companies,body,descriptors,now,watch_state,
                                              settings.get('board_watch_budget',100))
        jobs.extend(found)
        report['sources'].append(watch_report)
        report['_watch_state']=state
        report['_watch_complete']=list(complete)
    return jobs, report
