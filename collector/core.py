"""Extraction and cumulative merge. No emails or board identifiers are guessed."""
import hashlib
import html
import json
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, urlunparse, unquote, parse_qs

from bs4 import BeautifulSoup

CITY = re.compile(r"\b(?:bengaluru|bangalore)\b", re.I)
JUNIOR = re.compile(r"\b(?:intern(?:ship)?|fresher|graduate trainee|new grad(?:uate)?|entry[ -]level|junior|trainee)\b", re.I)
SENIOR = re.compile(r"\b(?:senior|sr\.?|staff|principal|lead|director|head|vice president)\b", re.I)
EXPERIENCE = re.compile(r"\b(\d{1,2})(?:\s*(?:[-–—]|to)\s*(\d{1,2}))?\s*\+?\s*(?:years?|yrs?)\s*(?:of\s+)?(?:relevant\s+|professional\s+|work\s+)?experience\b", re.I)
EMAIL = re.compile(r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
CAREER_LOCAL = re.compile(r"(?:career|hiring|recruit|talent|jobs|internship|hr(?:[._-]|$)|^people(?:[._-]|$))", re.I)
EXCLUDE_LOCAL = re.compile(r"(?:privacy|support|sales|security|press|legal|noreply|no-reply|accommodation|accessibility|queries)", re.I)
ATS_HOSTS = {
    "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever", "jobs.eu.lever.co": "lever_eu", "jobs.ashbyhq.com": "ashby",
    "apply.workable.com": "workable", "careers.smartrecruiters.com": "smartrecruiters",
    "jobs.smartrecruiters.com": "smartrecruiters",
}


def domain(url):
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def same_domain(url, website):
    a, b = domain(url), domain(website)
    return bool(a and b) and (a == b or a.endswith("." + b))


def canonical(url):
    p = urlparse(url)
    # Keep query: several ATS and custom boards use it as the job identifier.
    return urlunparse((p.scheme, p.netloc.lower(), p.path.rstrip("/"), "", p.query, ""))


def job_identity(job):
    """Cross-source identity without collapsing multiple roles on one careers page."""
    p = urlparse(job["url"])
    host = (p.hostname or "").lower().removeprefix("www.")
    path = re.sub(r"/(?:application|apply)/?$", "", p.path).rstrip("/")
    query = parse_qs(p.query)
    company = re.sub(r"\W+", "", job["company"]).casefold()
    greenhouse_id = (query.get("gh_jid") or [None])[0]
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        match = re.search(r"/jobs/(\d+)", path)
        greenhouse_id = match[1] if match else greenhouse_id
    if greenhouse_id:
        return (company, "greenhouse", greenhouse_id)
    if host in ("jobs.lever.co", "jobs.eu.lever.co", "jobs.ashbyhq.com"):
        return (company, host, path)
    # Preserve meaningful query IDs on custom job pages, discard tracking only.
    stable_query = "&".join(f"{k}={v}" for k, vs in sorted(query.items()) if not k.lower().startswith("utm_") and k.lower() not in ("source", "ref", "referrer") for v in vs)
    return (company, host, path, stable_query, re.sub(r"\W+", "", job["title"]).casefold())


def uid(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:20]


def plain(value):
    return BeautifulSoup(html.unescape(value or ""), "html.parser").get_text(" ", strip=True)


def html_rejection_reason(title, url):
    """Reject content/list headings and non-application marketing destinations."""
    if re.search(r"\?|^(?:how|why|what|when|where|which|tips|guide)\b", title.strip(), re.I):
        return "Advice or question heading, not a specific opening"
    if re.search(r"\b(?:latest|top|best|all)\b.*\bjobs?\b|\bjobs? for (?:freshers|graduates)|^(?:internship|training) program(?:me)?$", title.strip(), re.I):
        return "Generic listing or training program, not a specific opening"
    path = urlparse(url).path
    if re.search(r"(?:^|/)(?:companies-hiring-freshers|off-campus-jobs|fast-track-program|recruitment-agenc(?:y|ies)|placement-program|courses?)(?:/|[-.]|$)", path, re.I):
        return "Course, aggregator or agency marketing page, not an employer application"
    return None


def archive_invalid_html_jobs(jobs, now):
    for job in jobs:
        reason = html_rejection_reason(job["title"], job["url"]) if job.get("review_required") else None
        if reason:
            job["status"] = "closed"
            job.setdefault("closed_at", now)
            job["exclusion_reason"] = reason


def eligibility(title, description=""):
    if re.search(r"\b(?:roles? open|open roles?|openings|application|opportunities|join our|our internships)\b", title, re.I):
        return None
    if SENIOR.search(title):
        return None
    experience = list(EXPERIENCE.finditer(description))
    required = [m for m in experience if not re.search(r"(?:including those with|up to|even those with)\s*$", description[max(0, m.start()-35):m.start()], re.I)]
    if any(int(m[1]) > 1 for m in required):
        return None
    if re.search(r"\bintern(?:ship)?\b", title, re.I):
        return "Internship"
    if experience and any(int(m[1]) <= 1 for m in experience):
        return "0–1 year eligible"
    if JUNIOR.search(title) or re.search(r"\b(?:associate (?:software|data|machine learning|AI|product|QA|test) engineer|(?:software|data|machine learning|AI|QA|test) engineer (?:I|1)|graduate engineer|apprentice)\b", title, re.I):
        return "Early career · check requirements"
    if re.search(r"\b(?:freshers? (?:are )?(?:welcome|eligible)|no (?:prior )?(?:work )?experience (?:is )?(?:required|necessary))\b", description, re.I):
        return "0–1 year eligible"
    return None


def extract_emails(markup, source_url, website):
    """Only visible text/mailto; company domain + hiring purpose + evidence."""
    soup = BeautifulSoup(markup, "html.parser")
    for x in soup(["script", "style", "noscript"]):
        x.decompose()
    contexts = []
    # Keep context local: a footer's sales address must not inherit 'apply' from a job card.
    for text_node in soup.find_all(string=EMAIL):
        parent = text_node.parent
        context = parent.get_text(" ", strip=True)
        if parent.name in ("a", "span", "strong", "em", "b") and len(context) < 90 and parent.parent:
            context = parent.parent.get_text(" ", strip=True)
        for match in EMAIL.finditer(str(text_node)):
            contexts.append((match[0], context[:500]))
    for a in soup.select("a[href]"):
        if not a.get("href", "").lower().startswith("mailto:"):
            continue
        parent = a.parent.get_text(" ", strip=True)
        for match in EMAIL.finditer(unquote(a.get("href", "").split("?", 1)[0])):
            contexts.append((match[0], parent[:400]))
    found = {}
    for address, context in contexts:
        address = address.lower().strip(".,;:")
        local, host = address.rsplit("@", 1)
        if not same_domain("https://" + host, website) or EXCLUDE_LOCAL.search(local):
            continue
        explicit = re.search(r"\b(?:apply|application|resume|résumé|cv|send (?:us )?your profile|share (?:us )?your profile|interested candidates|job enquiries|job inquiries)\b", context, re.I)
        if re.search(r"\b(?:referrals?|placement cells?|partnership invitations|suspicious offer|report fraud|accommodation|recruitment agenc(?:y|ies)|staffing services|sales enquiries|customer support)\b", context, re.I):
            continue
        if not CAREER_LOCAL.search(local) and not explicit:
            continue
        found[address] = {"address": address, "source_url": source_url, "evidence": context[:400], "purpose": "applications"}
    return list(found.values())


def board_links(markup, base):
    soup = BeautifulSoup(markup, "html.parser")
    urls = [urljoin(base, x.get("href") or x.get("src") or "") for x in soup.select("a[href], iframe[src]")]
    # Some pages embed their board URL in JSON configuration.
    urls += re.findall(r'https?://(?:boards\.greenhouse\.io|job-boards\.greenhouse\.io|jobs\.lever\.co|jobs\.eu\.lever\.co|jobs\.ashbyhq\.com|apply\.workable\.com|careers\.smartrecruiters\.com)/[A-Za-z0-9_-]+', markup.replace("\\/", "/"))
    boards = {}
    for u in urls + [base]:
        p = urlparse(u)
        host = (p.hostname or "").lower()
        bits = p.path.strip("/").split("/")
        if host in ("boards.greenhouse.io", "job-boards.greenhouse.io") and bits[0] == "embed":
            token = parse_qs(p.query).get("for", [""])[0]
            if re.fullmatch(r"[\w-]+", token):
                boards["greenhouse:" + token] = {"kind": "greenhouse", "slug": token, "evidence_url": base, "url": f"https://boards.greenhouse.io/{token}"}
            continue
        if host in ATS_HOSTS and bits[0] and re.fullmatch(r"[\w-]+", bits[0]):
            kind, slug = ATS_HOSTS[host], bits[0]
            boards[kind + ":" + slug] = {"kind": kind, "slug": slug, "evidence_url": base, "url": f"https://{host}/{slug}"}
        elif re.fullmatch(r"[a-z0-9-]+\.pinpointhq\.com", host):
            slug = host.split(".")[0]
            boards["pinpoint:" + slug] = {"kind": "pinpoint", "slug": slug, "evidence_url": base, "url": "https://" + host}
        elif host.endswith(".recruitee.com"):
            slug = host.split(".")[0]
            boards["recruitee:" + slug] = {"kind": "recruitee", "slug": slug, "evidence_url": base, "url": "https://" + host}
    return list(boards.values())


def make_job(company, external_id, title, location, description, url, source, posted=None, kind="", expires=None):
    level = eligibility(title, description)
    if not level or not CITY.search(location):
        return None
    if urlparse(url).scheme not in ("http", "https"):
        return None
    if expires:
        try:
            if datetime.fromisoformat(expires.replace("Z", "+00:00")).replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
                return None
        except (TypeError, ValueError):
            pass
    return {"id": uid(company["id"], source, external_id), "company_id": company["id"],
            "company": company["name"], "title": title.strip(), "location": location,
            "level": level, "url": url, "source": source, "posted_at": posted,
            "employment_type": kind, "excerpt": description[:800], "emails": [], "status": "open"}


def structured_jobs(markup, url, company):
    soup = BeautifulSoup(markup, "html.parser")
    found = []

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            if types == "JobPosting" or (isinstance(types, list) and "JobPosting" in types):
                loc = value.get("jobLocation", [])
                location = json.dumps(loc, ensure_ascii=False)
                job_url = urljoin(url, value.get("url") or url)
                j = make_job(company, canonical(job_url) + ":" + value.get("title", ""), value.get("title", ""),
                             location, plain(value.get("description", "")), job_url, "website",
                             value.get("datePosted"), value.get("employmentType", ""), value.get("validThrough"))
                if j:
                    # Human-readable address, never infer location from HQ.
                    locs = loc if isinstance(loc, list) else [loc]
                    j["location"] = "; ".join(", ".join(str(v) for k, v in x.get("address", {}).items() if k in ("addressLocality", "addressRegion", "addressCountry") and isinstance(v, str)) for x in locs if isinstance(x, dict)) or "Bengaluru"
                    found.append(j)
            for child in value.values():
                if isinstance(child, (list, dict)):
                    walk(child)

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            walk(json.loads(script.string or script.get_text()))
        except (ValueError, TypeError):
            continue
    return found


def html_jobs(markup, url, company):
    """Conservative fallback: role heading + bounded block + city + application cue.

    These are labelled for review, never treated as a complete board snapshot.
    """
    soup = BeautifulSoup(markup, "html.parser")
    for x in soup(["script", "style", "nav", "footer"]):
        x.decompose()
    results = []
    headings = soup.select("h1,h2,h3,h4")
    role_headings = [h for h in headings if JUNIOR.search(h.get_text(" ", strip=True)) and len(h.get_text(" ", strip=True)) < 130]
    for h in role_headings:
        title = h.get_text(" ", strip=True)
        if html_rejection_reason(title, url):
            continue
        block = h.parent
        for _ in range(8):
            text = block.get_text(" ", strip=True)
            other_roles = [x for x in block.select("h1,h2,h3,h4") if x is not h and JUNIOR.search(x.get_text(" ", strip=True))]
            if other_roles:
                break
            if CITY.search(text) and re.search(r"\b(?:apply|resume|application|cv)\b", text, re.I) and len(text) < 16000:
                links = [urljoin(url, a["href"]) for a in block.select("a[href]") if re.search(r"apply|details", a.get_text(" ", strip=True), re.I) and a["href"].startswith(("/", "http"))]
                job_url = links[0] if links else url
                if html_rejection_reason(title, job_url):
                    break
                j = make_job(company, canonical(url) + ":" + title, title, "Bengaluru", text, job_url, "website")
                if j and not re.search(r"(?:position|role|applications?)\s+(?:is\s+|are\s+)?(?:closed|filled)", text, re.I):
                    j["review_required"] = True
                    j["excerpt"] = text[:800]
                    results.append(j)
                break
            if block.parent is None:
                break
            block = block.parent
    return results


def merge_jobs(previous, incoming, complete_sources, now):
    """Close after two successful missing snapshots, never on a failed crawl."""
    merged = {j["id"]: dict(j) for j in previous}
    identities = {}
    for old in sorted(previous, key=lambda j: j.get("first_seen", now)):
        identities.setdefault(job_identity(old), old["id"])
    # Direct employer observations take precedence over community snapshots.
    unique_incoming = {}
    for j in sorted(incoming, key=lambda j: j["source"].startswith("community:"), reverse=True):
        identity = job_identity(j)
        row = dict(j)
        row["id"] = identities.setdefault(identity, j["id"])
        unique_incoming[identity] = row
    seen = set()
    new_ids, reopened = [], []
    for j in unique_incoming.values():
        key = j["id"]
        seen.add(key)
        old = merged.get(key)
        row = {**(old or {}), **j, "first_seen": (old or {}).get("first_seen", now), "last_seen": now,
               "last_checked": now, "missing_checks": 0, "status": "open"}
        if not old:
            new_ids.append(key)
        elif old.get("status") == "closed":
            row["reopened_at"] = now
            reopened.append(key)
        merged[key] = row
    for key, j in merged.items():
        if key in seen or (j["company_id"], j["source"]) not in complete_sources:
            continue
        j["missing_checks"] = j.get("missing_checks", 0) + 1
        j["last_checked"] = now
        if j["missing_checks"] >= 2:
            if j.get("status") != "closed":
                j["closed_at"] = now
            j["status"] = "closed"
    return sorted(merged.values(), key=lambda j: (j["first_seen"], j["id"]), reverse=True), new_ids, reopened
